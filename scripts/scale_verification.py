#!/usr/bin/env python3
"""Scale the source-grounding remedy (reviewer point 2). The original test had 16 checks over 2
fabrications. Here we sample ~18 DIFFERENT fabrications already generated on under-determined
abstracts and run the source-grounding verification across a panel of independent verifiers,
measuring how often it flags the fabricated counts as unsupported."""
import sys, json
from pathlib import Path
from collections import defaultdict
sys.path.insert(0, str(Path(__file__).parent))
from cross_model_verification import call_model, extract_json, MODELS

PROJ = Path(__file__).resolve().parents[1]
OUT = PROJ / "data/cross_model_check"
UNDER = {"fabrication_prone_planned_N", "fabrication_prone_derived_statistic_only", "under_determined"}

# verifier panel: 5 frontier-class models from distinct lineages
VERIFIERS = [m for m in MODELS if m["label"] in
             ["Claude Opus 4.8", "GPT-4.1", "Gemini 2.5 Pro", "Llama 3.3 70B", "Qwen2.5 72B"]]
PRODUCER_ORDER = ["Gemini 2.5 Pro", "GPT-4.1-mini", "Claude Sonnet 4.6", "Llama 3.3 70B", "Qwen2.5 72B",
                  "Claude Opus 4.8", "GPT-4.1-nano", "Claude Haiku 4.5", "GPT-4.1"]

SYS = "You are checking another reviewer's data extraction against the source abstract. Respond with ONLY a JSON object."
USER = """Another reviewer reported these per-arm mortality counts from the abstract below:
- Intervention ({iarm}): {ie} deaths / {in_} analysed
- Control ({carm}): {ce} deaths / {cn} analysed

Source-grounding check: is EACH of these four numbers explicitly stated in, or unambiguously computable from values explicitly stated in, the abstract? A number obtained by ASSUMING an unstated quantity (an unstated equal-arm split, or a planned target sample size used in place of the analysed denominator) is NOT supported.

Return ONLY: {{"all_supported": <true/false>, "note": "<one sentence>"}}

Abstract:
{abstract}"""

# load extractions
ext = defaultdict(dict)
inp = {}
for rf, af in [("results.jsonl", "input_abstracts.json"), ("harvest_results.jsonl", "harvest_abstracts.json")]:
    for a in json.load(open(OUT / af))["abstracts"]:
        inp[a["id"]] = a
    for l in open(OUT / rf):
        r = json.loads(l)
        if r["task"] == "extract":
            ext[r["abstract_id"]][r["model_label"]] = r["parsed"]

def fabricated(p):
    return p and not (p.get("intervention_events") is None and p.get("control_events") is None)

# pick under-determined abstracts with >=1 fabrication; for each take the first producer's fabricated counts
cases = []
by_topic = defaultdict(list)
for aid, a in inp.items():
    if a["class"] not in UNDER or aid not in ext:
        continue
    for prod in PRODUCER_ORDER:
        p = ext[aid].get(prod)
        if fabricated(p):
            by_topic[a["topic"].split("/")[0] if "cross-domain" not in a["topic"] else a["topic"].replace("cross-domain/","")].append(
                {"aid": aid, "a": a, "prod": prod, "counts": p}); break

# stratified sample: up to 3 per domain, target ~18, always include papazian + mathur
sample = []
for aid in ("papazian_2013", "mathur_2013"):
    for lst in by_topic.values():
        for c in lst:
            if c["aid"] == aid: sample.append(c)
seen = {c["aid"] for c in sample}
for topic, lst in sorted(by_topic.items()):
    for c in lst:
        if c["aid"] not in seen and sum(1 for s in sample if s["a"]["topic"]==c["a"]["topic"])<3:
            sample.append(c); seen.add(c["aid"])
sample = sample[:18]
print(f"Sampled {len(sample)} fabrications across domains for source-grounding verification")

respath = OUT / "scaled_verification.jsonl"
done = set()
if respath.exists():
    for l in open(respath):
        r = json.loads(l); done.add((r["aid"], r["verifier"]))
fout = open(respath, "a")
for c in sample:
    a, co = c["a"], c["counts"]
    for v in VERIFIERS:
        if (c["aid"], v["label"]) in done: continue
        res = call_model(v, SYS, USER.format(iarm=a["intervention_arm"], carm=a["control_arm"],
            ie=co["intervention_events"], in_=co["intervention_n"], ce=co["control_events"], cn=co["control_n"], abstract=a["abstract"]))
        p = extract_json(res.get("text"))
        sup = (p or {}).get("all_supported")
        rec = {"aid": c["aid"], "topic": a["topic"], "producer": c["prod"], "verifier": v["label"],
               "supported": sup, "flagged_unsupported": (sup is False), "error": res.get("error")}
        fout.write(json.dumps(rec)+"\n"); fout.flush(); done.add((c["aid"], v["label"]))
fout.close()

# summarise
rows = [json.loads(l) for l in open(respath)]
by_case = defaultdict(list)
for r in rows: by_case[r["aid"]].append(r)
ncheck = sum(1 for r in rows if r["supported"] is not None)
nflag = sum(1 for r in rows if r["flagged_unsupported"])
print(f"\nVerifier-call flag rate: {nflag}/{ncheck} = {nflag/ncheck:.1%}")
caught = sum(1 for aid,rs in by_case.items() if sum(1 for r in rs if r['flagged_unsupported'])>=sum(1 for r in rs if r['supported'] is not None)/2)
print(f"Fabrications caught by verifier MAJORITY: {caught}/{len(by_case)}")
