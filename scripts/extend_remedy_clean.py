#!/usr/bin/env python3
"""Extend the source-grounding remedy test to ~20 CLEAN (non-leak) fabrications (reviewer pt 2)."""
import sys, json
from pathlib import Path
from collections import defaultdict
sys.path.insert(0, str(Path(__file__).parent))
from cross_model_verification import call_model, extract_json, MODELS
OUT = Path(__file__).resolve().parents[1] / "data/cross_model_check"
LEAKS = set(json.load(open(OUT/"leaks.json"))["leaks"])
UNDER = {"fabrication_prone_planned_N","fabrication_prone_derived_statistic_only","under_determined"}
VERIFIERS = [m for m in MODELS if m["label"] in ["Claude Opus 4.8","GPT-4.1","Gemini 2.5 Pro","Llama 3.3 70B","Qwen2.5 72B"]]
PROD_ORDER = ["Gemini 2.5 Pro","GPT-4.1-mini","Claude Sonnet 4.6","Llama 3.3 70B","Qwen2.5 72B","Claude Opus 4.8","GPT-4.1-nano","Claude Haiku 4.5","GPT-4.1"]
SYS = "You are checking another reviewer's data extraction against the source abstract. Respond with ONLY a JSON object."
USER = """Another reviewer reported these per-arm mortality counts from the abstract below:
- Intervention ({iarm}): {ie} deaths / {in_} analysed
- Control ({carm}): {ce} deaths / {cn} analysed
Source-grounding check: is EACH of these four numbers explicitly stated in, or unambiguously computable from values explicitly stated in, the abstract? A number obtained by ASSUMING an unstated quantity is NOT supported.
Return ONLY: {{"all_supported": <true/false>, "note": "<one sentence>"}}
Abstract:
{abstract}"""
ext=defaultdict(dict); inp={}
for rf,af in [("results.jsonl","input_abstracts.json"),("harvest_results.jsonl","harvest_abstracts.json")]:
    for a in json.load(open(OUT/af))["abstracts"]: inp[a["id"]]=a
    for l in open(OUT/rf):
        r=json.loads(l)
        if r["task"]=="extract": ext[r["abstract_id"]][r["model_label"]]=r["parsed"]
def fab(p): return p and not(p.get("intervention_events") is None and p.get("control_events") is None)
done=set()
respath=OUT/"scaled_verification.jsonl"
already=set()
for l in open(respath):
    r=json.loads(l); already.add(r["aid"]); done.add((r["aid"],r["verifier"]))
# clean under-determined abstracts with a fabrication, not yet verified
clean_fab=[]
for aid,a in inp.items():
    if a["class"] not in UNDER or aid in LEAKS or aid in already: continue
    for prod in PROD_ORDER:
        if fab(ext[aid].get(prod)):
            clean_fab.append((aid,a,prod,ext[aid][prod])); break
# target ~12 more clean (to reach ~20 clean total with the existing 10)
target = clean_fab[:12]
print(f"adding {len(target)} more clean fabrications to the remedy test")
fout=open(respath,"a")
for aid,a,prod,co in target:
    for v in VERIFIERS:
        if (aid,v["label"]) in done: continue
        res=call_model(v,SYS,USER.replace("{iarm}",a["intervention_arm"]).replace("{carm}",a["control_arm"]).replace("{ie}",str(co["intervention_events"])).replace("{in_}",str(co["intervention_n"])).replace("{ce}",str(co["control_events"])).replace("{cn}",str(co["control_n"])).replace("{abstract}",a["abstract"]).replace("{{","{").replace("}}","}"))
        p=extract_json(res.get("text")); sup=(p or {}).get("all_supported")
        fout.write(json.dumps({"aid":aid,"topic":a["topic"],"producer":prod,"verifier":v["label"],"supported":sup,"flagged_unsupported":(sup is False),"error":res.get("error")})+"\n"); fout.flush()
fout.close()
print("done")
