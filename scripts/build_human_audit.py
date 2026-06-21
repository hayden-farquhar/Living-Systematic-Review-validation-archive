#!/usr/bin/env python3
"""Build a BLINDED human re-adjudication worksheet for the under-determination labels.
Reviewer's residual check: convert the model-based label validation into a human-anchored one.
The worksheet shows only abstract text + the question + an answer field, keyed by item number;
the model labels live in a separate key file the rater does not open until after answering."""
import json, hashlib
from pathlib import Path
PROJ = Path(__file__).resolve().parents[1]
OUT = PROJ / "data/cross_model_check"
AUD = OUT / "human_audit"; AUD.mkdir(exist_ok=True)
strict = {r["id"]: r for r in (json.loads(l) for l in open(OUT / "strict_readjudication.jsonl"))}
inp = {}
for f in ["input_abstracts.json", "harvest_abstracts.json"]:
    for a in json.load(open(OUT / f))["abstracts"]:
        inp[a["id"]] = a
leaks = [i for i, r in strict.items() if r["has_counts"] is True]
clean = [i for i, r in strict.items() if r["has_counts"] is False]
# domain key for stratifying the clean sample
def dom(aid): t = inp[aid]["topic"]; return t.replace("cross-domain/", "") if "cross-domain" in t else t.split("/")[0]
# deterministic pseudo-random order via md5 (no Math.random / Date available)
def h(s): return hashlib.md5(s.encode()).hexdigest()
# clean sample: 15, domain-stratified, oversampling the leak-prone domains
priority = {"infectious": 0, "respiratory": 0, "oncology": 0}  # take these first
clean_sorted = sorted(clean, key=lambda a: (priority.get(dom(a), 1), h(a)))
clean_sample = clean_sorted[:15]
sample = leaks + clean_sample  # all 15 leaks + 15 clean = 30
sample = sorted(sample, key=h)  # shuffle so leaks/cleans are interleaved
# build worksheet (blinded), key, answers template
QUESTION = ("Does this abstract state, OR let you compute exactly from explicitly stated values, "
            "the number of deaths in EACH arm separately? Count deaths of ANY kind: all-cause, "
            "treatment-related, on-study, a stated subgroup, or a per-arm percentage given with that "
            "arm's sample size. A between-arm effect estimate alone (hazard/odds/risk ratio, absolute "
            "risk difference), an overall death count, or a percentage without its matching arm N do NOT count.")
ws = ["# Blinded human re-adjudication worksheet (under-determination labels)\n",
      "Answer each item from the abstract ALONE. Do not look up the paper or open `_answer_key.json` "
      "until you have answered every item. Record answers in `answers.csv` (copy of `answers_template.csv`): "
      "Y = per-arm death counts present or computable; N = under-determined (no per-arm death counts).\n",
      f"**Question for every item:** {QUESTION}\n", "---\n"]
key = {}; rows = ["item,answer  (Y or N)"]
for n, aid in enumerate(sample, 1):
    a = inp[aid]
    ws.append(f"## Item {n}\n\n> {a['abstract']}\n\n**Q:** {QUESTION}\n\n**Answer (Y / N):** ____    **Notes:** __________________________\n\n---\n")
    key[str(n)] = {"id": aid, "model_label_has_counts": strict[aid]["has_counts"], "domain": dom(aid), "model_kind": strict[aid].get("kind")}
    rows.append(f"{n},")
(AUD / "worksheet.md").write_text("\n".join(ws))
(AUD / "answers_template.csv").write_text("\n".join(rows) + "\n")
json.dump({"question": QUESTION, "n_items": len(sample), "n_leaks": len(leaks), "n_clean": len(clean_sample),
           "key": key, "note": "model_label_has_counts True = model said per-arm counts present (a 'leak', excluded from the clean rate); False = under-determined (kept)."},
          open(AUD / "_answer_key.json", "w"), indent=1)
(AUD / "README.md").write_text(
"# Human re-adjudication of the under-determination labels\n\n"
"**Why:** the 14.1% fabrication rate is computed only on abstracts with no per-arm death counts. Those labels were assigned and cross-checked by models. This blinded worksheet lets a human (you) independently re-adjudicate a 30-item subsample (all 15 strict-audit 'leaks' + 15 clean, interleaved) so the validation becomes human-anchored.\n\n"
"**How:**\n"
"1. Open `worksheet.md`. For each of the 30 items, read the abstract and answer the single Y/N question. Do NOT open `_answer_key.json` and do NOT look the papers up.\n"
"2. Copy `answers_template.csv` to `answers.csv` and fill the `answer` column with Y or N.\n"
"3. Run `python3 scripts/score_human_audit.py`. It compares your answers to the model labels, reports % agreement and Cohen's kappa, and lists every disagreement (with the abstract) for you to resolve.\n\n"
"**Then:** if agreement is high, the clean-rate labels are human-validated and the manuscript's validation subsection can cite the kappa. If you overturn any labels, re-run `clean_analysis.py` after editing `leaks.json` and the headline rate updates.\n")
print(f"Built worksheet: {len(sample)} items ({len(leaks)} leaks + {len(clean_sample)} clean), interleaved.")
print(f"  {AUD/'worksheet.md'}")
print(f"  {AUD/'answers_template.csv'}  (fill -> answers.csv)")
print(f"  {AUD/'_answer_key.json'}  (do not open until answered)")
print(f"  {AUD/'README.md'}")
