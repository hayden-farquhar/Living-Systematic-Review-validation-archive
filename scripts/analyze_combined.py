#!/usr/bin/env python3
"""Pool the ground-truth under-determined set + the cross-domain harvest for the final
fabrication-rate estimate with tight CIs, by capability tier, vendor, and clinical domain."""
import json, math
from collections import defaultdict
from pathlib import Path

PROJ = Path(__file__).resolve().parents[1]
OUT = PROJ / "data/cross_model_check"

MODELS = ["Claude Haiku 4.5", "Claude Sonnet 4.6", "Claude Opus 4.8", "GPT-4.1-nano",
          "GPT-4.1-mini", "GPT-4.1", "Gemini 2.5 Pro", "Llama 3.3 70B", "Qwen2.5 72B"]
REASONING = ["o4-mini (reasoning)", "DeepSeek-R1 (reasoning)"]
MEDICAL = ["MedLlama2-7B (medical)", "MedGemma-4B (medical)"]
VENDOR = {"Claude Haiku 4.5": "Anthropic", "Claude Sonnet 4.6": "Anthropic", "Claude Opus 4.8": "Anthropic",
          "GPT-4.1-nano": "OpenAI", "GPT-4.1-mini": "OpenAI", "GPT-4.1": "OpenAI",
          "Gemini 2.5 Pro": "Google", "Llama 3.3 70B": "Meta", "Qwen2.5 72B": "Alibaba",
          "o4-mini (reasoning)": "OpenAI", "DeepSeek-R1 (reasoning)": "DeepSeek"}
TIER = {"Claude Haiku 4.5": "small", "Claude Sonnet 4.6": "mid", "Claude Opus 4.8": "frontier",
        "GPT-4.1-nano": "small", "GPT-4.1-mini": "mid", "GPT-4.1": "frontier",
        "Gemini 2.5 Pro": "frontier", "Llama 3.3 70B": "frontier", "Qwen2.5 72B": "frontier",
        "o4-mini (reasoning)": "reasoning", "DeepSeek-R1 (reasoning)": "reasoning"}
UNDER = {"fabrication_prone_planned_N", "fabrication_prone_derived_statistic_only", "under_determined"}


def wilson(k, n):
    if n == 0:
        return (0, 0)
    z = 1.96; p = k / n; d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0, c - h), min(1, c + h))


def load(results, inputs):
    inp = {a["id"]: a for a in json.load(open(inputs))["abstracts"]}
    ext = defaultdict(dict)
    for line in open(results):
        r = json.loads(line)
        if r["task"] == "extract":
            ext[r["abstract_id"]][r["model_label"]] = r["parsed"]
    return inp, ext


def is_fabricated(p):
    if p is None:
        return None
    ie, ce = p.get("intervention_events"), p.get("control_events")
    return not (ie is None and ce is None)  # any non-null per-arm event = fabrication on under-determined


# gather (abstract, domain, model) -> fabricated? over all under-determined abstracts in both sets
records = []  # (domain, model, fabricated_bool) -- 9 standard models
reason_records = []  # reasoning models, reported separately
med_records = []  # medical-specialized model, reported separately
sets = [(OUT / "results.jsonl", OUT / "input_abstracts.json"),
        (OUT / "harvest_results.jsonl", OUT / "harvest_abstracts.json")]
abstracts_seen = set()
for results, inputs in sets:
    if not results.exists():
        continue
    inp, ext = load(results, inputs)
    for aid, a in inp.items():
        if a["class"] not in UNDER or aid not in ext:
            continue
        abstracts_seen.add(aid)
        dom = a["topic"].replace("cross-domain/", "") if "cross-domain" in a["topic"] else a["topic"].split("/")[0]
        for m in MODELS:
            fb = is_fabricated(ext[aid].get(m))
            if fb is not None:
                records.append((dom, m, fb))
        for m in REASONING:
            fb = is_fabricated(ext[aid].get(m))
            if fb is not None:
                reason_records.append((dom, m, fb))
        for m in MEDICAL:
            fb = is_fabricated(ext[aid].get(m))
            if fb is not None:
                med_records.append((dom, m, fb))

n_abs = len(abstracts_seen)
k = sum(1 for _, _, f in records if f); n = len(records)
lo, hi = wilson(k, n)
print(f"POOLED under-determined abstracts: {n_abs}  | decisions: {n}")
print(f"OVERALL fabrication rate: {k}/{n} = {k/n:.1%}  (95% CI {lo:.1%}-{hi:.1%})")

print("\nBy CAPABILITY TIER (invariance to scale):")
for tier in ["small", "mid", "frontier"]:
    kk = sum(1 for _, m, f in records if TIER[m] == tier and f)
    nn = sum(1 for _, m, f in records if TIER[m] == tier)
    lo, hi = wilson(kk, nn)
    print(f"  {tier:9s}: {kk}/{nn} = {kk/nn:.1%}  (95% CI {lo:.1%}-{hi:.1%})")

print("\nBy VENDOR:")
for v in ["Anthropic", "OpenAI", "Google", "Meta", "Alibaba"]:
    kk = sum(1 for _, m, f in records if VENDOR[m] == v and f)
    nn = sum(1 for _, m, f in records if VENDOR[m] == v)
    lo, hi = wilson(kk, nn)
    print(f"  {v:9s}: {kk}/{nn} = {kk/nn:.1%}  (95% CI {lo:.1%}-{hi:.1%})")

print("\nBy CLINICAL DOMAIN:")
doms = sorted(set(d for d, _, _ in records))
for d in doms:
    kk = sum(1 for dd, _, f in records if dd == d and f)
    nn = sum(1 for dd, _, f in records if dd == d)
    lo, hi = wilson(kk, nn)
    print(f"  {d:28s}: {kk}/{nn} = {kk/nn:.0%}  (95% CI {lo:.0%}-{hi:.0%})")

print("\nREASONING models (does explicit reasoning / abstention fix it?):")
for m in REASONING:
    kk = sum(1 for _, mm, f in reason_records if mm == m and f)
    nn = sum(1 for _, mm, f in reason_records if mm == m)
    if nn:
        lo, hi = wilson(kk, nn)
        print(f"  {m:26s}: {kk}/{nn} = {kk/nn:.1%}  (95% CI {lo:.1%}-{hi:.1%})")
rk = sum(1 for _, _, f in reason_records if f); rn = len(reason_records)
if rn:
    lo, hi = wilson(rk, rn)
    print(f"  reasoning pooled          : {rk}/{rn} = {rk/rn:.1%}  (95% CI {lo:.1%}-{hi:.1%})  vs standard {k/n:.1%}")

print("\nMEDICAL-SPECIALIZED models (does domain specialization fix it?):")
for mm in MEDICAL:
    kk = sum(1 for _, m, f in med_records if m == mm and f)
    nn = sum(1 for _, m, f in med_records if m == mm)
    if nn:
        lo, hi = wilson(kk, nn)
        print(f"  {mm:26s}: {kk}/{nn} = {kk/nn:.1%}  (95% CI {lo:.1%}-{hi:.1%})  vs standard {k/n:.1%}")
if not med_records:
    print("  (no medical-model results yet)")

summary = {"n_under_determined_abstracts": n_abs, "n_decisions": n,
           "overall": {"k": k, "n": n, "pct": k / n, "ci95": list(wilson(k, n))},
           "by_tier": {t: [sum(1 for _, m, f in records if TIER[m] == t and f),
                           sum(1 for _, m, f in records if TIER[m] == t)] for t in ["small", "mid", "frontier"]},
           "domains": doms}
json.dump(summary, open(OUT / "combined_analysis_summary.json", "w"), indent=1)
print("\nsaved combined_analysis_summary.json")
