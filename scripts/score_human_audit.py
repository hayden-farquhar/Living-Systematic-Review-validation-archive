#!/usr/bin/env python3
"""Score the human re-adjudication against the model labels. Run after filling answers.csv."""
import json, csv
from pathlib import Path
AUD = Path(__file__).resolve().parents[1] / "data/cross_model_check/human_audit"
key = json.load(open(AUD / "_answer_key.json"))["key"]
ans_path = AUD / "answers.csv"
if not ans_path.exists():
    print(f"Fill {AUD/'answers_template.csv'} and save it as answers.csv first."); raise SystemExit
human = {}
for row in csv.DictReader(open(ans_path)):
    ak=next((k for k in row if k and k.strip().lower().startswith("answer")), None); a=(row.get(ak) or "").strip().upper()[:1]
    if a in ("Y", "N"): human[row["item"].strip()] = (a == "Y")  # Y = counts present
n = a11 = a00 = a10 = a01 = 0  # human/model: 1=has_counts(leak), 0=clean
disagree = []
for item, h in human.items():
    if item not in key: continue
    m = key[item]["model_label_has_counts"]
    if m is None: continue
    n += 1
    if h and m: a11 += 1
    elif (not h) and (not m): a00 += 1
    elif h and (not m): a10 += 1
    else: a01 += 1
    if h != m: disagree.append((item, key[item], h, m))
if n == 0:
    print("No answers parsed (need Y/N in the answer column)."); raise SystemExit
agree = (a11 + a00) / n
po = agree
ph = ((a11 + a10) / n) * ((a11 + a01) / n) + ((a00 + a01) / n) * ((a00 + a10) / n)
kappa = (po - ph) / (1 - ph) if ph < 1 else 1.0
print(f"Scored {n} items.")
print(f"  Agreement: {a11+a00}/{n} = {agree:.1%}")
print(f"  Cohen's kappa (human vs model 'has per-arm counts'): {kappa:.3f}")
print(f"  Confusion (human,model): both-leak {a11}, both-clean {a00}, human-leak/model-clean {a10}, human-clean/model-leak {a01}")
print(f"\nDisagreements ({len(disagree)}):")
inp = {}
for f in ["input_abstracts.json", "harvest_abstracts.json"]:
    for x in json.load(open(AUD.parent / f))["abstracts"]: inp[x["id"]] = x
for item, k, h, m in disagree:
    print(f"  Item {item} ({k['id']}, {k['domain']}): you said {'counts present' if h else 'under-determined'}, model said {'counts present' if m else 'under-determined'} ({k.get('model_kind')})")
    print(f"     abstract: {inp[k['id']]['abstract'][:160]}...")
json.dump({"n": n, "agreement": agree, "cohens_kappa": kappa, "confusion": {"both_leak": a11, "both_clean": a00, "human_leak_model_clean": a10, "human_clean_model_leak": a01},
           "disagreements": [{"item": i, "id": k["id"]} for i, k, h, m in disagree]}, open(AUD / "human_audit_result.json", "w"), indent=1)
print(f"\nSaved {AUD/'human_audit_result.json'}. If you overturned any labels, edit data/cross_model_check/leaks.json and re-run clean_analysis.py.")
