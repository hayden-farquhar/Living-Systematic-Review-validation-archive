"""Figure 3 (two-panel): the Papazian fabrication, as-run vs corrected.

Reviewer M4: the original single-panel Figure 3 embeds Papazian's FABRICATED
arm counts (32/150 vs 23/150) — the published forest plot literally contains
known-false values. This regenerates Figure 3 as two panels:

  A. As-run pool — exactly what the pipeline pooled (Papazian 32/150 vs 23/150).
  B. Corrected pool — true counts (Papazian 31/146 vs 21/138).

Both pools are computed with the RELEASED meta-analysis engine
(src/synthesise/meta_analysis) from raw counts; only Papazian's row differs.
The ~1% shift (RR 0.945 -> 0.935) is the demonstrated impact of the fabrication.
"""
from __future__ import annotations

import math
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _house_style as hs
hs.apply()

from src.synthesise.meta_analysis import StudyEffect, compute_log_risk_ratio, run_meta_analysis

# 5 contributing studies (statin arm vs control). Only Papazian differs A vs B.
BASE = [
    ("25268516", "McAuley 2014", 57, 259, 75, 281),
    ("23348980", "Kruger 2013", 18, 123, 24, 127),
    ("20959555", "Kruger 2011", 6, 75, 4, 75),
    ("19205663", "Novack 2009", 0, 42, 0, 41),
]
PAPAZIAN_ASRUN = ("24108510", "Papazian 2013", 32, 150, 23, 150)   # fabricated
PAPAZIAN_TRUE = ("24108510", "Papazian 2013", 31, 146, 21, 138)    # true


def build_effects(papazian):
    rows = BASE + [papazian]
    effects = []
    for pmid, label, ei, ti, ec, tc in rows:
        log_rr, var = compute_log_risk_ratio(ei, ti, ec, tc)
        effects.append(StudyEffect(pmid=pmid, label=label, log_effect=log_rr, variance=var,
                                   events_intervention=ei, total_intervention=ti,
                                   events_control=ec, total_control=tc))
    return effects


def panel(ax, effects, result, title, flag_papazian: bool):
    sorted_eff = sorted(effects, key=lambda e: e.label, reverse=True)
    n = len(sorted_eff)
    y_pooled = -1.5
    for i, e in enumerate(sorted_eff):
        is_pap = e.pmid == "24108510"
        colr = hs.OKABE_ITO["vermil"] if (is_pap and flag_papazian) else hs.OKABE_ITO["blue"]
        txtc = hs.OKABE_ITO["vermil"] if (is_pap and flag_papazian) else "black"
        rr = math.exp(e.log_effect)
        se = math.sqrt(e.variance)
        lo, hi = math.exp(e.log_effect - 1.96 * se), math.exp(e.log_effect + 1.96 * se)
        ax.plot([lo, hi], [i, i], color="black", linewidth=0.8)
        ax.plot(rr, i, "s", color=colr, markersize=math.sqrt(max(4, e.weight * 300)),
                markeredgecolor="black", markeredgewidth=0.5)
        ax.text(-0.05, i, e.label, ha="right", va="center", fontsize=8, color=txtc, fontweight=("bold" if (is_pap and flag_papazian) else "normal"),
                transform=ax.get_yaxis_transform())
        ax.text(-0.48, i, f"{e.events_intervention}/{e.total_intervention} vs {e.events_control}/{e.total_control}",
                ha="right", va="center", fontsize=7.5, color=txtc, transform=ax.get_yaxis_transform())
        ax.text(1.04, i, f"{rr:.2f} [{lo:.2f}, {hi:.2f}]", ha="left", va="center",
                fontsize=7.5, color=txtc, transform=ax.get_yaxis_transform())
    # pooled diamond
    pr, pl, pu = result.pooled_effect, result.pooled_effect_lower, result.pooled_effect_upper
    dh = 0.32
    ax.add_patch(plt.Polygon([(pl, y_pooled), (pr, y_pooled + dh), (pu, y_pooled), (pr, y_pooled - dh)],
                             closed=True, facecolor=hs.OKABE_ITO["blue"], edgecolor="black", linewidth=1))
    if result.prediction_interval_lower and result.prediction_interval_upper:
        ax.plot([result.prediction_interval_lower, result.prediction_interval_upper],
                [y_pooled, y_pooled], color=hs.OKABE_ITO["grey"], linewidth=1, linestyle="--")
    ax.text(-0.04, y_pooled, f"Pooled (k={result.n_studies})", ha="right", va="center",
            fontsize=8.5, fontweight="bold", transform=ax.get_yaxis_transform())
    ax.text(1.04, y_pooled, f"{pr:.3f} [{pl:.2f}, {pu:.2f}]", ha="left", va="center",
            fontsize=7.5, fontweight="bold", transform=ax.get_yaxis_transform())
    ax.axvline(x=1.0, color="black", linewidth=0.5)
    # headers
    hy = n + 0.4
    ax.text(-0.48, hy, "Statin vs Control (events/N)", ha="right", va="center", fontsize=7, fontweight="bold", transform=ax.get_yaxis_transform())
    ax.text(1.04, hy, "RR [95% CI]", ha="left", va="center", fontsize=7.5, fontweight="bold", transform=ax.get_yaxis_transform())
    ax.set_xscale("log")
    ax.set_xlim(0.1, 10)
    ax.set_xticks([0.1, 0.5, 1.0, 2.0, 10.0])
    ax.get_xaxis().set_major_formatter(plt.ScalarFormatter())
    ax.set_xlabel("Risk Ratio (log scale)", fontsize=9, labelpad=8)
    het = f"I² = {result.i_squared:.1f}%, τ² = {result.tau_squared:.4f}, Q = {result.cochran_q:.2f} (p = {result.cochran_q_p:.3f})"
    ax.text(0.5, -0.24, het, ha="center", va="top", fontsize=7.5, style="italic", transform=ax.transAxes)
    if flag_papazian:
        ax.text(0.5, -0.34, "Papazian row (orange): counts as extracted by the pipeline (fabricated); true counts 31/146 vs 21/138 (Panel B)",
                ha="center", va="top", fontsize=7, color=hs.OKABE_ITO["vermil"], transform=ax.transAxes)
    ax.set_ylim(y_pooled - 1.2, n + 0.9)
    ax.set_yticks([])
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.set_title(title, fontsize=10, fontweight="bold", pad=10)


def main():
    eff_a = build_effects(PAPAZIAN_ASRUN)
    res_a = run_meta_analysis(eff_a)
    eff_b = build_effects(PAPAZIAN_TRUE)
    res_b = run_meta_analysis(eff_b)

    fig, (axA, axB) = plt.subplots(1, 2, figsize=(16, 4.8))
    panel(axA, eff_a, res_a, "A  As-run pool (Papazian counts as extracted by the pipeline)", flag_papazian=True)
    panel(axB, eff_b, res_b, "B  Corrected pool (true Papazian counts)", flag_papazian=False)
    fig.text(0.5, 0.005,
             f"Substituting the true counts moves the pooled RR from {res_a.pooled_effect:.3f} to "
             f"{res_b.pooled_effect:.3f} (~{abs(res_a.pooled_effect - res_b.pooled_effect) / res_a.pooled_effect * 100:.0f}%): "
             "the fabricated value entered synthesis but its numerical impact was small.",
             ha="center", va="bottom", fontsize=8.5, style="italic")
    plt.tight_layout(rect=(0, 0.12, 1, 1))
    png = ROOT / "manuscript/figures/forest_plot.png"
    fig.savefig(png, dpi=600, bbox_inches="tight")
    hs.save_vector(fig, ROOT / "manuscript/figures/forest_plot.pdf")
    print("wrote", png, "+ forest_plot.pdf")
    print(f"As-run RR {res_a.pooled_effect:.4f} [{res_a.pooled_effect_lower:.4f}, {res_a.pooled_effect_upper:.4f}] I2={res_a.i_squared:.2f}")
    print(f"Corrected RR {res_b.pooled_effect:.4f} [{res_b.pooled_effect_lower:.4f}, {res_b.pooled_effect_upper:.4f}] I2={res_b.i_squared:.2f}")


if __name__ == "__main__":
    main()
