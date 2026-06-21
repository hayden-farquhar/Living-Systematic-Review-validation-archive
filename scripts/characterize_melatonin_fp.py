"""Characterise the 479 melatonin-OOS false positives.

Goal: understand WHY screening specificity collapsed to 0.41 on the melatonin
topic. Splits the false positives by (a) screener decision (INCLUDE vs the
"when in doubt" UNCERTAIN default), (b) publication year relative to the
reference review's 2012 search (post-2012 = at least temporally eligible to be
genuine new evidence; <=2012 = available to Ferracioli-Oda but not included, so
a genuine over-inclusion against the stricter reference eligibility), and
(c) keyword scan of the screener's own reasoning for the exclusion criteria it
most often failed to apply (secondary sleep disorder, jet lag / shift work,
melatonin-receptor agonist). NCBI esummary only; no LLM calls.
"""
from __future__ import annotations

import json
import os
import time
from collections import Counter
from pathlib import Path

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
API = os.environ.get("NCBI_API_KEY", "")
BASE = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"

report = json.loads((ROOT / "data/oos_melatonin_insomnia/oos_screening_report.json").read_text())
fps = report["errors"]["false_positives"]
pmids = [f["pmid"] for f in fps]


def esummary_years(ids: list[str]) -> dict[str, int]:
    years: dict[str, int] = {}
    for i in range(0, len(ids), 180):
        chunk = ids[i:i + 180]
        p = {"db": "pubmed", "id": ",".join(chunk), "retmode": "json"}
        if API:
            p["api_key"] = API
        r = httpx.get(f"{BASE}/esummary.fcgi", params=p, timeout=40)
        res = r.json().get("result", {})
        for pid in chunk:
            rec = res.get(pid, {})
            pubdate = rec.get("pubdate", "") or rec.get("epubdate", "")
            yr = None
            for tok in pubdate.split():
                if tok[:4].isdigit():
                    yr = int(tok[:4]); break
            if yr:
                years[pid] = yr
        time.sleep(0.25)
    return years


years = esummary_years(pmids)

decision_counts = Counter(f["decision"] for f in fps)
post_2012 = sum(1 for pid, y in years.items() if y > 2012)
le_2012 = sum(1 for pid, y in years.items() if y <= 2012)
unknown_year = len(pmids) - len(years)

# keyword scan of the screener's reasoning (which exclusion it discussed / missed)
kw = {
    "secondary/comorbid sleep disorder": ["secondary", "comorbid", "due to", "associated with", "patients with"],
    "jet lag / shift work / circadian-travel": ["jet lag", "jet-lag", "shift work", "shift-work", "travel"],
    "melatonin-receptor agonist (ramelteon/agomelatine/tasimelteon)": ["ramelteon", "agomelatine", "tasimelteon", "agonist"],
    "uncertain/no-abstract default": ["no abstract", "title alone", "cannot verify", "insufficient", "unable to"],
}
kw_hits = {k: 0 for k in kw}
for f in fps:
    rl = (f.get("reasoning", "") or "").lower()
    for k, terms in kw.items():
        if any(t in rl for t in terms):
            kw_hits[k] += 1

summary = {
    "n_false_positives": len(fps),
    "decision_breakdown": dict(decision_counts),
    "year_split": {"post_2012_newer_evidence_eligible_window": post_2012,
                   "le_2012_available_to_reference": le_2012,
                   "year_unknown": unknown_year},
    "reasoning_keyword_hits": kw_hits,
    "interpretation": (
        "Sensitivity was perfect (19/19) but the high-sensitivity 'when in doubt include' rule over-included "
        "on this broad, heterogeneous topic: specificity 0.41, PPV 0.038. Post-2012 false positives are within "
        "the window where genuinely-new eligible melatonin RCTs would appear (the 2012 reference is 14 years old); "
        "<=2012 false positives were available to the reference and not included, i.e. over-inclusions against its "
        "stricter primary-sleep-disorder / size eligibility. Either way the operational lesson is the same: on this "
        "topic the surveillance front-end's PRECISION collapses and the human-gate workload balloons (498 to review "
        "for 19 targets) - generalisation of screening precision is strongly topic-dependent."
    ),
}
(ROOT / "data/oos_melatonin_insomnia/false_positive_characterization.json").write_text(json.dumps(summary, indent=2))
print(json.dumps(summary, indent=2))
