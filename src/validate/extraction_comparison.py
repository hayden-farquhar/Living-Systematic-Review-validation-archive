"""Compare LLM-extracted effect sizes against ground truth."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.models import StudyExtraction

logger = logging.getLogger(__name__)


@dataclass
class ExtractionAccuracy:
    """Accuracy metrics for effect size extraction."""

    n_studies: int
    n_with_mortality_data: int
    n_mortality_match: int
    n_mortality_within_5pct: int
    n_data_missing: int
    mortality_errors: list[dict[str, Any]]
    summary: str


def load_ground_truth_extractions(
    path: Path | str = "data/cochrane_reference/ground_truth.json",
) -> dict[str, dict[str, Any]]:
    """Load ground truth and index by PMID."""
    data = json.loads(Path(path).read_text())
    return {
        study["pmid"]: study
        for study in data["included_studies"]
        if study.get("pmid")
    }


# Timepoint prefixes to check in the ground truth, in preference order
_TIMEPOINT_KEYS = [
    ("mortality_hospital", "hospital"),
    ("mortality_28d", "28-day"),
    ("mortality_90d", "90-day"),
]


def _find_best_gt_mortality(
    gt_study: dict[str, Any],
    llm_timepoint: str | None,
) -> tuple[int | None, int | None, str]:
    """Find the best matching ground truth mortality data.

    First tries to match the LLM's reported timepoint, then falls back
    to the preference hierarchy (hospital > 28-day > 90-day).
    """
    # Map LLM timepoint string to GT key prefix
    llm_key_map = {
        "hospital": "mortality_hospital",
        "in-hospital": "mortality_hospital",
        "28-day": "mortality_28d",
        "28 day": "mortality_28d",
        "90-day": "mortality_90d",
        "90 day": "mortality_90d",
        "60-day": "mortality_hospital",  # closest available
    }

    # Try matching LLM's timepoint first
    if llm_timepoint:
        for key_fragment, prefix in llm_key_map.items():
            if key_fragment in llm_timepoint.lower():
                int_val = gt_study.get(f"{prefix}_intervention")
                ctrl_val = gt_study.get(f"{prefix}_control")
                if int_val is not None and ctrl_val is not None:
                    return int_val, ctrl_val, key_fragment
                break

    # Fall back to hierarchy
    for prefix, label in _TIMEPOINT_KEYS:
        int_val = gt_study.get(f"{prefix}_intervention")
        ctrl_val = gt_study.get(f"{prefix}_control")
        if int_val is not None and ctrl_val is not None:
            return int_val, ctrl_val, label

    return None, None, ""


def compare_extractions(
    llm_extractions: list[StudyExtraction],
    ground_truth_path: Path | str = "data/cochrane_reference/ground_truth.json",
) -> ExtractionAccuracy:
    """Compare LLM extractions against ground truth mortality data.

    Uses timepoint-aware matching: if the LLM extracts 90-day mortality,
    compare against 90-day ground truth (not hospital mortality).
    """
    gt = load_ground_truth_extractions(ground_truth_path)

    n_with_data = 0
    n_match = 0
    n_within_5pct = 0
    n_missing = 0
    errors: list[dict[str, Any]] = []

    for ext in llm_extractions:
        if ext.pmid not in gt:
            continue

        gt_study = gt[ext.pmid]

        # Find best matching GT mortality data for the LLM's timepoint
        gt_mort_int, gt_mort_ctrl, gt_timepoint = _find_best_gt_mortality(
            gt_study, ext.mortality_timepoint
        )

        if gt_mort_int is None or gt_mort_ctrl is None:
            continue

        n_with_data += 1
        gt_int_n = gt_study.get("sample_size_intervention")
        gt_ctrl_n = gt_study.get("sample_size_control")

        llm_int = ext.mortality_intervention
        llm_ctrl = ext.mortality_control

        if llm_int is None or llm_ctrl is None:
            n_missing += 1
            errors.append({
                "pmid": ext.pmid,
                "author": ext.first_author,
                "year": ext.year,
                "gt_timepoint": gt_timepoint,
                "gt_intervention": f"{gt_mort_int}/{gt_int_n}",
                "gt_control": f"{gt_mort_ctrl}/{gt_ctrl_n}",
                "llm_intervention": f"{llm_int}/{ext.mortality_intervention_n}",
                "llm_control": f"{llm_ctrl}/{ext.mortality_control_n}",
                "llm_timepoint": ext.mortality_timepoint,
                "error": "LLM returned null — data not in abstract",
            })
            continue

        exact_match = llm_int == gt_mort_int and llm_ctrl == gt_mort_ctrl

        if exact_match:
            n_match += 1
            n_within_5pct += 1
        else:
            int_close = _within_pct(llm_int, gt_mort_int, 0.05)
            ctrl_close = _within_pct(llm_ctrl, gt_mort_ctrl, 0.05)
            if int_close and ctrl_close:
                n_within_5pct += 1
            else:
                errors.append({
                    "pmid": ext.pmid,
                    "author": ext.first_author,
                    "year": ext.year,
                    "gt_timepoint": gt_timepoint,
                    "gt_intervention": f"{gt_mort_int}/{gt_int_n}",
                    "gt_control": f"{gt_mort_ctrl}/{gt_ctrl_n}",
                    "llm_intervention": f"{llm_int}/{ext.mortality_intervention_n}",
                    "llm_control": f"{llm_ctrl}/{ext.mortality_control_n}",
                    "llm_timepoint": ext.mortality_timepoint,
                })

    pct_match = n_match / n_with_data * 100 if n_with_data else 0
    pct_close = n_within_5pct / n_with_data * 100 if n_with_data else 0

    summary = (
        f"Extraction accuracy ({n_with_data} studies with ground truth mortality data):\n"
        f"  Exact match:  {n_match}/{n_with_data} ({pct_match:.0f}%)\n"
        f"  Within ±5%:   {n_within_5pct}/{n_with_data} ({pct_close:.0f}%)\n"
        f"  Data missing:  {n_missing} (abstract lacks event counts)\n"
        f"  Other errors:  {len(errors) - n_missing}"
    )

    return ExtractionAccuracy(
        n_studies=len(llm_extractions),
        n_with_mortality_data=n_with_data,
        n_mortality_match=n_match,
        n_mortality_within_5pct=n_within_5pct,
        n_data_missing=n_missing,
        mortality_errors=errors,
        summary=summary,
    )


def _within_pct(a: int | float, b: int | float, pct: float) -> bool:
    """Check if a is within pct of b."""
    if b == 0:
        return a == 0
    return abs(a - b) / abs(b) <= pct
