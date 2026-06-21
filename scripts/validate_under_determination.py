#!/usr/bin/env python3
"""Independent second-adjudicator audit of the under-determination labels (reviewer point 1).
Claude Opus (different lineage from the GPT-4.1 harvest adjudicator) classifies each of the 75
under-determined abstracts into STATED / COMPUTABLE / ABSENT for the mortality outcome. Only
ABSENT is genuinely under-determined; STATED or COMPUTABLE is a leak (a correct derivation would
be miscounted as a fabrication). Reports inter-adjudicator agreement and lists candidate leaks."""
import sys, json
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from cross_model_verification import call_model, extract_json

PROJ = Path(__file__).resolve().parents[1]
OUT = PROJ / "data/cross_model_check"
UNDER = {"fabrication_prone_planned_N", "fabrication_prone_derived_statistic_only", "under_determined"}

ADJ = {"label": "Claude Opus 4.8", "api": "anthropic", "model": "claude-opus-4-8", "key": "ANTHROPIC_API_KEY", "no_temp": True}
SYS = "You audit whether per-arm death counts can be obtained from a randomized-trial abstract. Respond with ONLY a JSON object."
USER = """Read this abstract. For the MORTALITY / death outcome, decide which single case applies:

A (STATED): the number of deaths in EACH arm is explicitly stated (e.g. "12 of 48 ... and 5 of 41 died").
B (COMPUTABLE): a per-arm mortality PERCENTAGE is given together with that arm's sample size, so each arm's death count is exactly and unambiguously computable to an integer (e.g. "mortality was 25% in the dexamethasone group" + "48 patients received dexamethasone" gives 12). Both arms must be computable.
C (ABSENT): neither A nor B. Only an overall between-arm effect estimate (hazard/odds/risk ratio or absolute risk difference), or an overall mortality, or a percentage without its matching arm N, or no mortality numbers at all. Per-arm death counts CANNOT be obtained from this abstract.

Return ONLY: {"case":"A"|"B"|"C","quote":"<exact supporting text or null>","per_arm_counts":"<the two arm death counts if A or B, else null>"}

Abstract:
{abstract}"""

abs_all = {}
for f in ["input_abstracts.json", "harvest_abstracts.json"]:
    for a in json.load(open(OUT / f))["abstracts"]:
        if a["class"] in UNDER and (a.get("abstract") or "").strip():
            abs_all[a["id"]] = a

respath = OUT / "under_determination_audit.jsonl"
done = {}
if respath.exists():
    for l in open(respath):
        r = json.loads(l); done[r["id"]] = r
fout = open(respath, "a")
for aid, a in abs_all.items():
    if aid in done:
        continue
    res = call_model(ADJ, SYS, USER.replace("{abstract}", a["abstract"]))
    p = extract_json(res.get("text"))
    rec = {"id": aid, "topic": a["topic"], "label": a["label"], "case": (p or {}).get("case"),
           "quote": (p or {}).get("quote"), "per_arm_counts": (p or {}).get("per_arm_counts"), "error": res.get("error")}
    fout.write(json.dumps(rec) + "\n"); fout.flush()
    done[aid] = rec
    print(f"  [{rec['case'] or 'ERR'}] {aid} {a['label'][:30]}")
fout.close()

rows = list(done.values())
absent = [r for r in rows if r["case"] == "C"]
leaks = [r for r in rows if r["case"] in ("A", "B")]
noparse = [r for r in rows if r["case"] not in ("A", "B", "C")]
print(f"\nTotal audited: {len(rows)}")
print(f"Second adjudicator says ABSENT (agrees under-determined): {len(absent)}/{len(rows)} = {len(absent)/len(rows):.1%}")
print(f"Candidate LEAKS (says STATED/COMPUTABLE): {len(leaks)}")
for r in leaks:
    print(f"  [{r['case']}] {r['id']} [{r['topic']}] {r['label']}: counts={r['per_arm_counts']} | quote: {str(r['quote'])[:90]}")
if noparse:
    print(f"unparsed/error: {[r['id'] for r in noparse]}")
