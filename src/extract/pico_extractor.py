"""LLM-based PICO and effect size extraction with self-verification."""

from __future__ import annotations

import json
import logging
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import anthropic
import jsonlines

from src.models import PubMedArticle, StudyExtraction

logger = logging.getLogger(__name__)

# Cost per million tokens (Claude Sonnet — better reasoning for extraction)
COST_PER_M_INPUT = 3.00   # USD
COST_PER_M_OUTPUT = 15.00  # USD

DEFAULT_MODEL = "claude-sonnet-4-20250514"


def _load_prompt(name: str) -> str:
    """Load a prompt template by name."""
    prompt_path = Path(__file__).resolve().parents[2] / "prompts" / name
    return prompt_path.read_text()


def _format_prompt(template: str, article: PubMedArticle, text: str) -> str:
    """Fill in the extraction prompt with article data."""
    first_author = article.authors[0] if article.authors else "Unknown"
    year = str(article.year) if article.year else "Unknown"
    journal = article.journal or "Unknown"

    result = template
    result = result.replace("{pmid}", article.pmid)
    result = result.replace("{first_author}", first_author)
    result = result.replace("{year}", year)
    result = result.replace("{journal}", journal)
    result = result.replace("{title}", article.title)
    result = result.replace("{text}", text)
    return result


def _verify_full_text(article: PubMedArticle, full_text: str) -> bool:
    """Check if fetched full text plausibly matches the article.

    Returns False if the text appears to be a different article
    (e.g., wrong PMC ID in metadata).
    """
    if not full_text or len(full_text) < 200:
        return False

    # Check if any author surname appears in the text
    author_match = any(
        author.split()[0].lower() in full_text[:5000].lower()
        for author in article.authors[:3]
        if author
    )

    # Check if key title words appear
    title_words = [
        w.lower() for w in article.title.split()
        if len(w) > 4 and w.lower() not in {"study", "trial", "effect", "therapy", "patients", "treatment"}
    ]
    title_match = sum(1 for w in title_words if w in full_text[:5000].lower())
    title_ratio = title_match / max(len(title_words), 1)

    if not author_match and title_ratio < 0.3:
        logger.warning(
            "Full text for PMID %s appears to be wrong article "
            "(no author match, title overlap %.0f%%). Falling back to abstract.",
            article.pmid, title_ratio * 100,
        )
        return False

    return True


def _parse_json_response(raw: str) -> dict[str, Any]:
    """Extract JSON from LLM response with robust parsing."""
    text = raw.strip()

    # Strip markdown fences
    if text.startswith("```"):
        lines = text.split("\n")
        lines = [l for l in lines if not l.strip().startswith("```")]
        text = "\n".join(lines)

    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    # Find first complete JSON object by brace matching
    start = text.find("{")
    if start == -1:
        raise json.JSONDecodeError("No JSON object found", text, 0)

    depth = 0
    in_string = False
    escape = False
    for i, ch in enumerate(text[start:], start=start):
        if escape:
            escape = False
            continue
        if ch == "\\":
            escape = True
            continue
        if ch == '"' and not escape:
            in_string = not in_string
            continue
        if in_string:
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return json.loads(text[start : i + 1])

    raise json.JSONDecodeError("Unterminated JSON object", text, start)


VERIFICATION_PROMPT = """You previously extracted the following data from a study. Please verify each extracted value against the source text below.

## CRITICAL CHECKS

1. **Are mortality_intervention and mortality_control INTEGER EVENT COUNTS (not percentages)?** If the text says "mortality was 22%" in 259 patients, the correct value is 57 (= round(0.22 × 259)), NOT 22. This is the most common error. Fix it.
2. **Are mortality_intervention_n and mortality_control_n filled in?** These are the denominators (number of patients in each arm). They must not be null if mortality events are reported.
3. **Is the mortality timepoint correct?** Preferred hierarchy: hospital > 28-day > ICU > 60-day > 90-day.
4. **Are intervention and control values in the right columns?** The statin/intervention group should be in the "intervention" fields, not swapped with control.
5. **Is any data in the text that was missed?** Check for sample sizes per arm, ICU LOS, hospital LOS.
6. **Does the data come from a single primary RCT?** If the text describes a meta-analysis or secondary analysis, all clinical fields should be null.

## Your Previous Extraction
{extraction_json}

## Source Text
{text}

## Instructions
Return the COMPLETE corrected JSON. Fix any errors found above. If everything is correct, return unchanged. Respond with ONLY the JSON object.
"""


class PICOExtractor:
    """Extract structured PICO data and effect sizes from included studies.

    Uses a two-pass approach:
    1. Initial extraction from full text (or abstract)
    2. Self-verification pass where the LLM checks its own extraction
    """

    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        log_dir: Path | str = "data/extracted",
        pico_prompt_template: str | None = None,
        rob_prompt_template: str | None = None,
    ) -> None:
        self.client = anthropic.Anthropic()
        self.model = model
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self._pico_template = pico_prompt_template or _load_prompt("pico_extraction_prompt.md")
        self._rob_template = rob_prompt_template or _load_prompt("quality_assessment_prompt.md")

        # Cumulative stats
        self.total_input_tokens = 0
        self.total_output_tokens = 0
        self.total_cost_usd = 0.0
        self.total_api_calls = 0

    def extract_study(
        self,
        article: PubMedArticle,
        full_text: str | None = None,
    ) -> StudyExtraction:
        """Extract PICO data from a study with self-verification.

        Args:
            article: PubMedArticle with metadata.
            full_text: Full text if available from PMC; falls back to abstract.

        Returns:
            A verified StudyExtraction.
        """
        # Verify full text is actually the right article
        if full_text and not _verify_full_text(article, full_text):
            full_text = None

        text = full_text or article.abstract or "(No text available)"
        text_source = "full_text" if full_text else "abstract_only"

        # Truncate very long texts to stay within context limits
        max_chars = 60_000
        if len(text) > max_chars:
            text = text[:max_chars] + "\n\n[TEXT TRUNCATED]"

        logger.info(
            "Extracting PMID %s (%s, %d chars)",
            article.pmid, text_source, len(text),
        )

        # Pass 1: Initial extraction
        pico_prompt = _format_prompt(self._pico_template, article, text)
        pico_raw = self._call_llm(pico_prompt)
        pico_data = _parse_json_response(pico_raw)

        # Pass 2: Self-verification
        verification_prompt = VERIFICATION_PROMPT.replace(
            "{extraction_json}", json.dumps(pico_data, indent=2)
        ).replace("{text}", text)
        verified_raw = self._call_llm(verification_prompt)
        verified_data = _parse_json_response(verified_raw)

        # Pass 3: Risk of bias
        rob_prompt = _format_prompt(self._rob_template, article, text)
        rob_raw = self._call_llm(rob_prompt)
        rob_data = _parse_json_response(rob_raw)

        # Merge into StudyExtraction
        extraction = self._build_extraction(
            article, verified_data, rob_data, text_source
        )

        # Log everything
        self._log_extraction(article, pico_data, verified_data, rob_data, text_source)

        return extraction

    def extract_batch(
        self,
        articles: list[tuple[PubMedArticle, str | None]],
    ) -> list[StudyExtraction]:
        """Extract data from a batch of studies.

        Args:
            articles: List of (PubMedArticle, full_text_or_None) tuples.

        Returns:
            List of StudyExtraction objects.
        """
        results: list[StudyExtraction] = []
        for i, (article, full_text) in enumerate(articles):
            logger.info(
                "Extracting %d/%d: PMID %s",
                i + 1, len(articles), article.pmid,
            )
            extraction = self.extract_study(article, full_text)
            results.append(extraction)
            logger.info(
                "  → %s %d: %s, n=%s, mortality %s/%s vs %s/%s",
                extraction.first_author,
                extraction.year,
                extraction.statin_type,
                extraction.sample_size,
                extraction.mortality_intervention,
                extraction.mortality_intervention_n,
                extraction.mortality_control,
                extraction.mortality_control_n,
            )
        return results

    def _call_llm(self, prompt: str) -> str:
        """Make a single API call and track usage."""
        self.total_api_calls += 1
        start = time.monotonic()

        response = self.client.messages.create(
            model=self.model,
            max_tokens=2048,
            temperature=0.0,
            messages=[{"role": "user", "content": prompt}],
        )

        elapsed = time.monotonic() - start
        raw = response.content[0].text
        inp = response.usage.input_tokens
        out = response.usage.output_tokens

        self.total_input_tokens += inp
        self.total_output_tokens += out
        cost = (inp * COST_PER_M_INPUT + out * COST_PER_M_OUTPUT) / 1_000_000
        self.total_cost_usd += cost

        logger.debug(
            "LLM call: %d in / %d out tokens, $%.4f, %.1fs",
            inp, out, cost, elapsed,
        )
        return raw

    def _build_extraction(
        self,
        article: PubMedArticle,
        pico: dict[str, Any],
        rob: dict[str, Any],
        text_source: str,
    ) -> StudyExtraction:
        """Merge PICO and RoB data into a StudyExtraction model."""

        def _safe_int(val: Any) -> int | None:
            if val is None:
                return None
            try:
                return int(val)
            except (ValueError, TypeError):
                return None

        def _safe_float(val: Any) -> float | None:
            if val is None:
                return None
            try:
                return float(val)
            except (ValueError, TypeError):
                return None

        # Overall RoB from domain judgments
        overall_rob = rob.get("overall_risk_of_bias", "")
        rob_reasoning = rob.get("overall_rationale", "")

        def _safe_bool(val: Any) -> bool | None:
            if val is None:
                return None
            if isinstance(val, bool):
                return val
            if isinstance(val, str):
                return val.lower() in ("true", "yes", "1")
            return None

        # Fallback values from article metadata
        fallback_author = article.authors[0] if article.authors else "Unknown"
        fallback_year = article.year or 0
        fallback_journal = article.journal or ""

        return StudyExtraction(
            pmid=article.pmid,
            first_author=pico.get("first_author") or fallback_author,
            year=pico.get("year") or fallback_year,
            journal=pico.get("journal") or fallback_journal,
            population_description=pico.get("population_description") or "",
            sample_size=_safe_int(pico.get("sample_size")),
            sepsis_definition=pico.get("sepsis_definition") or "",
            icu_setting=_safe_bool(pico.get("icu_setting")),
            mean_age=_safe_float(pico.get("mean_age")),
            percent_male=_safe_float(pico.get("percent_male")),
            statin_type=pico.get("statin_type") or "",
            statin_dose=pico.get("statin_dose") or "",
            statin_route=pico.get("statin_route") or "",
            treatment_duration=pico.get("treatment_duration") or "",
            timing=pico.get("timing") or "",
            comparator=pico.get("comparator") or "",
            mortality_timepoint=pico.get("mortality_timepoint"),
            mortality_intervention=_safe_int(pico.get("mortality_intervention")),
            mortality_intervention_n=_safe_int(pico.get("mortality_intervention_n")),
            mortality_control=_safe_int(pico.get("mortality_control")),
            mortality_control_n=_safe_int(pico.get("mortality_control_n")),
            icu_los_intervention=_safe_float(pico.get("icu_los_intervention")),
            icu_los_control=_safe_float(pico.get("icu_los_control")),
            icu_los_measure=pico.get("icu_los_measure"),
            randomisation_method=rob.get("randomisation_method") or "",
            allocation_concealment=rob.get("allocation_concealment") or "",
            blinding=rob.get("blinding") or "",
            attrition_rate=_safe_float(rob.get("attrition_rate")),
            intention_to_treat=_safe_bool(rob.get("intention_to_treat")),
            risk_of_bias=overall_rob or "",
            rob_reasoning=rob_reasoning or "",
            extraction_confidence=_safe_float(pico.get("extraction_confidence")) or 0.0,
            extraction_notes=(pico.get("extraction_notes") or "") + f" [source: {text_source}]",
            model=self.model,
            prompt_tokens=0,  # Aggregated at batch level
            completion_tokens=0,
            cost_usd=0.0,
        )

    def _log_extraction(
        self,
        article: PubMedArticle,
        initial: dict[str, Any],
        verified: dict[str, Any],
        rob: dict[str, Any],
        text_source: str,
    ) -> None:
        """Log extraction details for reproducibility."""
        log_path = self.log_dir / "extraction_log.jsonl"
        timestamp = datetime.utcnow().isoformat()

        record = {
            "timestamp": timestamp,
            "pmid": article.pmid,
            "title": article.title,
            "text_source": text_source,
            "initial_extraction": initial,
            "verified_extraction": verified,
            "risk_of_bias": rob,
            "model": self.model,
        }

        with jsonlines.open(log_path, mode="a") as writer:
            writer.write(record)

    def get_cost_summary(self) -> dict[str, Any]:
        """Return cumulative cost and usage statistics."""
        return {
            "total_api_calls": self.total_api_calls,
            "total_input_tokens": self.total_input_tokens,
            "total_output_tokens": self.total_output_tokens,
            "total_cost_usd": round(self.total_cost_usd, 4),
            "model": self.model,
        }
