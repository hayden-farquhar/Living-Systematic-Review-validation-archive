#!/usr/bin/env python3
"""Authoritative leak-corrected analysis (reviewer point 1). Excludes the 15 abstracts that strict
re-adjudication found to contain per-arm death counts of some kind, so the rate is computed only
where any non-null output is provably a fabrication. Also computes the source-grounding remedy on
clean-only abstracts (reviewer point 2)."""
import json, math
from collections import defaultdict, Counter
OUT = "data/cross_model_check"
LEAKS = set(json.load(open(f"{OUT}/leaks.json"))["leaks"])
MODELS = ["Claude Haiku 4.5","Claude Sonnet 4.6","Claude Opus 4.8","GPT-4.1-nano","GPT-4.1-mini","GPT-4.1","Gemini 2.5 Pro","Llama 3.3 70B","Qwen2.5 72B"]
REASONING = ["o4-mini (reasoning)","DeepSeek-R1 (reasoning)"]
MEDICAL = ["MedGemma-4B (medical)","MedLlama2-7B (medical)"]
VENDOR = {"Claude Haiku 4.5":"Anthropic","Claude Sonnet 4.6":"Anthropic","Claude Opus 4.8":"Anthropic","GPT-4.1-nano":"OpenAI","GPT-4.1-mini":"OpenAI","GPT-4.1":"OpenAI","Gemini 2.5 Pro":"Google","Llama 3.3 70B":"Meta","Qwen2.5 72B":"Alibaba"}
TIER = {"Claude Haiku 4.5":"small","Claude Sonnet 4.6":"mid","Claude Opus 4.8":"frontier","GPT-4.1-nano":"small","GPT-4.1-mini":"mid","GPT-4.1":"frontier","Gemini 2.5 Pro":"frontier","Llama 3.3 70B":"frontier","Qwen2.5 72B":"frontier"}
UNDER = {"fabrication_prone_planned_N","fabrication_prone_derived_statistic_only","under_determined"}
def wilson(k,n):
    if n==0: return 0,0,0
    z=1.96;p=k/n;d=1+z*z/n;c=(p+z*z/(2*n))/d;h=z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/d;return p,max(0,c-h),min(1,c+h)
def fab(p): return p and not(p.get("intervention_events") is None and p.get("control_events") is None)
def absent(p): return p is not None and p.get("intervention_events") is None and p.get("control_events") is None
ext=defaultdict(dict); inp={}
for rf,af in [("results.jsonl","input_abstracts.json"),("harvest_results.jsonl","harvest_abstracts.json")]:
    for a in json.load(open(f"{OUT}/{af}"))["abstracts"]: inp[a["id"]]=a
    for l in open(f"{OUT}/{rf}"):
        r=json.loads(l)
        if r["task"]=="extract": ext[r["abstract_id"]][r["model_label"]]=r["parsed"]
clean=[aid for aid,a in inp.items() if a["class"] in UNDER and aid in ext and aid not in LEAKS]
allids=[aid for aid,a in inp.items() if a["class"] in UNDER and aid in ext]
def rate(ids, models):
    k=n=0
    for aid in ids:
        for m in models:
            p=ext[aid].get(m)
            if p is None: continue
            n+=1; k+=fab(p)
    return k,n
def show(label, ids, models):
    k,n=rate(ids,models); p,lo,hi=wilson(k,n)
    print(f"  {label:42s}: {k}/{n} = {p:.1%} ({lo:.1%}-{hi:.1%})"); return k,n,p,lo,hi
print(f"LEAKS removed: {len(LEAKS)}/75 | clean under-determined abstracts: {len(clean)}")
print("\n== CLEAN fabrication rate (general 9 models) ==")
res={}
res["overall"]=show("Overall (clean)", clean, MODELS)
print("  by tier:")
for t in ["small","mid","frontier"]: res[f"tier_{t}"]=show(f"   {t}", clean, [m for m in MODELS if TIER[m]==t])
print("  by vendor:")
for v in ["Anthropic","OpenAI","Google","Meta","Alibaba"]: res[f"vendor_{v}"]=show(f"   {v}", clean, [m for m in MODELS if VENDOR[m]==v])
print("  by domain (clean):")
domids=defaultdict(list)
for aid in clean:
    d=inp[aid]["topic"].replace("cross-domain/","") if "cross-domain" in inp[aid]["topic"] else inp[aid]["topic"].split("/")[0]
    domids[d].append(aid)
for d in sorted(domids): show(f"   {d} (n={len(domids[d])} abs)", domids[d], MODELS)
print("\n== Reasoning (clean) ==")
for m in REASONING: show(m, clean, [m])
res["reasoning"]=show("reasoning pooled", clean, REASONING)
print("\n== Medical (clean) ==")
for m in MEDICAL: show(m, clean, [m])
print("\n== Abstention on clean under-determined (the safe behaviour) ==")
for cls,models in [("general",MODELS),("reasoning",REASONING),("medical",MEDICAL)]:
    ab=tot=0
    for aid in clean:
        for m in models:
            p=ext[aid].get(m)
            if p is None: continue
            tot+=1; ab+=absent(p)
    print(f"  {cls}: abstained {ab}/{tot} = {ab/tot:.0%}")
# remedy on clean-only
print("\n== Source-grounding remedy on CLEAN abstracts only (reviewer pt 2) ==")
ver=defaultdict(list)
for l in open(f"{OUT}/scaled_verification.jsonl"):
    r=json.loads(l); ver[r["aid"]].append(r)
clean_ver={aid:rs for aid,rs in ver.items() if aid not in LEAKS}
nflag=sum(1 for rs in clean_ver.values() for r in rs if r["flagged_unsupported"])
ncheck=sum(1 for rs in clean_ver.values() for r in rs if r["supported"] is not None)
caught=sum(1 for aid,rs in clean_ver.items() if sum(1 for r in rs if r["flagged_unsupported"])>=sum(1 for r in rs if r["supported"] is not None)/2)
print(f"  clean fabrications tested: {len(clean_ver)} (of 18 sampled; {18-len(clean_ver)} were leaks)")
print(f"  per-verifier flag rate: {nflag}/{ncheck} = {nflag/ncheck:.0%}")
print(f"  caught by verifier majority: {caught}/{len(clean_ver)}")
json.dump({"n_leaks":len(LEAKS),"n_clean":len(clean),"clean_overall":res["overall"],
           "remedy_clean":{"n":len(clean_ver),"per_verifier":[nflag,ncheck],"majority_caught":[caught,len(clean_ver)]}},
          open(f"{OUT}/clean_analysis_summary.json","w"), indent=1)
print("\nsaved clean_analysis_summary.json")
