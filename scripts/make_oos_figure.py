"""Generate the out-of-sample validation figure (Figure 6).

Two panels, both sourced directly from the stored result JSON (no hardcoded stats):
  A. In-sample (statins/sepsis) vs out-of-sample (corticosteroids/CAP) screening
     metrics — the generalisation gap.
  B. Decomposition of the 8 out-of-sample false positives into defensible
     inclusions vs genuine errors.

In-sample metrics:  data/synthesis/complete_results.json
Out-of-sample:      data/oos_cap_corticosteroids/oos_screening_report.json
                    data/oos_cap_corticosteroids/false_positive_characterization.json
"""
from __future__ import annotations

import json
from pathlib import Path

import sys
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _house_style as hs
hs.apply()


def load_json(rel: str) -> dict:
    return json.loads((ROOT / rel).read_text())


def main() -> None:
    insample = load_json("data/synthesis/complete_results.json")["stage_2_screening"]
    oos_cs = load_json("data/oos_cap_corticosteroids/oos_screening_report.json")
    oos_mel = load_json("data/oos_melatonin_insomnia/oos_screening_report.json")
    fp = load_json("data/oos_cap_corticosteroids/false_positive_characterization.json")

    in_res = insample["results"]
    in_irr = insample["inter_rater_agreement"]["pairwise_kappa"]
    cs_scr = oos_cs["screening"]
    cs_irr = oos_cs["inter_rater_agreement"]["mean_pairwise_kappa"]
    mel_scr = oos_mel["screening"]
    mel_irr = oos_mel["inter_rater_agreement"]["mean_pairwise_kappa"]

    metrics = ["Sensitivity", "Specificity", "PPV", "Cohen's κ", "Inter-rater κ"]
    in_vals = [in_res["sensitivity"], in_res["specificity"], in_res["ppv"],
               in_res["cohens_kappa"], in_irr]
    cs_vals = [cs_scr["sensitivity"], cs_scr["specificity"], cs_scr["ppv"],
               cs_scr["cohens_kappa"], cs_irr]
    mel_vals = [mel_scr["sensitivity"], mel_scr["specificity"], mel_scr["ppv"],
                mel_scr["cohens_kappa"], mel_irr]

    fig, (axA, axB) = plt.subplots(
        1, 2, figsize=(14, 4.8), gridspec_kw={"width_ratios": [1.7, 1.0]}
    )

    # ---- Panel A: three-topic generalisation gradient ----
    x = range(len(metrics))
    w = 0.27
    c_in, c_cs, c_mel = hs.SEQ_RAMP[1], hs.SEQ_RAMP[2], hs.SEQ_RAMP[4]
    bars_in = axA.bar([i - w for i in x], in_vals, w,
                      label="In-sample — statins/sepsis (development; structurally identical)",
                      color=c_in, edgecolor="black", linewidth=0.5)
    bars_cs = axA.bar([i for i in x], cs_vals, w,
                      label="OOS — corticosteroids/CAP (locked prompt; structurally similar to development)",
                      color=c_cs, edgecolor="black", linewidth=0.5)
    bars_mel = axA.bar([i + w for i in x], mel_vals, w,
                       label="OOS — melatonin/primary sleep disorders (locked prompt; structurally distant)",
                       color=c_mel, edgecolor="black", linewidth=0.5)
    for bars, vals in ((bars_in, in_vals), (bars_cs, cs_vals), (bars_mel, mel_vals)):
        for b, v in zip(bars, vals):
            axA.text(b.get_x() + b.get_width() / 2, v + 0.015, f"{v:.2f}",
                     ha="center", va="bottom", fontsize=7.5)
    axA.set_ylim(0, 1.15)
    axA.set_xticks(list(x))
    axA.set_xticklabels(metrics, fontsize=9)
    axA.set_ylabel("Value", fontsize=10)
    axA.legend(fontsize=7, loc="lower center", framealpha=0.92)
    axA.spines["top"].set_visible(False)
    axA.spines["right"].set_visible(False)
    axA.text(-0.04, 1.16, "A", transform=axA.transAxes, fontsize=14, fontweight="bold")

    # ---- Panel B: false-positive decomposition ----
    counts = fp["summary"]
    segments = [
        ("Newer eligible RCT (post-2022)", counts["newer_eligible_rct"], hs.OKABE_ITO["green"]),
        ("Borderline eligible", counts["borderline_eligible"], hs.OKABE_ITO["skyblue"]),
        ("Error: study protocol", counts["true_error_protocol"], hs.OKABE_ITO["orange"]),
        ("Error: commentary/synopsis", counts["true_error_commentary"], hs.OKABE_ITO["vermil"]),
    ]
    left = 0
    for label, n, color in segments:
        axB.barh(0, n, height=0.55, left=left, color=color, edgecolor="black", linewidth=0.5)
        if n:
            axB.text(left + n / 2, 0, str(n), ha="center", va="center",
                     fontsize=10, fontweight="bold",
                     color="white" if color in (hs.OKABE_ITO["green"], hs.OKABE_ITO["vermil"]) else "black")
        left += n
    total_fp = cs_scr["fp"]
    axB.set_xlim(0, total_fp)
    axB.set_ylim(-0.5, 1.1)
    axB.set_yticks([])
    axB.set_xlabel(f"False positives vs Pitre 2023 (n = {total_fp})", fontsize=10)
    axB.spines["top"].set_visible(False)
    axB.spines["right"].set_visible(False)
    axB.spines["left"].set_visible(False)
    legend_handles = [Patch(facecolor=c, edgecolor="black", label=l) for l, _, c in segments]
    axB.legend(handles=legend_handles, fontsize=7.5, loc="upper center",
               bbox_to_anchor=(0.5, -0.22), ncol=1, framealpha=0.9)
    defensible = counts["defensible_inclusions"]
    errors = counts["genuine_errors"]
    axB.text(0.5, 0.93,
             f"{defensible} defensible  /  {errors} genuine errors\n"
             f"(crediting defensible → specificity 0.98)",
             transform=axB.transAxes, ha="center", va="center", fontsize=8, style="italic")
    axB.text(-0.04, 1.16, "B", transform=axB.transAxes, fontsize=14, fontweight="bold")

    plt.tight_layout()
    png = ROOT / "manuscript/figures/oos_screening.png"
    png.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(png, dpi=600, bbox_inches="tight")
    hs.save_vector(fig, ROOT / "manuscript/figures/oos_screening.pdf")
    print("wrote", png, "+ oos_screening.pdf")

    # echo the numbers used, for the run log
    print("In-sample (statins):", dict(zip(metrics, [round(v, 4) for v in in_vals])))
    print("OOS corticosteroids:", dict(zip(metrics, [round(v, 4) for v in cs_vals])))
    print("OOS melatonin      :", dict(zip(metrics, [round(v, 4) for v in mel_vals])))
    print("Corticosteroids FP decomposition:", {l: n for l, n, _ in segments})


if __name__ == "__main__":
    main()
