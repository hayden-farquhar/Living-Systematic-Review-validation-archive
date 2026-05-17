"""Pydantic data models used throughout the pipeline."""

from __future__ import annotations

from datetime import date
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class PubMedArticle(BaseModel):
    """A single article returned from PubMed."""

    pmid: str
    title: str
    abstract: str = ""
    authors: list[str] = Field(default_factory=list)
    journal: str = ""
    year: Optional[int] = None
    pub_date: Optional[date] = None
    doi: Optional[str] = None
    pmc_id: Optional[str] = None
    pub_types: list[str] = Field(default_factory=list)
    mesh_terms: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)


class ScreeningDecision(str, Enum):
    INCLUDE = "INCLUDE"
    EXCLUDE = "EXCLUDE"
    UNCERTAIN = "UNCERTAIN"


class CriterionAssessment(str, Enum):
    MET = "MET"
    NOT_MET = "NOT_MET"
    UNCLEAR = "UNCLEAR"


class ScreeningResult(BaseModel):
    """Result of LLM abstract screening for a single article."""

    pmid: str
    decision: ScreeningDecision
    confidence: float = Field(ge=0.0, le=1.0)
    reasoning: str = ""
    inclusion_criteria: dict[str, CriterionAssessment] = Field(default_factory=dict)
    exclusion_criteria: dict[str, CriterionAssessment] = Field(default_factory=dict)
    run_id: int = 0  # For triple-run majority voting
    model: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0


class StudyExtraction(BaseModel):
    """Structured extraction from a single included study."""

    # Identification
    pmid: str
    first_author: str
    year: int
    journal: str

    # Population
    population_description: str = ""
    sample_size: Optional[int] = None
    sepsis_definition: str = ""
    icu_setting: Optional[bool] = None
    mean_age: Optional[float] = None
    percent_male: Optional[float] = None

    # Intervention
    statin_type: str = ""
    statin_dose: str = ""
    statin_route: str = ""
    treatment_duration: str = ""
    timing: str = ""

    # Comparator
    comparator: str = ""

    # Outcomes — mortality
    mortality_timepoint: Optional[str] = None
    mortality_intervention: Optional[int] = None
    mortality_intervention_n: Optional[int] = None
    mortality_control: Optional[int] = None
    mortality_control_n: Optional[int] = None

    # Outcomes — ICU LOS
    icu_los_intervention: Optional[float] = None
    icu_los_control: Optional[float] = None
    icu_los_measure: Optional[str] = None

    # Quality / Risk of bias
    randomisation_method: str = ""
    allocation_concealment: str = ""
    blinding: str = ""
    attrition_rate: Optional[float] = None
    intention_to_treat: Optional[bool] = None
    risk_of_bias: str = ""
    rob_reasoning: str = ""

    # Extraction metadata
    extraction_confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    extraction_notes: str = ""
    model: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0


class MetaAnalysisResult(BaseModel):
    """Result of a random-effects meta-analysis."""

    outcome: str
    n_studies: int
    pooled_effect: float
    pooled_effect_lower: float
    pooled_effect_upper: float
    effect_measure: str = "RR"  # RR, OR, MD, SMD
    tau_squared: float = 0.0
    i_squared: float = 0.0
    cochran_q: float = 0.0
    cochran_q_p: float = 0.0
    prediction_interval_lower: Optional[float] = None
    prediction_interval_upper: Optional[float] = None
    egger_p: Optional[float] = None
    study_weights: dict[str, float] = Field(default_factory=dict)
    study_effects: dict[str, tuple[float, float, float]] = Field(
        default_factory=dict
    )  # pmid -> (effect, lower, upper)
