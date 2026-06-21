"""Regenerate supplementary data figures S1 (funnel) and S3 (living-update forest)
to the portfolio Tier-1 house style (SciencePlots + Okabe-Ito), vector + raster.

S1: funnel plot of the development-topic k=5 pool (uninterpretable at k=5; shown
    only with Egger's p, per the supplement).
S3: cumulative living-update forest — baseline k=5 vs +Rashid 2025 k=6, using the
    stored pooled estimates (data/synthesis/living_update_comparison.json). The
    k=7 (+Agus) row was withdrawn in the manuscript and is not shown. Individual
    Rashid arm counts are not in the deposit, so only the exact stored pooled
    estimates are plotted (no per-study point is reconstructed).

S2 (PRISMA) and Figure 1 (architecture) are flowcharts (Mermaid domain) and are
out of scope for the matplotlib restyle.
"""
import json
import math
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _house_style as hs
hs.apply()

from src.synthesise.meta_analysis import StudyEffect, compute_log_risk_ratio, run_meta_analysis
from src.synthesise.forest_plot import funnel_plot

FIG = ROOT / "manuscript/figures"

# Development-topic k=5 pool as the pipeline actually pooled it (Papazian as-run
# counts), matching the headline RR 0.945 and the Egger p=0.46 reported in the
# supplement (S10). The S3 living-update baseline uses this same as-run pool.
ROWS = [
    ("25268516", "McAuley 2014", 57, 259, 75, 281),
    ("23348980", "Kruger 2013", 18, 123, 24, 127),
    ("20959555", "Kruger 2011", 6, 75, 4, 75),
    ("19205663", "Novack 2009", 0, 42, 0, 41),
    ("24108510", "Papazian 2013", 32, 150, 23, 150),
]


def effects():
    out = []
    for pmid, lab, ei, ti, ec, tc in ROWS:
        lr, v = compute_log_risk_ratio(ei, ti, ec, tc)
        out.append(StudyEffect(pmid=pmid, label=lab, log_effect=lr, variance=v,
                               events_intervention=ei, total_intervention=ti,
                               events_control=ec, total_control=tc))
    return out


def make_funnel():
    res = run_meta_analysis(effects())
    fig = funnel_plot(effects(), res, save_path=FIG / "funnel_plot.png")
    fig.savefig(FIG / "funnel_plot.pdf", bbox_inches="tight")
    plt.close(fig)
    print(f"S1 funnel: k=5, Egger p={res.egger_p:.3f}")


def make_living_forest():
    d = json.loads((ROOT / "data/synthesis/living_update_comparison.json").read_text())
    rows = [
        ("Baseline pool", d["baseline"]),
        ("+ Rashid 2025 (living update)", d["with_rashid_2025"]),
    ]
    fig, ax = plt.subplots(1, 1, figsize=(hs.COL["double"], 2.6))
    for i, (label, r) in enumerate(rows):
        y = len(rows) - 1 - i
        rr, lo, hi = r["rr"], r["lower"], r["upper"]
        ax.plot([lo, hi], [y, y], color="black", linewidth=1.0, zorder=2)
        dh = 0.16
        ax.add_patch(plt.Polygon([(lo, y), (rr, y + dh), (hi, y), (rr, y - dh)],
                                 closed=True, facecolor=hs.OKABE_ITO["blue"],
                                 edgecolor="black", linewidth=0.8, zorder=3))
        ax.text(-0.02, y, f"{label} (k={r['k']})", ha="right", va="center",
                fontsize=8, transform=ax.get_yaxis_transform())
        ax.text(1.02, y, f"{rr:.2f} [{lo:.2f}, {hi:.2f}];  I²={r['i_squared']:.1f}%",
                ha="left", va="center", fontsize=8, transform=ax.get_yaxis_transform())
    ax.axvline(x=1.0, color="black", linewidth=0.5)
    ax.set_xscale("log")
    ax.set_xlim(0.5, 2.0)
    ax.set_xticks([0.5, 0.7, 1.0, 1.5, 2.0])
    ax.get_xaxis().set_major_formatter(plt.ScalarFormatter())
    ax.set_xlabel("Pooled risk ratio (log scale)", fontsize=9)
    ax.set_ylim(-0.6, len(rows) - 0.2)
    ax.set_yticks([])
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    fig.savefig(FIG / "forest_plot_living.png", dpi=600, bbox_inches="tight")
    hs.save_vector(fig, FIG / "forest_plot_living.pdf")
    plt.close(fig)
    print(f"S3 living forest: baseline RR {rows[0][1]['rr']:.4f} -> +Rashid RR {rows[1][1]['rr']:.4f}")


if __name__ == "__main__":
    make_funnel()
    make_living_forest()
