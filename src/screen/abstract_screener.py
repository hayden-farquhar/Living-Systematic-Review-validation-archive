"""LLM-based abstract screening with triple-run majority voting."""

from __future__ import annotations

import json
import logging
import time
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

import anthropic
import jsonlines

from src.models import (
    CriterionAssessment,
    PubMedArticle,
    ScreeningDecision,
    ScreeningResult,
)

logger = logging.getLogger(__name__)

# Cost per million tokens (Claude 3.5 Haiku — cheap for screening)
COST_PER_M_INPUT = 0.80   # USD
COST_PER_M_OUTPUT = 4.00  # USD

DEFAULT_MODEL = "claude-haiku-4-5-20251001"
SCREENING_RUNS = 3
SCREENING_TEMPERATURE = 0.3


def _load_prompt_template() -> str:
    """Load the screening prompt template from prompts/screening_prompt.md."""
    prompt_path = Path(__file__).resolve().parents[2] / "prompts" / "screening_prompt.md"
    return prompt_path.read_text()


def _format_prompt(template: str, article: PubMedArticle) -> str:
    """Fill in the prompt template with article data.

    Uses str.replace instead of str.format to avoid conflicts with
    JSON curly braces in the prompt template.
    """
    result = template
    result = result.replace("{pmid}", article.pmid)
    result = result.replace("{title}", article.title)
    result = result.replace("{abstract}", article.abstract or "(No abstract available)")
    result = result.replace(
        "{pub_types}",
        ", ".join(article.pub_types) if article.pub_types else "Not specified",
    )
    result = result.replace(
        "{mesh_terms}",
        ", ".join(article.mesh_terms) if article.mesh_terms else "None",
    )
    return result


def _parse_llm_response(raw: str, pmid: str) -> dict[str, Any]:
    """Extract JSON from LLM response, handling markdown fences and trailing text."""
    text = raw.strip()
    # Strip markdown code fences if present
    if text.startswith("```"):
        lines = text.split("\n")
        lines = [l for l in lines if not l.strip().startswith("```")]
        text = "\n".join(lines)

    # Try parsing as-is first
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    # Find the first complete JSON object by matching braces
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


def _to_screening_result(
    parsed: dict[str, Any],
    pmid: str,
    run_id: int,
    model: str,
    input_tokens: int,
    output_tokens: int,
) -> ScreeningResult:
    """Convert parsed JSON dict to a ScreeningResult."""
    inclusion = {}
    for key, val in parsed.get("inclusion_criteria", {}).items():
        try:
            inclusion[key] = CriterionAssessment(val)
        except ValueError:
            inclusion[key] = CriterionAssessment.UNCLEAR

    exclusion = {}
    for key, val in parsed.get("exclusion_criteria", {}).items():
        try:
            exclusion[key] = CriterionAssessment(val)
        except ValueError:
            exclusion[key] = CriterionAssessment.UNCLEAR

    cost = (input_tokens * COST_PER_M_INPUT + output_tokens * COST_PER_M_OUTPUT) / 1_000_000

    return ScreeningResult(
        pmid=pmid,
        decision=ScreeningDecision(parsed.get("decision", "UNCERTAIN")),
        confidence=float(parsed.get("confidence", 0.5)),
        reasoning=parsed.get("reasoning", ""),
        inclusion_criteria=inclusion,
        exclusion_criteria=exclusion,
        run_id=run_id,
        model=model,
        prompt_tokens=input_tokens,
        completion_tokens=output_tokens,
        cost_usd=cost,
    )


class AbstractScreener:
    """Screen articles using an LLM with triple-run majority voting.

    Each article is screened N times (default 3) at low temperature.
    The final decision is the majority vote across runs. All individual
    run results and API call logs are preserved for reproducibility.
    """

    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        n_runs: int = SCREENING_RUNS,
        temperature: float = SCREENING_TEMPERATURE,
        log_dir: Path | str = "data/screened",
        input_cost_per_m: float = COST_PER_M_INPUT,
        output_cost_per_m: float = COST_PER_M_OUTPUT,
        prompt_template: str | None = None,
    ) -> None:
        self.client = anthropic.Anthropic()
        self.model = model
        self.n_runs = n_runs
        self.temperature = temperature
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.input_cost_per_m = input_cost_per_m
        self.output_cost_per_m = output_cost_per_m
        self._prompt_template = prompt_template or _load_prompt_template()

        # Cumulative stats
        self.total_input_tokens = 0
        self.total_output_tokens = 0
        self.total_cost_usd = 0.0
        self.total_api_calls = 0

    def screen_article(self, article: PubMedArticle) -> ScreeningResult:
        """Screen a single article with majority voting across N runs.

        Returns the consensus ScreeningResult. All individual run results
        are logged to the log directory.
        """
        prompt = _format_prompt(self._prompt_template, article)
        run_results: list[ScreeningResult] = []

        for run_id in range(self.n_runs):
            result = self._single_screen(prompt, article.pmid, run_id)
            run_results.append(result)

        # Log all individual runs
        self._log_runs(article, run_results)

        # Majority vote
        consensus = self._majority_vote(run_results)
        return consensus

    def screen_batch(
        self, articles: list[PubMedArticle]
    ) -> list[ScreeningResult]:
        """Screen a batch of articles sequentially.

        Returns a list of consensus ScreeningResults (one per article).
        """
        results: list[ScreeningResult] = []
        for i, article in enumerate(articles):
            logger.info(
                "Screening %d/%d: PMID %s — %s",
                i + 1,
                len(articles),
                article.pmid,
                article.title[:60],
            )
            result = self.screen_article(article)
            results.append(result)
            logger.info(
                "  → %s (confidence: %.2f)",
                result.decision.value,
                result.confidence,
            )
        return results

    def _single_screen(
        self, prompt: str, pmid: str, run_id: int
    ) -> ScreeningResult:
        """Execute a single screening API call."""
        self.total_api_calls += 1
        start = time.monotonic()

        try:
            response = self.client.messages.create(
                model=self.model,
                max_tokens=1024,
                temperature=self.temperature,
                messages=[{"role": "user", "content": prompt}],
            )
        except anthropic.APIError as e:
            logger.error("API error screening PMID %s run %d: %s", pmid, run_id, e)
            return ScreeningResult(
                pmid=pmid,
                decision=ScreeningDecision.UNCERTAIN,
                confidence=0.0,
                reasoning=f"API error: {e}",
                run_id=run_id,
                model=self.model,
            )

        elapsed = time.monotonic() - start
        raw_text = response.content[0].text
        input_tokens = response.usage.input_tokens
        output_tokens = response.usage.output_tokens

        self.total_input_tokens += input_tokens
        self.total_output_tokens += output_tokens
        cost = (
            input_tokens * self.input_cost_per_m
            + output_tokens * self.output_cost_per_m
        ) / 1_000_000
        self.total_cost_usd += cost

        logger.debug(
            "PMID %s run %d: %d in / %d out tokens, $%.4f, %.1fs",
            pmid, run_id, input_tokens, output_tokens, cost, elapsed,
        )

        try:
            parsed = _parse_llm_response(raw_text, pmid)
            return _to_screening_result(
                parsed, pmid, run_id, self.model, input_tokens, output_tokens
            )
        except (json.JSONDecodeError, KeyError, ValueError) as e:
            logger.warning(
                "Failed to parse response for PMID %s run %d: %s",
                pmid, run_id, e,
            )
            return ScreeningResult(
                pmid=pmid,
                decision=ScreeningDecision.UNCERTAIN,
                confidence=0.0,
                reasoning=f"Parse error: {e}. Raw: {raw_text[:200]}",
                run_id=run_id,
                model=self.model,
                prompt_tokens=input_tokens,
                completion_tokens=output_tokens,
                cost_usd=cost,
            )

    def _majority_vote(
        self, run_results: list[ScreeningResult]
    ) -> ScreeningResult:
        """Take majority vote across screening runs.

        If there's no clear majority, default to INCLUDE (high-sensitivity
        principle). The consensus result aggregates confidence scores and
        token usage from all runs.
        """
        decisions = [r.decision for r in run_results]
        counts = Counter(decisions)
        majority_decision, majority_count = counts.most_common(1)[0]

        # If no clear majority (e.g., all different), include by default
        if majority_count <= len(run_results) // 2:
            majority_decision = ScreeningDecision.INCLUDE

        # If any run says UNCERTAIN and majority is EXCLUDE, bump to UNCERTAIN
        if (
            majority_decision == ScreeningDecision.EXCLUDE
            and ScreeningDecision.UNCERTAIN in decisions
        ):
            # Only exclude if all non-UNCERTAIN runs agree on EXCLUDE
            non_uncertain = [d for d in decisions if d != ScreeningDecision.UNCERTAIN]
            if not all(d == ScreeningDecision.EXCLUDE for d in non_uncertain):
                majority_decision = ScreeningDecision.UNCERTAIN

        # Use the result from the majority that has the highest confidence
        majority_runs = [r for r in run_results if r.decision == majority_decision]
        if majority_runs:
            best = max(majority_runs, key=lambda r: r.confidence)
        else:
            best = run_results[0]

        # Build consensus result with aggregated stats
        total_input = sum(r.prompt_tokens for r in run_results)
        total_output = sum(r.completion_tokens for r in run_results)
        total_cost = sum(r.cost_usd for r in run_results)
        avg_confidence = sum(r.confidence for r in run_results) / len(run_results)

        agreement = majority_count / len(run_results)
        reasoning = (
            f"Majority vote: {majority_count}/{len(run_results)} runs → "
            f"{majority_decision.value} (agreement: {agreement:.0%}). "
            f"{best.reasoning}"
        )

        return ScreeningResult(
            pmid=best.pmid,
            decision=majority_decision,
            confidence=avg_confidence,
            reasoning=reasoning,
            inclusion_criteria=best.inclusion_criteria,
            exclusion_criteria=best.exclusion_criteria,
            run_id=-1,  # Indicates consensus
            model=self.model,
            prompt_tokens=total_input,
            completion_tokens=total_output,
            cost_usd=total_cost,
        )

    def _log_runs(
        self, article: PubMedArticle, run_results: list[ScreeningResult]
    ) -> None:
        """Log individual run results to a JSONL file for reproducibility."""
        log_path = self.log_dir / "screening_log.jsonl"
        timestamp = datetime.utcnow().isoformat()

        with jsonlines.open(log_path, mode="a") as writer:
            for result in run_results:
                record = {
                    "timestamp": timestamp,
                    "pmid": article.pmid,
                    "title": article.title,
                    "run_id": result.run_id,
                    "decision": result.decision.value,
                    "confidence": result.confidence,
                    "reasoning": result.reasoning,
                    "inclusion_criteria": {
                        k: v.value for k, v in result.inclusion_criteria.items()
                    },
                    "exclusion_criteria": {
                        k: v.value for k, v in result.exclusion_criteria.items()
                    },
                    "model": result.model,
                    "prompt_tokens": result.prompt_tokens,
                    "completion_tokens": result.completion_tokens,
                    "cost_usd": result.cost_usd,
                }
                writer.write(record)

    def get_cost_summary(self) -> dict[str, Any]:
        """Return cumulative cost and usage statistics."""
        return {
            "total_api_calls": self.total_api_calls,
            "total_input_tokens": self.total_input_tokens,
            "total_output_tokens": self.total_output_tokens,
            "total_cost_usd": round(self.total_cost_usd, 4),
            "model": self.model,
            "n_runs_per_article": self.n_runs,
            "temperature": self.temperature,
        }
