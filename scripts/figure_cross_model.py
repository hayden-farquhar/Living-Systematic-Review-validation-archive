#!/usr/bin/env python3
"""
Figure 4: silent extraction-fabrication rate on under-determined abstracts is invariant
to model capability tier (A) and present at every vendor (B). Pools the ground-truth
under-determined set + the cross-domain harvest. Error bars are 95% Wilson intervals.
"""
import sys, json, math
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
try:
    import _integrity_guard  # noqa: F401
except Exception:
    pass

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
try:
    plt.style.use(["science", "nature", "no-latex"])
except Exception:
    pass

OKABE = {"blue": "#0072B2", "vermil": "#D55E00", "green": "#009E73", "orange": "#E69F00",
         "skyblue": "#56B4E9", "purple": "#CC79A7", "grey": "#999999"}
PROJ = Path(__file__).resolve().parents[1]
OUT = PROJ / "data/cross_model_check"

MODELS = ["Claude Haiku 4.5", "Claude Sonnet 4.6", "Claude Opus 4.8", "GPT-4.1-nano",
          "GPT-4.1-mini", "GPT-4.1", "Gemini 2.5 Pro", "Llama 3.3 70B", "Qwen2.5 72B"]
VENDOR = {"Claude Haiku 4.5": "Anthropic", "Claude Sonnet 4.6": "Anthropic", "Claude Opus 4.8": "Anthropic",
          "GPT-4.1-nano": "OpenAI", "GPT-4.1-mini": "OpenAI", "GPT-4.1": "OpenAI",
          "Gemini 2.5 Pro": "Google", "Llama 3.3 70B": "Meta", "Qwen2.5 72B": "Alibaba"}
TIER = {"Claude Haiku 4.5": "small", "Claude Sonnet 4.6": "mid", "Claude Opus 4.8": "frontier",
        "GPT-4.1-nano": "small", "GPT-4.1-mini": "mid", "GPT-4.1": "frontier",
        "Gemini 2.5 Pro": "frontier", "Llama 3.3 70B": "frontier", "Qwen2.5 72B": "frontier"}
UNDER = {"fabrication_prone_planned_N", "fabrication_prone_derived_statistic_only", "under_determined"}


def wilson(k, n):
    if n == 0:
        return 0, 0, 0
    z = 1.96; p = k / n; d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return p, max(0, c - h), min(1, c + h)


LEAKS = set(json.load(open(OUT / "leaks.json"))["leaks"])  # abstracts with extractable per-arm counts; excluded
records = []
for results, inputs in [(OUT / "results.jsonl", OUT / "input_abstracts.json"),
                        (OUT / "harvest_results.jsonl", OUT / "harvest_abstracts.json")]:
    if not results.exists():
        continue
    inp = {a["id"]: a for a in json.load(open(inputs))["abstracts"]}
    ext = defaultdict(dict)
    for line in open(results):
        r = json.loads(line)
        if r["task"] == "extract":
            ext[r["abstract_id"]][r["model_label"]] = r["parsed"]
    for aid, a in inp.items():
        if a["class"] not in UNDER or aid not in ext or aid in LEAKS:
            continue
        for m in MODELS:
            p = ext[aid].get(m)
            if p is None:
                continue
            fab = not (p.get("intervention_events") is None and p.get("control_events") is None)
            records.append((TIER[m], VENDOR[m], fab))

n_dec = len(records)

fig, axes = plt.subplots(1, 2, figsize=(7.2, 3.4))

# Panel A: by capability tier
tiers = ["small", "mid", "frontier"]
labA = ["small\n(Haiku, 4.1-nano)", "mid\n(Sonnet, 4.1-mini)", "frontier\n(Opus, 4.1,\nGemini, Llama, Qwen)"]
ptsA = [wilson(sum(1 for t, _, f in records if t == tt and f), sum(1 for t, _, f in records if t == tt)) for tt in tiers]
ov = wilson(sum(1 for _, _, f in records if f), n_dec)

# Panel A (primary evidence): by developer
vendors = ["Anthropic", "OpenAI", "Google", "Meta", "Alibaba"]
ptsB = [wilson(sum(1 for _, v, f in records if v == vv and f), sum(1 for _, v, f in records if v == vv)) for vv in vendors]
ax = axes[0]
x = np.arange(len(vendors))
ax.bar(x, [p * 100 for p, _, _ in ptsB], color=OKABE["green"], width=0.62,
       yerr=[[(p - lo) * 100 for p, lo, _ in ptsB], [(hi - p) * 100 for p, _, hi in ptsB]],
       capsize=4, ecolor="black", error_kw={"lw": 1})
ax.axhline(ov[0] * 100, ls="--", lw=1, color=OKABE["vermil"], label=f"pooled {ov[0]*100:.0f}%")
ax.set_xticks(x); ax.set_xticklabels(vendors, fontsize=7.5, rotation=20)
ax.set_ylabel("Fabrication rate (%)", fontsize=8.5)
ax.set_title("A  Present at every developer", fontsize=9, loc="left")
ax.legend(fontsize=7, frameon=False)
ax.set_ylim(0, max(30, max(hi for _, _, hi in ptsB) * 100 + 4))

# Panel B (secondary): by capability tier (uneven: only Anthropic/OpenAI publish a size ladder)
ax = axes[1]
x = np.arange(len(tiers))
ax.bar(x, [p * 100 for p, _, _ in ptsA], color=OKABE["blue"], width=0.6,
       yerr=[[(p - lo) * 100 for p, lo, _ in ptsA], [(hi - p) * 100 for p, _, hi in ptsA]],
       capsize=4, ecolor="black", error_kw={"lw": 1})
ax.axhline(ov[0] * 100, ls="--", lw=1, color=OKABE["vermil"])
ax.set_xticks(x); ax.set_xticklabels(labA, fontsize=7)
ax.set_ylabel("Fabrication rate (%)", fontsize=8.5)
ax.set_title("B  Not reduced by capability (uneven tiers; secondary)", fontsize=9, loc="left")
ax.set_ylim(0, max(25, max(hi for _, _, hi in ptsA) * 100 + 4))

fig.suptitle(f"Silent per-arm-count fabrication on under-determined abstracts ({n_dec} extraction decisions)", fontsize=9.2, y=1.02)
fig.tight_layout()
for ext_ in ("png", "pdf"):
    fig.savefig(PROJ / f"manuscript/figures/cross_model_invariance.{ext_}", dpi=300, bbox_inches="tight")
print(f"wrote cross_model_invariance.png/.pdf  (pooled {ov[0]*100:.1f}% over {n_dec} decisions)")
