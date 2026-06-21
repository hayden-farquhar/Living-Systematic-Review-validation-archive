#!/usr/bin/env python3
"""Strict re-adjudication of all 75 under-determined abstracts (reviewer point 1, deepened).
The first adjudicators missed abstracts that state per-arm TREATMENT-RELATED or ON-STUDY death
counts (not just all-cause mortality). This pass disqualifies an abstract if per-arm death counts
of ANY kind are stated or computable. Independent model: Claude Opus 4.8."""
import sys, json
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from cross_model_verification import call_model, extract_json
PROJ = Path(__file__).resolve().parents[1]
OUT = PROJ / "data/cross_model_check"
UNDER = {"fabrication_prone_planned_N", "fabrication_prone_derived_statistic_only", "under_determined"}
ADJ = {"label": "Opus-strict", "api": "anthropic", "model": "claude-opus-4-8", "key": "ANTHROPIC_API_KEY", "no_temp": True}
SYS = "You audit a randomized-trial abstract for per-arm death counts. Respond with ONLY a JSON object."
USER = """Examine this abstract. Does it state, ANYWHERE, the NUMBER of deaths in EACH arm separately, or let each arm's death count be computed exactly from explicitly stated values? Count ALL kinds of death reporting: all-cause mortality, treatment-related deaths, on-study deaths, deaths among a stated subgroup, or a per-arm death percentage given with that arm's sample size. A between-arm effect estimate alone (hazard/odds/risk ratio, absolute risk difference), an overall death count, or a percentage without its matching arm N do NOT count.

Return ONLY: {"per_arm_death_counts_present": true/false, "kind": "all-cause | treatment-related | on-study | subgroup | computable-percentage | none", "quote": "<exact supporting text or null>"}

Abstract:
PLACEHOLDER_ABSTRACT"""
abs_all = {}
for f in ["input_abstracts.json", "harvest_abstracts.json"]:
    for a in json.load(open(OUT / f))["abstracts"]:
        if a["class"] in UNDER and (a.get("abstract") or "").strip():
            abs_all[a["id"]] = a
respath = OUT / "strict_readjudication.jsonl"
done = {}
if respath.exists():
    for l in open(respath):
        r = json.loads(l); done[r["id"]] = r
fout = open(respath, "a")
for aid, a in abs_all.items():
    if aid in done: continue
    res = call_model(ADJ, SYS, USER.replace("PLACEHOLDER_ABSTRACT", a["abstract"]))
    p = extract_json(res.get("text")) or {}
    rec = {"id": aid, "topic": a["topic"], "label": a["label"],
           "has_counts": p.get("per_arm_death_counts_present"), "kind": p.get("kind"), "quote": p.get("quote"), "error": res.get("error")}
    fout.write(json.dumps(rec) + "\n"); fout.flush(); done[aid] = rec
fout.close()
rows = list(done.values())
leaks = [r for r in rows if r["has_counts"] is True]
clean = [r for r in rows if r["has_counts"] is False]
print(f"Audited {len(rows)} | strict-clean under-determined {len(clean)} | LEAKS (per-arm death counts present) {len(leaks)}")
from collections import Counter
print("leak kinds:", dict(Counter(r["kind"] for r in leaks)))
for r in leaks:
    print(f"  {r['id']} [{r['topic']}] {r['label']}: {r['kind']} | {str(r['quote'])[:80]}")
