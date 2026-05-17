"""Compare LLM screening/extraction against human ground truth."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from src.models import ScreeningDecision, ScreeningResult
from src.validate.metrics import (
    ScreeningMetrics,
    calculate_screening_metrics,
    inter_rater_agreement,
)

logger = logging.getLogger(__name__)


def load_ground_truth(
    path: Path | str = "data/cochrane_reference/ground_truth.json",
) -> dict[str, Any]:
    """Load the reference ground truth dataset."""
    return json.loads(Path(path).read_text())


def get_included_pmids(ground_truth: dict[str, Any]) -> set[str]:
    """Extract the set of PMIDs that should be included."""
    return {
        study["pmid"]
        for study in ground_truth["included_studies"]
        if study.get("pmid")
    }


def evaluate_screening(
    screening_results: list[ScreeningResult],
    included_pmids: set[str],
    all_search_pmids: set[str] | None = None,
) -> ScreeningMetrics:
    """Evaluate LLM screening decisions against ground truth.

    Args:
        screening_results: LLM screening results (consensus decisions).
        included_pmids: Set of PMIDs that should be included (ground truth).
        all_search_pmids: Optional set of all PMIDs from the search. If
            provided, any PMIDs in included_pmids but not in screening_results
            are treated as false negatives.

    Returns:
        ScreeningMetrics comparing LLM decisions to ground truth.
    """
    screened_pmids = {r.pmid for r in screening_results}

    y_true: list[bool] = []
    y_pred: list[bool] = []

    for result in screening_results:
        is_included = result.pmid in included_pmids
        was_included = result.decision in (
            ScreeningDecision.INCLUDE,
            ScreeningDecision.UNCERTAIN,  # UNCERTAIN treated as include
        )
        y_true.append(is_included)
        y_pred.append(was_included)

    # Account for ground truth studies missing from screening results
    if all_search_pmids:
        missed = included_pmids - screened_pmids
        for pmid in missed:
            if pmid in all_search_pmids:
                # Study was in search results but not screened — treat as FN
                y_true.append(True)
                y_pred.append(False)
                logger.warning("Ground truth PMID %s was not screened", pmid)

    return calculate_screening_metrics(y_true, y_pred)


def evaluate_inter_rater(
    screening_log_path: Path | str = "data/screened/screening_log.jsonl",
    n_runs: int = 3,
) -> dict[str, float]:
    """Calculate inter-rater agreement from the screening log.

    Reads the JSONL log of individual screening runs and computes
    pairwise Cohen's kappa between LLM "reviewers".
    """
    import jsonlines

    # Group decisions by (pmid, run_id)
    by_pmid: dict[str, dict[int, str]] = {}
    with jsonlines.open(Path(screening_log_path)) as reader:
        for record in reader:
            pmid = record["pmid"]
            run_id = record["run_id"]
            if pmid not in by_pmid:
                by_pmid[pmid] = {}
            by_pmid[pmid][run_id] = record["decision"]

    # Build run-level decision lists (aligned by PMID order)
    pmid_order = sorted(by_pmid.keys())
    run_decisions: list[list[str]] = [[] for _ in range(n_runs)]
    for pmid in pmid_order:
        runs = by_pmid[pmid]
        for run_id in range(n_runs):
            decision = runs.get(run_id, "UNCERTAIN")
            run_decisions[run_id].append(decision)

    return inter_rater_agreement(run_decisions)


def generate_error_analysis(
    screening_results: list[ScreeningResult],
    included_pmids: set[str],
) -> dict[str, list[dict[str, Any]]]:
    """Identify and categorise screening errors for analysis.

    Returns:
        Dict with 'false_negatives' (missed studies) and
        'false_positives' (incorrectly included) lists, each containing
        the PMID, decision, confidence, and reasoning.
    """
    false_negatives: list[dict[str, Any]] = []
    false_positives: list[dict[str, Any]] = []

    for result in screening_results:
        is_included = result.pmid in included_pmids
        was_included = result.decision in (
            ScreeningDecision.INCLUDE,
            ScreeningDecision.UNCERTAIN,
        )

        if is_included and not was_included:
            false_negatives.append({
                "pmid": result.pmid,
                "decision": result.decision.value,
                "confidence": result.confidence,
                "reasoning": result.reasoning,
            })
        elif not is_included and was_included:
            false_positives.append({
                "pmid": result.pmid,
                "decision": result.decision.value,
                "confidence": result.confidence,
                "reasoning": result.reasoning,
            })

    logger.info(
        "Error analysis: %d false negatives, %d false positives",
        len(false_negatives),
        len(false_positives),
    )
    return {
        "false_negatives": false_negatives,
        "false_positives": false_positives,
    }
