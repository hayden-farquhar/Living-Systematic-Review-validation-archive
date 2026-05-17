"""Random-effects meta-analysis using the DerSimonian-Laird estimator.

Implements core meta-analytic methods from scratch for binary outcomes
(risk ratios) with full heterogeneity assessment, sensitivity analyses,
and publication bias testing.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from scipy import stats

from src.models import MetaAnalysisResult, StudyExtraction

logger = logging.getLogger(__name__)


@dataclass
class StudyEffect:
    """Effect estimate and variance for a single study."""

    pmid: str
    label: str  # e.g. "Kruger 2013"
    log_effect: float  # ln(RR) or ln(OR)
    variance: float  # variance of ln(effect)
    weight: float = 0.0  # inverse-variance weight (set during pooling)
    events_intervention: int = 0
    total_intervention: int = 0
    events_control: int = 0
    total_control: int = 0


@dataclass
class LeaveOneOutResult:
    """Result of leave-one-out sensitivity analysis."""

    excluded_study: str
    pooled_effect: float
    pooled_lower: float
    pooled_upper: float
    i_squared: float


@dataclass
class SubgroupResult:
    """Result of a subgroup meta-analysis."""

    subgroup: str
    n_studies: int
    pooled_rr: float
    pooled_lower: float
    pooled_upper: float
    i_squared: float


# ── Core functions ────────────────────────────────────────────────────


def compute_log_risk_ratio(
    events_i: int, total_i: int, events_c: int, total_c: int,
    continuity_correction: float = 0.5,
) -> tuple[float, float]:
    """Compute ln(RR) and its variance for a single study.

    Applies continuity correction when any cell is zero.

    Returns:
        (log_rr, variance)
    """
    # Apply continuity correction if needed
    if events_i == 0 or events_c == 0 or events_i == total_i or events_c == total_c:
        ei = events_i + continuity_correction
        ti = total_i + 2 * continuity_correction
        ec = events_c + continuity_correction
        tc = total_c + 2 * continuity_correction
    else:
        ei, ti, ec, tc = events_i, total_i, events_c, total_c

    risk_i = ei / ti
    risk_c = ec / tc

    log_rr = math.log(risk_i / risk_c)
    variance = (1 / ei - 1 / ti) + (1 / ec - 1 / tc)

    return log_rr, variance


def dersimonian_laird(
    effects: list[StudyEffect],
) -> tuple[float, float, float]:
    """DerSimonian-Laird random-effects pooled estimate.

    Args:
        effects: List of StudyEffect with log_effect and variance.

    Returns:
        (pooled_log_effect, pooled_variance, tau_squared)
    """
    if len(effects) == 0:
        return 0.0, 0.0, 0.0

    if len(effects) == 1:
        e = effects[0]
        return e.log_effect, e.variance, 0.0

    # Fixed-effect weights
    weights = np.array([1.0 / e.variance for e in effects])
    log_effects = np.array([e.log_effect for e in effects])

    sum_w = weights.sum()
    pooled_fe = (weights * log_effects).sum() / sum_w

    # Cochran's Q
    q = ((weights * (log_effects - pooled_fe) ** 2)).sum()
    df = len(effects) - 1

    # DerSimonian-Laird tau²
    c = sum_w - (weights**2).sum() / sum_w
    tau_sq = max(0.0, (q - df) / c)

    # Random-effects weights
    re_weights = np.array([1.0 / (e.variance + tau_sq) for e in effects])
    sum_re_w = re_weights.sum()
    pooled_re = (re_weights * log_effects).sum() / sum_re_w
    pooled_var = 1.0 / sum_re_w

    # Store weights back on effects
    for e, w in zip(effects, re_weights):
        e.weight = float(w / sum_re_w)

    return float(pooled_re), float(pooled_var), float(tau_sq)


def cochran_q_test(effects: list[StudyEffect]) -> tuple[float, float, int]:
    """Cochran's Q test for heterogeneity.

    Returns:
        (Q statistic, p-value, degrees of freedom)
    """
    if len(effects) < 2:
        return 0.0, 1.0, 0

    weights = np.array([1.0 / e.variance for e in effects])
    log_effects = np.array([e.log_effect for e in effects])
    pooled = (weights * log_effects).sum() / weights.sum()
    q = float((weights * (log_effects - pooled) ** 2).sum())
    df = len(effects) - 1
    p = float(1.0 - stats.chi2.cdf(q, df))

    return q, p, df


def i_squared(q: float, df: int) -> float:
    """Calculate I² heterogeneity statistic from Q and df."""
    if df <= 0 or q <= df:
        return 0.0
    return max(0.0, (q - df) / q * 100)


def prediction_interval(
    pooled: float, tau_sq: float, pooled_var: float, k: int,
    alpha: float = 0.05,
) -> tuple[float, float]:
    """Calculate the prediction interval for a new study.

    Uses t-distribution with k-2 degrees of freedom.
    """
    if k < 3:
        return float("-inf"), float("inf")

    t_crit = stats.t.ppf(1 - alpha / 2, df=k - 2)
    se = math.sqrt(tau_sq + pooled_var)
    lower = pooled - t_crit * se
    upper = pooled + t_crit * se

    return float(lower), float(upper)


def egger_test(effects: list[StudyEffect]) -> tuple[float, float]:
    """Egger's regression test for funnel plot asymmetry.

    Returns:
        (intercept, p-value)
    """
    if len(effects) < 3:
        return 0.0, 1.0

    precision = np.array([1.0 / math.sqrt(e.variance) for e in effects])
    standardised = np.array(
        [e.log_effect / math.sqrt(e.variance) for e in effects]
    )

    # Weighted linear regression: standardised_effect = a + b * precision
    slope, intercept, r_value, p_value, std_err = stats.linregress(
        precision, standardised
    )

    return float(intercept), float(p_value)


# ── High-level API ────────────────────────────────────────────────────


def prepare_effects(
    extractions: list[StudyExtraction],
) -> list[StudyEffect]:
    """Convert StudyExtractions to StudyEffects for meta-analysis.

    Skips studies without mortality event count data.
    """
    effects: list[StudyEffect] = []

    for ext in extractions:
        if (
            ext.mortality_intervention is None
            or ext.mortality_control is None
            or ext.mortality_intervention_n is None
            or ext.mortality_control_n is None
        ):
            logger.info(
                "Skipping PMID %s (%s %d): missing mortality data",
                ext.pmid, ext.first_author, ext.year,
            )
            continue

        # Skip zero-total arms
        if ext.mortality_intervention_n == 0 or ext.mortality_control_n == 0:
            continue

        log_rr, var = compute_log_risk_ratio(
            ext.mortality_intervention,
            ext.mortality_intervention_n,
            ext.mortality_control,
            ext.mortality_control_n,
        )

        effects.append(StudyEffect(
            pmid=ext.pmid,
            label=f"{ext.first_author} {ext.year}",
            log_effect=log_rr,
            variance=var,
            events_intervention=ext.mortality_intervention,
            total_intervention=ext.mortality_intervention_n,
            events_control=ext.mortality_control,
            total_control=ext.mortality_control_n,
        ))

    return effects


def run_meta_analysis(
    effects: list[StudyEffect],
    outcome_label: str = "Mortality",
) -> MetaAnalysisResult:
    """Run a full random-effects meta-analysis.

    Returns a MetaAnalysisResult with pooled RR, heterogeneity stats,
    prediction interval, and publication bias test.
    """
    if not effects:
        return MetaAnalysisResult(
            outcome=outcome_label,
            n_studies=0,
            pooled_effect=1.0,
            pooled_effect_lower=1.0,
            pooled_effect_upper=1.0,
        )

    # Pool effects
    pooled_log, pooled_var, tau_sq = dersimonian_laird(effects)

    # Confidence interval
    z = 1.96
    log_lower = pooled_log - z * math.sqrt(pooled_var)
    log_upper = pooled_log + z * math.sqrt(pooled_var)

    # Heterogeneity
    q, q_p, df = cochran_q_test(effects)
    i2 = i_squared(q, df)

    # Prediction interval
    pi_lower, pi_upper = prediction_interval(
        pooled_log, tau_sq, pooled_var, len(effects)
    )

    # Publication bias
    egger_intercept, egger_p = egger_test(effects)

    # Study-level data
    study_weights = {e.pmid: e.weight for e in effects}
    study_effects = {
        e.pmid: (
            math.exp(e.log_effect),
            math.exp(e.log_effect - 1.96 * math.sqrt(e.variance)),
            math.exp(e.log_effect + 1.96 * math.sqrt(e.variance)),
        )
        for e in effects
    }

    return MetaAnalysisResult(
        outcome=outcome_label,
        n_studies=len(effects),
        pooled_effect=math.exp(pooled_log),
        pooled_effect_lower=math.exp(log_lower),
        pooled_effect_upper=math.exp(log_upper),
        effect_measure="RR",
        tau_squared=tau_sq,
        i_squared=i2,
        cochran_q=q,
        cochran_q_p=q_p,
        prediction_interval_lower=math.exp(pi_lower) if pi_lower != float("-inf") else None,
        prediction_interval_upper=math.exp(pi_upper) if pi_upper != float("inf") else None,
        egger_p=egger_p,
        study_weights=study_weights,
        study_effects=study_effects,
    )


def leave_one_out(effects: list[StudyEffect]) -> list[LeaveOneOutResult]:
    """Leave-one-out sensitivity analysis.

    Re-runs the meta-analysis excluding each study in turn.
    """
    results: list[LeaveOneOutResult] = []

    for i, excluded in enumerate(effects):
        remaining = effects[:i] + effects[i + 1:]
        if not remaining:
            continue

        pooled_log, pooled_var, tau_sq = dersimonian_laird(remaining)
        q, _, df = cochran_q_test(remaining)
        i2 = i_squared(q, df)

        z = 1.96
        results.append(LeaveOneOutResult(
            excluded_study=excluded.label,
            pooled_effect=math.exp(pooled_log),
            pooled_lower=math.exp(pooled_log - z * math.sqrt(pooled_var)),
            pooled_upper=math.exp(pooled_log + z * math.sqrt(pooled_var)),
            i_squared=i2,
        ))

    return results


def subgroup_analysis(
    extractions: list[StudyExtraction],
    group_by: str = "statin_type",
) -> list[SubgroupResult]:
    """Run subgroup meta-analyses by a given field.

    Args:
        extractions: All included study extractions.
        group_by: Field name on StudyExtraction to group by.

    Returns:
        List of SubgroupResult, one per subgroup.
    """
    groups: dict[str, list[StudyExtraction]] = {}
    for ext in extractions:
        key = getattr(ext, group_by, None) or "Unknown"
        groups.setdefault(key, []).append(ext)

    results: list[SubgroupResult] = []
    for label, group_exts in sorted(groups.items()):
        effects = prepare_effects(group_exts)
        if not effects:
            continue

        pooled_log, pooled_var, _ = dersimonian_laird(effects)
        q, _, df = cochran_q_test(effects)
        i2 = i_squared(q, df)

        z = 1.96
        results.append(SubgroupResult(
            subgroup=label,
            n_studies=len(effects),
            pooled_rr=math.exp(pooled_log),
            pooled_lower=math.exp(pooled_log - z * math.sqrt(pooled_var)),
            pooled_upper=math.exp(pooled_log + z * math.sqrt(pooled_var)),
            i_squared=i2,
        ))

    return results
