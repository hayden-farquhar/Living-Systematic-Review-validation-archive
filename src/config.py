"""Review configuration loader.

Loads a review_config.yaml file and provides structured access to
PICO criteria, search terms, screening criteria, and model settings.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "configs" / "review_config.yaml"


@dataclass
class ModelConfig:
    provider: str = "anthropic"
    model: str = ""
    temperature: float = 0.3
    n_runs: int = 3


@dataclass
class ReviewConfig:
    """Parsed review configuration."""

    title: str = ""
    authors: list[str] = field(default_factory=list)
    affiliation: str = ""

    # PICO
    population: str = ""
    intervention: str = ""
    comparator: str = ""
    primary_outcomes: list[str] = field(default_factory=list)
    secondary_outcomes: list[str] = field(default_factory=list)

    # Search
    intervention_terms_mesh: list[str] = field(default_factory=list)
    intervention_terms_free: list[str] = field(default_factory=list)
    population_terms_mesh: list[str] = field(default_factory=list)
    population_terms_free: list[str] = field(default_factory=list)
    study_type_filter: list[str] = field(default_factory=list)

    # Screening
    inclusion_criteria: list[dict[str, str]] = field(default_factory=list)
    exclusion_criteria: list[dict[str, str]] = field(default_factory=list)

    # Extraction
    mortality_timepoint_hierarchy: list[str] = field(default_factory=list)
    effect_measure: str = "RR"

    # Models
    screening_model: ModelConfig = field(default_factory=ModelConfig)
    extraction_model: ModelConfig = field(default_factory=ModelConfig)

    # Validation (optional)
    validation_pmids: list[str] = field(default_factory=list)

    # Raw config dict for anything else
    raw: dict[str, Any] = field(default_factory=dict)

    def build_search_query(self) -> str:
        """Assemble the Boolean PubMed search query from config terms."""
        intervention = " OR ".join(
            self.intervention_terms_mesh + self.intervention_terms_free
        )
        population = " OR ".join(
            self.population_terms_mesh + self.population_terms_free
        )
        study_type = " OR ".join(self.study_type_filter)
        return f"({intervention}) AND ({population}) AND ({study_type})"

    def build_screening_prompt(self) -> str:
        """Generate the screening prompt from config criteria."""
        inc_text = "\n".join(
            f'{i+1}. **{c["criterion"]}:** {c["description"]}'
            for i, c in enumerate(self.inclusion_criteria)
        )
        exc_text = "\n".join(
            f'{i+1}. **{c["criterion"]}:** {c["description"]}'
            for i, c in enumerate(self.exclusion_criteria)
        )

        inc_keys = "\n".join(
            f'    "{c["criterion"]}": "MET or NOT_MET or UNCLEAR"'
            for c in self.inclusion_criteria
        )
        exc_keys = "\n".join(
            f'    "{c["criterion"]}": "APPLIES or DOES_NOT_APPLY or UNCLEAR"'
            for c in self.exclusion_criteria
        )

        return f"""# Systematic Review Screening Prompt — Title/Abstract

You are an expert systematic review screener. Your task is to assess whether a study meets the inclusion criteria for the following systematic review.

## Review Protocol

**Title:** {self.title}
**Research Question:** In {self.population} (P), does {self.intervention} (I) compared to {self.comparator} (C) improve {', '.join(self.primary_outcomes)} (O)?

## Inclusion Criteria

{inc_text}

## Exclusion Criteria

{exc_text}

## Instructions

1. Read the title and abstract carefully.
2. For each **inclusion criterion**, assess whether it is **MET**, **NOT_MET**, or **UNCLEAR** from the available information.
3. For each **exclusion criterion**, assess whether it **APPLIES**, **DOES_NOT_APPLY**, or **UNCLEAR**.
4. Apply the "when in doubt, include" principle — only exclude if you are highly confident (>0.95) that an exclusion criterion is definitively met.
5. Provide your overall decision: **INCLUDE**, **EXCLUDE**, or **UNCERTAIN**.
6. Provide a confidence score from 0.0 to 1.0.
7. Explain your reasoning in 2–3 sentences.

IMPORTANT: Respond with ONLY the JSON object below. Do not include any text before or after the JSON.

## Article to Screen

**PMID:** {{pmid}}
**Title:** {{title}}
**Abstract:** {{abstract}}
**Publication Types:** {{pub_types}}
**MeSH Terms:** {{mesh_terms}}

## Your Assessment

{{
  "pmid": "{{pmid}}",
  "decision": "INCLUDE or EXCLUDE or UNCERTAIN",
  "confidence": 0.0,
  "reasoning": "Your 2-3 sentence explanation",
  "inclusion_criteria": {{
{inc_keys}
  }},
  "exclusion_criteria": {{
{exc_keys}
  }}
}}"""

    def build_extraction_prompt(self) -> str:
        """Generate the extraction prompt from config."""
        outcomes_list = ", ".join(self.primary_outcomes + self.secondary_outcomes)
        timepoints = " > ".join(self.mortality_timepoint_hierarchy) if self.mortality_timepoint_hierarchy else "hospital > 28-day > 90-day"

        return f"""# PICO and Effect Size Extraction Prompt

You are an expert data extractor for systematic reviews. Extract structured PICO elements and effect sizes from the following study.

## CRITICAL RULES

1. **Mortality fields must be INTEGER EVENT COUNTS, never percentages.** If the text reports "mortality was 22%" in a group of 259 patients, you must calculate and report 57 (= round(0.22 x 259)), not 22.
2. **You MUST provide arm-level sample sizes** (mortality_intervention_n and mortality_control_n). If total N is given and randomisation is 1:1, split accordingly.
3. **Preferred mortality timepoint hierarchy:** {timepoints}. Use the first available timepoint in this hierarchy.
4. **Extract only from the specific study identified below.** If the text describes multiple studies (e.g., a meta-analysis), extract NOTHING — return null for all clinical fields and note this in extraction_notes.
5. If a value is not explicitly stated and cannot be reliably calculated, use null. Do not guess.

## Review Context

**Population:** {self.population}
**Intervention:** {self.intervention}
**Comparator:** {self.comparator}
**Outcomes:** {outcomes_list}

## Article Metadata (from PubMed — use these for identification fields)

- **PMID:** {{pmid}}
- **First Author:** {{first_author}}
- **Year:** {{year}}
- **Journal:** {{journal}}
- **Title:** {{title}}

## Study Text (abstract or full text)

{{text}}

## Your Extraction

Respond with ONLY the JSON object below. Do not include any text before or after the JSON.

{{
  "pmid": "{{pmid}}",
  "first_author": "{{first_author}}",
  "year": {{year}},
  "journal": "{{journal}}",

  "population_description": "Brief description of enrolled population",
  "sample_size": null,
  "sample_size_intervention": null,
  "sample_size_control": null,
  "sepsis_definition": null,
  "icu_setting": null,
  "mean_age": null,
  "percent_male": null,

  "statin_type": null,
  "statin_dose": null,
  "statin_route": null,
  "treatment_duration": null,
  "timing": null,

  "comparator": null,

  "mortality_timepoint": null,
  "mortality_intervention": null,
  "mortality_intervention_n": null,
  "mortality_control": null,
  "mortality_control_n": null,
  "mortality_notes": null,

  "icu_los_intervention": null,
  "icu_los_control": null,
  "icu_los_measure": null,

  "hospital_los_intervention": null,
  "hospital_los_control": null,
  "hospital_los_measure": null,

  "extraction_confidence": 0.0,
  "extraction_notes": null
}}"""


def load_config(path: Path | str | None = None) -> ReviewConfig:
    """Load and parse a review configuration YAML file.

    Args:
        path: Path to the YAML config. Defaults to configs/review_config.yaml.

    Returns:
        A parsed ReviewConfig dataclass.
    """
    config_path = Path(path) if path else DEFAULT_CONFIG_PATH
    if not config_path.exists():
        logger.warning("Config not found at %s, using defaults", config_path)
        return ReviewConfig()

    with open(config_path) as f:
        raw = yaml.safe_load(f)

    pico = raw.get("pico", {})
    search = raw.get("search", {})
    screening = raw.get("screening", {})
    extraction = raw.get("extraction", {})
    models = raw.get("models", {})
    validation = raw.get("validation", {})
    review = raw.get("review", {})

    screening_model_raw = models.get("screening", {})
    extraction_model_raw = models.get("extraction", {})

    return ReviewConfig(
        title=review.get("title", ""),
        authors=review.get("authors", []),
        affiliation=review.get("affiliation", ""),
        population=pico.get("population", ""),
        intervention=pico.get("intervention", ""),
        comparator=pico.get("comparator", ""),
        primary_outcomes=pico.get("outcomes", {}).get("primary", []),
        secondary_outcomes=pico.get("outcomes", {}).get("secondary", []),
        intervention_terms_mesh=search.get("intervention_terms", {}).get("mesh", []),
        intervention_terms_free=search.get("intervention_terms", {}).get("free_text", []),
        population_terms_mesh=search.get("population_terms", {}).get("mesh", []),
        population_terms_free=search.get("population_terms", {}).get("free_text", []),
        study_type_filter=search.get("study_type_filter", []),
        inclusion_criteria=screening.get("inclusion_criteria", []),
        exclusion_criteria=screening.get("exclusion_criteria", []),
        mortality_timepoint_hierarchy=extraction.get("mortality_timepoint_hierarchy", []),
        effect_measure=extraction.get("effect_measure", "RR"),
        screening_model=ModelConfig(
            provider=screening_model_raw.get("provider", "anthropic"),
            model=screening_model_raw.get("model", "claude-haiku-4-5-20251001"),
            temperature=screening_model_raw.get("temperature", 0.3),
            n_runs=screening_model_raw.get("n_runs", 3),
        ),
        extraction_model=ModelConfig(
            provider=extraction_model_raw.get("provider", "anthropic"),
            model=extraction_model_raw.get("model", "claude-sonnet-4-20250514"),
            temperature=extraction_model_raw.get("temperature", 0.0),
        ),
        validation_pmids=validation.get("included_pmids", []),
        raw=raw,
    )
