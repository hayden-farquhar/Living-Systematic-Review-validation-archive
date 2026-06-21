"""Locate + verify PubMed PMIDs for the 19 trials in Ferracioli-Oda 2013 Table 1.

Reference review: Ferracioli-Oda E, Qawasmi A, Bloch MH. Meta-analysis: melatonin
for the treatment of primary sleep disorders. PLoS One. 2013;8(5):e63773.
PMID 23691095; PMC3656905; doi:10.1371/journal.pone.0063773.

The 19 included trials are enumerated VERBATIM from that paper's Table 1
(Characteristics of Included Trials), retrieved from the PMC JATS full text.
This script queries NCBI E-utilities (esearch + esummary) for each trial by
first author + publication year + melatonin, and prints compact candidates so a
human can confirm the PMID match (author/year/journal/topic) before it is
written into ground_truth.json. No screening or LLM calls here.
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import httpx
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")
API_KEY = os.environ.get("NCBI_API_KEY", "")
BASE = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"

# (first_author_surname, year, sample_size, design) verbatim from Ferracioli-Oda Table 1
STUDIES = [
    ("Wade", 2011, 746, "Parallel"),
    ("Kunz", 2010, 8, "Cross-over"),
    ("van Geijlswijk", 2010, 70, "Parallel"),
    ("Luthringer", 2009, 40, "Parallel"),
    ("Garzon", 2009, 22, "Cross-over"),     # Garzón
    ("Lemoine", 2007, 170, "Parallel"),
    ("Wade", 2007, 354, "Parallel"),
    ("Mundey", 2005, 13, "Parallel"),
    ("Smits", 2003, 62, "Parallel"),
    ("Almeida Montes", 2002, 10, "Cross-over"),
    ("Kayumov", 2001, 22, "Cross-over"),
    ("Smits", 2001, 40, "Parallel"),
    ("Zhdanova", 2001, 30, "Cross-over"),
    ("Dawson", 1998, 12, "Cross-over"),
    ("Nagtegaal", 1998, 25, "Cross-over"),
    ("Ellis", 1996, 15, "Cross-over"),
    ("Haimov", 1995, 26, "Parallel"),
    ("Dahlitz", 1991, 8, "Cross-over"),
    ("James", 1989, 10, "Cross-over"),
]


def esearch(term: str) -> list[str]:
    p = {"db": "pubmed", "term": term, "retmax": 6, "retmode": "json"}
    if API_KEY:
        p["api_key"] = API_KEY
    r = httpx.get(f"{BASE}/esearch.fcgi", params=p, timeout=20)
    r.raise_for_status()
    return r.json().get("esearchresult", {}).get("idlist", [])


def esummary(pmids: list[str]) -> dict:
    if not pmids:
        return {}
    p = {"db": "pubmed", "id": ",".join(pmids), "retmode": "json"}
    if API_KEY:
        p["api_key"] = API_KEY
    r = httpx.get(f"{BASE}/esummary.fcgi", params=p, timeout=20)
    r.raise_for_status()
    return r.json().get("result", {})


def main() -> None:
    for author, year, n, design in STUDIES:
        # try a focused query first, then a broader fallback
        terms = [
            f'{author}[Author] AND melatonin AND {year}[pdat]',
            f'{author}[Author] AND melatonin AND sleep AND {year-1}:{year+1}[pdat]',
        ]
        ids: list[str] = []
        for t in terms:
            ids = esearch(t)
            if ids:
                break
            time.sleep(0.2)
        summ = esummary(ids)
        print(f"\n### {author} {year} (n={n}, {design})  query_hits={len(ids)}")
        for pid in ids:
            rec = summ.get(pid, {})
            if not rec:
                continue
            authors = ", ".join(a.get("name", "") for a in rec.get("authors", [])[:2])
            ptypes = ",".join(rec.get("pubtype", []))
            print(f"   PMID {pid} | {rec.get('pubdate','?')} | {rec.get('source','?')} | {authors} | {ptypes}")
            print(f"        {rec.get('title','')[:120]}")
        time.sleep(0.25)


if __name__ == "__main__":
    main()
