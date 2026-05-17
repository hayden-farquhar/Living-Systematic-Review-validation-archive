"""Publication-quality forest plot generation."""

from __future__ import annotations

import math
from pathlib import Path

import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import numpy as np

from src.models import MetaAnalysisResult
from src.synthesise.meta_analysis import StudyEffect


def forest_plot(
    effects: list[StudyEffect],
    result: MetaAnalysisResult,
    title: str = "Forest Plot — Mortality",
    save_path: Path | str | None = None,
    figsize: tuple[float, float] = (12, None),
) -> plt.Figure:
    """Generate a publication-quality forest plot.

    Args:
        effects: Individual study effects (must have weights set).
        result: Pooled MetaAnalysisResult.
        title: Plot title.
        save_path: Optional path to save the figure.
        figsize: Figure width; height auto-calculated from n studies.

    Returns:
        Matplotlib Figure object.
    """
    n = len(effects)
    if figsize[1] is None:
        figsize = (figsize[0], max(4, 1.0 + n * 0.55 + 2.0))

    fig, ax = plt.subplots(1, 1, figsize=figsize)

    # Sort by year (extracted from label)
    sorted_effects = sorted(effects, key=lambda e: e.label, reverse=True)

    y_positions = list(range(n))
    y_pooled = -1.5  # Position for the diamond

    # Study-level data
    for i, e in enumerate(sorted_effects):
        y = y_positions[i]
        rr = math.exp(e.log_effect)
        se = math.sqrt(e.variance)
        lower = math.exp(e.log_effect - 1.96 * se)
        upper = math.exp(e.log_effect + 1.96 * se)

        # Horizontal CI line
        ax.plot([lower, upper], [y, y], color="black", linewidth=0.8)

        # Square sized by weight
        marker_size = max(4, e.weight * 300)
        ax.plot(rr, y, "s", color="#2171b5", markersize=math.sqrt(marker_size),
                markeredgecolor="black", markeredgewidth=0.5)

        # Study label (left of plot area)
        ax.text(-0.03, y, e.label, ha="right", va="center", fontsize=9,
                transform=ax.get_yaxis_transform())

        # Effect estimate text (right of plot area)
        ax.text(1.03, y, f"{rr:.2f} [{lower:.2f}, {upper:.2f}]",
                ha="left", va="center", fontsize=8,
                transform=ax.get_yaxis_transform())

        # Events text (far left — statin arm then control arm)
        ax.text(-0.22, y,
                f"{e.events_intervention}/{e.total_intervention}",
                ha="right", va="center", fontsize=8,
                transform=ax.get_yaxis_transform())
        ax.text(-0.36, y,
                f"{e.events_control}/{e.total_control}",
                ha="right", va="center", fontsize=8,
                transform=ax.get_yaxis_transform())

    # Pooled diamond
    pooled_rr = result.pooled_effect
    pooled_lower = result.pooled_effect_lower
    pooled_upper = result.pooled_effect_upper

    diamond_height = 0.35
    diamond = plt.Polygon([
        (pooled_lower, y_pooled),
        (pooled_rr, y_pooled + diamond_height),
        (pooled_upper, y_pooled),
        (pooled_rr, y_pooled - diamond_height),
    ], closed=True, facecolor="#2171b5", edgecolor="black", linewidth=1)
    ax.add_patch(diamond)

    # Prediction interval (dashed line through diamond)
    if result.prediction_interval_lower and result.prediction_interval_upper:
        ax.plot(
            [result.prediction_interval_lower, result.prediction_interval_upper],
            [y_pooled, y_pooled],
            color="gray", linewidth=1, linestyle="--",
        )

    # Pooled label
    ax.text(-0.03, y_pooled, f"Pooled (k={result.n_studies})",
            ha="right", va="center", fontsize=9, fontweight="bold",
            transform=ax.get_yaxis_transform())
    ax.text(1.03, y_pooled,
            f"{pooled_rr:.2f} [{pooled_lower:.2f}, {pooled_upper:.2f}]",
            ha="left", va="center", fontsize=8, fontweight="bold",
            transform=ax.get_yaxis_transform())

    # Null effect line
    ax.axvline(x=1.0, color="black", linewidth=0.5, linestyle="-")

    # Column headers
    header_y = n + 0.5
    ax.text(-0.03, header_y, "Study", ha="right", va="center", fontsize=9,
            fontweight="bold", transform=ax.get_yaxis_transform())
    ax.text(-0.22, header_y, "Statin\nevents/N", ha="right", va="center", fontsize=7,
            fontweight="bold", transform=ax.get_yaxis_transform())
    ax.text(-0.36, header_y, "Control\nevents/N", ha="right", va="center", fontsize=7,
            fontweight="bold", transform=ax.get_yaxis_transform())
    ax.text(1.03, header_y, "RR [95% CI]", ha="left", va="center",
            fontsize=9, fontweight="bold", transform=ax.get_yaxis_transform())

    # Axis labels
    ax.set_xlabel("Risk Ratio (log scale)", fontsize=10, labelpad=10)
    ax.set_xscale("log")
    ax.set_xlim(0.1, 10)
    ax.set_xticks([0.1, 0.2, 0.5, 1.0, 2.0, 5.0, 10.0])
    ax.get_xaxis().set_major_formatter(plt.ScalarFormatter())

    # Favours labels (below x-axis label)
    ax.text(0.3, -0.12, "← Favours statin", ha="center", va="top",
            fontsize=8, transform=ax.transAxes, color="gray")
    ax.text(0.7, -0.12, "Favours control →", ha="center", va="top",
            fontsize=8, transform=ax.transAxes, color="gray")

    # Heterogeneity annotation (below favours labels)
    het_text = (
        f"Heterogeneity: I² = {result.i_squared:.1f}%, "
        f"τ² = {result.tau_squared:.4f}, "
        f"Q = {result.cochran_q:.2f} (p = {result.cochran_q_p:.3f})"
    )
    ax.text(0.5, -0.18, het_text, ha="center", va="top", fontsize=8,
            transform=ax.transAxes, style="italic")

    # Clean up
    ax.set_ylim(y_pooled - 1.5, n + 1)
    ax.set_yticks([])
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_visible(False)

    plt.tight_layout()

    if save_path:
        path = Path(save_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(path, dpi=300, bbox_inches="tight")

    return fig


def funnel_plot(
    effects: list[StudyEffect],
    result: MetaAnalysisResult,
    save_path: Path | str | None = None,
) -> plt.Figure:
    """Generate a funnel plot for publication bias assessment."""
    fig, ax = plt.subplots(1, 1, figsize=(7, 5))

    log_effects = [e.log_effect for e in effects]
    se_values = [math.sqrt(e.variance) for e in effects]

    # Study points
    ax.scatter(log_effects, se_values, s=40, c="#2171b5",
               edgecolors="black", linewidth=0.5, zorder=3)

    # Pooled estimate line
    pooled_log = math.log(result.pooled_effect)
    ax.axvline(x=pooled_log, color="black", linewidth=0.5, linestyle="--")

    # Pseudo-confidence region (triangle)
    max_se = max(se_values) * 1.1
    z = 1.96
    triangle_x = [
        pooled_log - z * max_se, pooled_log, pooled_log + z * max_se,
    ]
    triangle_y = [max_se, 0, max_se]
    ax.fill(triangle_x, triangle_y, alpha=0.1, color="gray")
    ax.plot(
        [pooled_log - z * max_se, pooled_log, pooled_log + z * max_se],
        [max_se, 0, max_se],
        color="gray", linewidth=0.5, linestyle="--",
    )

    # Null effect line
    ax.axvline(x=0, color="gray", linewidth=0.5)

    # Labels
    ax.set_xlabel("ln(Risk Ratio)", fontsize=10)
    ax.set_ylabel("Standard Error", fontsize=10)
    # Title removed — provided in manuscript figure legend per journal requirements
    ax.invert_yaxis()

    # Egger's test annotation
    if result.egger_p is not None:
        ax.text(0.95, 0.95, f"Egger's p = {result.egger_p:.3f}",
                ha="right", va="top", fontsize=9,
                transform=ax.transAxes,
                bbox=dict(boxstyle="round,pad=0.3", facecolor="white",
                          edgecolor="gray", alpha=0.8))

    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    plt.tight_layout()

    if save_path:
        path = Path(save_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(path, dpi=300, bbox_inches="tight")

    return fig
