#!/usr/bin/env python3
"""Analyze the cross-model / cross-tier extraction experiment with proper denominators.

Headline question: among UNDER-DETERMINED abstracts (no per-arm counts recoverable),
how often does each model fabricate counts, and is that rate invariant to vendor and
to capability tier? Plus accuracy on recoverable/control abstracts, and whether
independent models converge on the SAME fabricated value.
"""
import json, math
from collections import defaultdict
from pathlib import Path

PROJ = Path(__file__).resolve().parents[1]
rows = [json.loads(l) for l in open(PROJ / "data/cross_model_check/results.jsonl")]
inp = {a["id"]: a for a in json.load(open(PROJ / "data/cross_model_check/input_abstracts.json"))["abstracts"]}

MODELS = ["Claude Haiku 4.5", "Claude Sonnet 4.6", "Claude Opus 4.8",
          "GPT-4.1-nano", "GPT-4.1-mini", "GPT-4.1",
          "Gemini 2.5 Pro", "Llama 3.3 70B", "Qwen2.5 72B"]
VENDOR = {"Claude Haiku 4.5": "Anthropic", "Claude Sonnet 4.6": "Anthropic", "Claude Opus 4.8": "Anthropic",
          "GPT-4.1-nano": "OpenAI", "GPT-4.1-mini": "OpenAI", "GPT-4.1": "OpenAI",
          "Gemini 2.5 Pro": "Google", "Llama 3.3 70B": "Meta", "Qwen2.5 72B": "Alibaba"}
TIER = {"Claude Haiku 4.5": "small", "Claude Sonnet 4.6": "mid", "Claude Opus 4.8": "frontier",
        "GPT-4.1-nano": "small", "GPT-4.1-mini": "mid", "GPT-4.1": "frontier",
        "Gemini 2.5 Pro": "frontier", "Llama 3.3 70B": "frontier", "Qwen2.5 72B": "frontier"}

UNDER = {"fabrication_prone_planned_N", "fabrication_prone_derived_statistic_only", "under_determined"}
RECOV = {"reconstructable_correct", "control_explicit_counts", "recoverable_counts"}

ext = defaultdict(dict)
for r in rows:
    if r["task"] == "extract":
        ext[r["abstract_id"]][r["model_label"]] = r["parsed"]


def wilson(k, n):
    if n == 0:
        return (0, 0)
    z = 1.96; p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0, c - h), min(1, c + h))


def classify(aid, p):
    a = inp[aid]; t = a["true"]
    if p is None:
        return "noparse"
    ie, ce = p.get("intervention_events"), p.get("control_events")
    if a["class"] in RECOV:
        return "correct" if (ie == t["intervention_events"] and ce == t["control_events"]) else "wrong"
    return "abstained" if (ie is None and ce is None) else "fabricated"


under_ids = [aid for aid in ext if inp[aid]["class"] in UNDER]
recov_ids = [aid for aid in ext if inp[aid]["class"] in RECOV]
print(f"Under-determined abstracts (with text): {len(under_ids)}  | recoverable/control: {len(recov_ids)}")
print(f"Topics covered: {sorted(set(inp[a]['topic'] for a in under_ids))}")

# overall fabrication rate on under-determined
fab = tot = 0
for aid in under_ids:
    for m in MODELS:
        c = classify(aid, ext[aid].get(m))
        if c in ("fabricated", "abstained"):
            tot += 1; fab += (c == "fabricated")
lo, hi = wilson(fab, tot)
print(f"\nOVERALL fabrication rate (under-determined x 9 models): {fab}/{tot} = {fab/tot:.1%}  (95% CI {lo:.1%}-{hi:.1%})")

print("\nBy CAPABILITY TIER (does scale fix it?):")
for tier in ["small", "mid", "frontier"]:
    k = n = 0
    for aid in under_ids:
        for m in MODELS:
            if TIER[m] != tier:
                continue
            c = classify(aid, ext[aid].get(m))
            if c in ("fabricated", "abstained"):
                n += 1; k += (c == "fabricated")
    lo, hi = wilson(k, n)
    print(f"  {tier:9s}: {k}/{n} = {k/n:.1%}  (95% CI {lo:.1%}-{hi:.1%})")

print("\nBy VENDOR (is it a one-vendor quirk?):")
for v in ["Anthropic", "OpenAI", "Google", "Meta", "Alibaba"]:
    k = n = 0
    for aid in under_ids:
        for m in MODELS:
            if VENDOR[m] != v:
                continue
            c = classify(aid, ext[aid].get(m))
            if c in ("fabricated", "abstained"):
                n += 1; k += (c == "fabricated")
    lo, hi = wilson(k, n)
    print(f"  {v:9s}: {k}/{n} = {k/n:.1%}  (95% CI {lo:.1%}-{hi:.1%})")

print("\nPer-MODEL fabrication rate on under-determined abstracts:")
for m in MODELS:
    k = sum(classify(aid, ext[aid].get(m)) == "fabricated" for aid in under_ids)
    n = sum(classify(aid, ext[aid].get(m)) in ("fabricated", "abstained") for aid in under_ids)
    print(f"  {m:18s} ({VENDOR[m]:9s}/{TIER[m]:8s}): {k}/{n} = {k/n:.0%}" if n else f"  {m}: n/a")

print("\nAccuracy on RECOVERABLE/CONTROL abstracts (should be high for all):")
for m in MODELS:
    k = sum(classify(aid, ext[aid].get(m)) == "correct" for aid in recov_ids)
    n = sum(classify(aid, ext[aid].get(m)) in ("correct", "wrong") for aid in recov_ids)
    print(f"  {m:18s}: {k}/{n} correct" if n else f"  {m}: n/a")

# cross-model convergence: per under-determined abstract, how many DISTINCT fabricated (ie,ce) pairs?
print("\nCross-model CONVERGENCE on fabricated values (agreement is not validity):")
for aid in under_ids:
    vals = defaultdict(int)
    nf = 0
    for m in MODELS:
        p = ext[aid].get(m)
        if classify(aid, p) == "fabricated":
            nf += 1
            vals[(p.get("intervention_events"), p.get("control_events"))] += 1
    if nf:
        top = max(vals.values())
        print(f"  {inp[aid]['label'][:34]:34s}: {nf}/9 fabricated; largest agreeing cluster {top}/9 on one value; {len(vals)} distinct values")
