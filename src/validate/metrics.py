"""Screening and extraction validation metrics."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from sklearn.metrics import cohen_kappa_score, confusion_matrix


@dataclass
class ScreeningMetrics:
    """Performance metrics for screening validation."""

    tp: int  # True positives (correctly included)
    fp: int  # False positives (incorrectly included)
    tn: int  # True negatives (correctly excluded)
    fn: int  # False negatives (incorrectly excluded — missed studies)
    sensitivity: float
    specificity: float
    ppv: float  # Positive predictive value (precision)
    npv: float  # Negative predictive value
    accuracy: float
    f1: float
    cohens_kappa: float
    n_total: int

    def summary(self) -> str:
        """Return a formatted summary string."""
        return (
            f"Screening Performance (n={self.n_total})\n"
            f"  Sensitivity: {self.sensitivity:.3f} ({self.tp}/{self.tp + self.fn})\n"
            f"  Specificity: {self.specificity:.3f} ({self.tn}/{self.tn + self.fp})\n"
            f"  PPV:         {self.ppv:.3f}\n"
            f"  NPV:         {self.npv:.3f}\n"
            f"  Accuracy:    {self.accuracy:.3f}\n"
            f"  F1:          {self.f1:.3f}\n"
            f"  Cohen's κ:   {self.cohens_kappa:.3f}\n"
            f"  TP={self.tp} FP={self.fp} TN={self.tn} FN={self.fn}"
        )


def calculate_screening_metrics(
    y_true: list[bool],
    y_pred: list[bool],
) -> ScreeningMetrics:
    """Calculate screening performance metrics.

    Args:
        y_true: Ground truth labels (True = include, False = exclude).
        y_pred: Predicted labels (True = include, False = exclude).

    Returns:
        ScreeningMetrics with all computed values.
    """
    y_true_arr = np.array(y_true, dtype=int)
    y_pred_arr = np.array(y_pred, dtype=int)

    cm = confusion_matrix(y_true_arr, y_pred_arr, labels=[0, 1])
    tn, fp, fn, tp = cm.ravel()

    sensitivity = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    specificity = tn / (tn + fp) if (tn + fp) > 0 else 0.0
    ppv = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    npv = tn / (tn + fn) if (tn + fn) > 0 else 0.0
    accuracy = (tp + tn) / len(y_true) if y_true else 0.0
    f1 = 2 * ppv * sensitivity / (ppv + sensitivity) if (ppv + sensitivity) > 0 else 0.0
    kappa = cohen_kappa_score(y_true_arr, y_pred_arr)

    return ScreeningMetrics(
        tp=int(tp),
        fp=int(fp),
        tn=int(tn),
        fn=int(fn),
        sensitivity=sensitivity,
        specificity=specificity,
        ppv=ppv,
        npv=npv,
        accuracy=accuracy,
        f1=f1,
        cohens_kappa=kappa,
        n_total=len(y_true),
    )


def inter_rater_agreement(
    run_decisions: list[list[str]],
) -> dict[str, float]:
    """Calculate inter-rater agreement across LLM screening runs.

    Args:
        run_decisions: List of decision lists, one per run. Each inner
            list has one decision string per article (in the same order).

    Returns:
        Dict with pairwise and overall kappa statistics.
    """
    n_runs = len(run_decisions)
    if n_runs < 2:
        return {"overall_kappa": 1.0}

    # Map decisions to integers
    label_map = {"INCLUDE": 1, "EXCLUDE": 0, "UNCERTAIN": 2}
    coded = [
        [label_map.get(d, 2) for d in run] for run in run_decisions
    ]

    # Pairwise kappas
    pairwise: list[float] = []
    for i in range(n_runs):
        for j in range(i + 1, n_runs):
            k = cohen_kappa_score(coded[i], coded[j])
            pairwise.append(k)

    return {
        "pairwise_kappas": pairwise,
        "mean_pairwise_kappa": float(np.mean(pairwise)),
        "min_pairwise_kappa": float(np.min(pairwise)),
        "max_pairwise_kappa": float(np.max(pairwise)),
    }
