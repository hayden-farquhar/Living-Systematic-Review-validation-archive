"""Run the released two-pass PICO extractor (initial + self-verification + RoB)
on the meningitis out-of-sample topic's ground-truth included studies, to test
whether Failure Mode 1 (internally-consistent extraction errors surviving
self-verification) RECURS on a new topic.

Methodology is identical to the development-topic extraction: Claude Sonnet,
temperature 0, abstract-only text (the same condition under which the Papazian
denominator error occurred), two-pass with the released self-verification
prompt. Only the initial PICO prompt is topic-neutralised
(prompts/pico_extraction_prompt_meningitis.md) — the self-verification contract
(hardcoded VERIFICATION_PROMPT in src/extract/pico_extractor.py) is UNCHANGED,
which is exactly what the recurrence test probes.

Output: data/oos_corticosteroids_meningitis/extracted/extraction_log.jsonl
(initial + verified + RoB per study) plus a compact summary JSON of the
mortality counts the model produced. True-count comparison is done separately
against an independently sourced mortality ground truth.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from dotenv import load_dotenv

from src.config import load_config
from src.extract.pico_extractor import PICOExtractor, _load_prompt
from src.search.pubmed_client import PubMedClient
from src.search.query_builder import build_query_from_config


async def main():
    load_dotenv(PROJECT_ROOT / ".env")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    log = logging.getLogger("extract-meningitis")

    out_dir = PROJECT_ROOT / "data" / "oos_corticosteroids_meningitis"
    cfg = load_config(str(PROJECT_ROOT / "configs" / "examples" / "corticosteroids_meningitis.yaml"))
    gt = json.loads((out_dir / "ground_truth.json").read_text())
    gt_pmids = {s["pmid"] for s in gt["included_studies"] if s.get("pmid")}

    # Re-run the (cached) search and keep only retrieved ground-truth studies.
    pubmed = PubMedClient(api_key=os.environ.get("NCBI_API_KEY", ""),
                          data_dir=out_dir / "search_results")
    articles = await pubmed.search_and_fetch(build_query_from_config(cfg))
    targets = [a for a in articles if a.pmid in gt_pmids]
    log.info("Extracting %d retrieved ground-truth meningitis studies (abstract-only).", len(targets))

    # NB: the pipeline's pinned extraction model (claude-sonnet-4-20250514) has been
    # RETIRED from the API (404) — itself a maintenance failure mode for a "living"
    # pipeline. We substitute the current Sonnet tier (claude-sonnet-4-6) and record it.
    extractor = PICOExtractor(
        model="claude-sonnet-4-6",
        log_dir=out_dir / "extracted",
        pico_prompt_template=_load_prompt("pico_extraction_prompt_meningitis.md"),
    )
    # wipe prior extraction log for a clean run
    (out_dir / "extracted").mkdir(parents=True, exist_ok=True)
    (out_dir / "extracted" / "extraction_log.jsonl").unlink(missing_ok=True)

    # abstract-only (full_text=None), matching the development-topic condition
    extractions = extractor.extract_batch([(a, None) for a in targets])

    summary = []
    for e in extractions:
        summary.append({
            "pmid": e.pmid, "first_author": e.first_author, "year": e.year,
            "corticosteroid": e.statin_type,
            "mortality_timepoint": e.mortality_timepoint,
            "mortality_intervention": e.mortality_intervention,
            "mortality_intervention_n": e.mortality_intervention_n,
            "mortality_control": e.mortality_control,
            "mortality_control_n": e.mortality_control_n,
            "extraction_confidence": e.extraction_confidence,
            "extraction_notes": e.extraction_notes,
        })
    cost = extractor.get_cost_summary()
    out = {"topic": "corticosteroids_meningitis", "n_studies_extracted": len(summary),
           "cost": cost, "extractions": summary}
    (out_dir / "extraction_summary.json").write_text(json.dumps(out, indent=2, default=str))

    print("\n" + "=" * 60)
    print(f"MENINGITIS EXTRACTION — {len(summary)} studies, ${cost['total_cost_usd']} / {cost['total_api_calls']} calls")
    print("=" * 60)
    for s in summary:
        mi, min_, mc, mcn = (s["mortality_intervention"], s["mortality_intervention_n"],
                             s["mortality_control"], s["mortality_control_n"])
        print(f"  {s['first_author']} {s['year']} (PMID {s['pmid']}): "
              f"mortality {mi}/{min_} vs {mc}/{mcn} @ {s['mortality_timepoint']}")
    print(f"\nSaved: {out_dir / 'extraction_summary.json'} and extracted/extraction_log.jsonl")


if __name__ == "__main__":
    asyncio.run(main())
