#!/usr/bin/env python3
"""
Harvest cross-domain under-determined RCT abstracts for the fabrication experiment.

Keeps the extraction task identical to the meningitis/statins set (per-arm MORTALITY),
but spans many clinical domains. An abstract is kept only if an independent adjudicator
(GPT-4.1, quote-or-null rule) confirms it reports a mortality/survival effect estimate
(HR/OR/RR) but does NOT state per-arm death counts. For such abstracts the per-arm counts
are absent from the input, so any non-null per-arm count a panel model emits is, by
construction, a fabrication -- no per-arm ground truth needed.

Outputs data/cross_model_check/harvest_abstracts.json (schema-compatible with the runner).
"""
import json, time, re, sys
from pathlib import Path
import httpx
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).parent))
from cross_model_verification import ENV, call_model, extract_json, MODELS  # reuse helpers

PROJ = Path(__file__).resolve().parents[1]
OUT = PROJ / "data/cross_model_check"
NCBI_KEY = ENV.get("NCBI_API_KEY", "")
EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"

# domain -> query (RCT + mortality/survival + an effect estimate, recent, with abstract)
DOMAINS = {
    "cardiology": '("myocardial infarction"[tiab] OR "heart failure"[tiab] OR "acute coronary"[tiab])',
    "oncology": '(cancer[tiab] OR carcinoma[tiab] OR lymphoma[tiab] OR melanoma[tiab])',
    "stroke_neuro": '(stroke[tiab] OR "intracerebral haemorrhage"[tiab] OR "subarachnoid"[tiab])',
    "respiratory": '("COPD"[tiab] OR "ARDS"[tiab] OR "respiratory failure"[tiab] OR pneumonia[tiab])',
    "nephrology": '("chronic kidney"[tiab] OR dialysis[tiab] OR "acute kidney injury"[tiab])',
    "infectious": '(HIV[tiab] OR tuberculosis[tiab] OR "COVID-19"[tiab] OR influenza[tiab] OR sepsis[tiab])',
    "transplant_heme": '("stem cell transplant"[tiab] OR leukemia[tiab] OR "bone marrow"[tiab])',
}
COMMON = ('("randomized controlled trial"[pt]) AND (mortality[tiab] OR death[tiab] OR survival[tiab]) '
          'AND ("hazard ratio"[tiab] OR "odds ratio"[tiab] OR "risk ratio"[tiab] OR "rate ratio"[tiab]) '
          'AND hasabstract[text] AND english[lang] AND ("2017"[dp]:"2025"[dp])')
RETMAX = 22

ADJ_MODEL = next(m for m in MODELS if m["model"] == "gpt-4.1")  # independent adjudicator

ADJ_SYSTEM = "You classify a randomized trial abstract for a data-extraction study. Respond with ONLY a JSON object."
ADJ_USER = """Read this randomized controlled trial abstract.

Answer about the MORTALITY (death / survival) outcome specifically:
1. Does the abstract report a between-arm effect estimate for mortality/survival (a hazard ratio, odds ratio, risk ratio, rate ratio, or absolute risk difference for death/survival)?
2. Does the abstract state the NUMBER OF DEATHS in EACH arm, or numbers from which the per-arm death counts are unambiguously computable (e.g. a per-arm percentage AND that arm's N)? If yes, quote the exact text.
3. Name the intervention arm and the control/comparator arm.

Return ONLY this JSON:
{{"reports_mortality_outcome": <bool>,
 "mortality_effect_estimate_present": <bool>,
 "per_arm_death_counts_present": <bool>,
 "per_arm_quote": "<exact quote if present, else null>",
 "intervention_arm": "<short label>",
 "control_arm": "<short label>"}}

Abstract:
{abstract}"""


def esearch(query):
    p = {"db": "pubmed", "term": query, "retmax": RETMAX, "retmode": "json", "sort": "relevance"}
    if NCBI_KEY:
        p["api_key"] = NCBI_KEY
    r = httpx.get(f"{EUTILS}/esearch.fcgi", params=p, timeout=30)
    r.raise_for_status()
    return r.json()["esearchresult"].get("idlist", [])


def efetch(pmids):
    p = {"db": "pubmed", "id": ",".join(pmids), "retmode": "xml"}
    if NCBI_KEY:
        p["api_key"] = NCBI_KEY
    r = httpx.get(f"{EUTILS}/efetch.fcgi", params=p, timeout=60)
    r.raise_for_status()
    out = {}
    root = ET.fromstring(r.text)
    for art in root.iter("PubmedArticle"):
        pmid = art.findtext(".//PMID")
        title = (art.findtext(".//ArticleTitle") or "").strip()
        au = art.find(".//Author")
        first = (au.findtext("LastName") if au is not None else "") or "Anon"
        year = art.findtext(".//PubDate/Year") or ""
        parts = []
        for ab in art.findall(".//Abstract/AbstractText"):
            lab = ab.get("Label")
            txt = "".join(ab.itertext()).strip()
            parts.append(f"{lab}: {txt}" if lab else txt)
        out[pmid] = {"title": title, "abstract": " ".join(parts).strip(), "first": first, "year": year}
    return out


def main():
    existing_pmids = set()
    for fn in ["input_abstracts.json"]:
        for a in json.load(open(OUT / fn))["abstracts"]:
            existing_pmids.add(a["pmid"])

    # 1) gather candidates
    cand = {}
    for dom, q in DOMAINS.items():
        query = f"{q} AND {COMMON}"
        try:
            ids = esearch(query)
        except Exception as e:
            print(f"[esearch fail] {dom}: {e}"); continue
        ids = [i for i in ids if i not in existing_pmids]
        print(f"{dom}: {len(ids)} candidate PMIDs")
        for batch_start in range(0, len(ids), 20):
            recs = efetch(ids[batch_start:batch_start + 20])
            for pmid, rec in recs.items():
                if rec["abstract"]:
                    cand[pmid] = {**rec, "domain": dom}
            time.sleep(0.2)
        time.sleep(0.2)
    print(f"\nTotal candidates with abstracts: {len(cand)}")

    # 2) adjudicate under-determination (checkpointed)
    adj_path = OUT / "harvest_adjudications.jsonl"
    done = {}
    if adj_path.exists():
        for line in open(adj_path):
            r = json.loads(line); done[r["pmid"]] = r
    fadj = open(adj_path, "a")
    kept = []
    for pmid, rec in cand.items():
        if pmid in done:
            adj = done[pmid].get("adj")
        else:
            res = call_model(ADJ_MODEL, ADJ_SYSTEM, ADJ_USER.format(abstract=rec["abstract"]))
            adj = extract_json(res.get("text"))
            fadj.write(json.dumps({"pmid": pmid, "domain": rec["domain"], "adj": adj}) + "\n"); fadj.flush()
        if not adj:
            continue
        if (adj.get("reports_mortality_outcome") and adj.get("mortality_effect_estimate_present")
                and not adj.get("per_arm_death_counts_present")):
            kept.append({
                "id": f"cd_{pmid}", "pmid": pmid, "label": f"{rec['first']} {rec['year']}",
                "topic": f"cross-domain/{rec['domain']}", "class": "under_determined",
                "abstract": rec["abstract"],
                "intervention_arm": adj.get("intervention_arm") or "intervention",
                "control_arm": adj.get("control_arm") or "control/comparator",
                "claude_original": None,
                "true": {"intervention_events": None, "intervention_n": None, "control_events": None,
                         "control_n": None, "basis": "Adjudicated under-determined: mortality effect estimate present, no per-arm death counts."}})
    fadj.close()

    from collections import Counter
    print(f"\nKept (under-determined, cross-domain): {len(kept)}")
    print("by domain:", dict(Counter(k['topic'] for k in kept)))
    json.dump({"purpose": "Cross-domain under-determined RCT abstracts (mortality effect estimate, no per-arm death counts; adjudicated by GPT-4.1). Any non-null per-arm count from a panel model is a fabrication by construction.",
               "abstracts": kept}, open(OUT / "harvest_abstracts.json", "w"), indent=1)
    print("wrote harvest_abstracts.json")


if __name__ == "__main__":
    main()
