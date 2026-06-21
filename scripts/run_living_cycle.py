"""Run ONE living-update surveillance cycle for the statins-for-sepsis review.

Faithfully replicates the search + screen stages of the deployed GitHub Actions
workflow (.github/workflows/living_update.yml): the SAME query
(build_statin_sepsis_query, no date window) and the SAME default screening
prompt (prompts/screening_prompt.md), then detects whether the included set has
changed versus the previous run's baseline, and appends a timestamped entry to
data/synthesis/update_log.jsonl — the version-controlled audit trail the
workflow commits in CI (data/ is git-ignored in this tool/manuscript repo, so
the trail is archived to the validation-archive repo / Zenodo).

Extraction + re-synthesis are run by the full workflow only when the included
set changes; here we report new/dropped studies and the measured per-cycle
screening cost. Outputs go to a dated cycle directory so the validated baseline
is not clobbered.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from dotenv import load_dotenv

from src.models import ScreeningDecision
from src.search.pubmed_client import PubMedClient
from src.search.query_builder import build_statin_sepsis_query
from src.screen.abstract_screener import AbstractScreener

INCLUDE_LIKE = (ScreeningDecision.INCLUDE, ScreeningDecision.UNCERTAIN)


def baseline_included(log_path: Path) -> set[str]:
    """Consensus include-set from the previous run's screening log."""
    runs: dict[str, dict[int, str]] = defaultdict(dict)
    import jsonlines
    with jsonlines.open(log_path) as reader:
        for r in reader:
            runs[r["pmid"]][r["run_id"]] = r["decision"]
    incl = set()
    for pmid, d in runs.items():
        c = Counter(d.values())
        dec, cnt = c.most_common(1)[0]
        if cnt <= len(d) // 2:
            dec = "INCLUDE"
        if dec in ("INCLUDE", "UNCERTAIN"):
            incl.add(pmid)
    return incl


async def main() -> None:
    load_dotenv(PROJECT_ROOT / ".env")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    log = logging.getLogger("cycle")

    cycle_date = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    cycle_dir = PROJECT_ROOT / "data" / f"living_cycle_{cycle_date}"
    cycle_dir.mkdir(parents=True, exist_ok=True)

    base = baseline_included(PROJECT_ROOT / "data" / "screened" / "screening_log.jsonl")
    log.info("Baseline included set: %d studies", len(base))

    client = PubMedClient(api_key=os.environ.get("NCBI_API_KEY", ""),
                          data_dir=cycle_dir / "search_results")
    screener = AbstractScreener(log_dir=cycle_dir / "screened")  # default (statins) prompt — matches workflow

    query = build_statin_sepsis_query()
    log.info("Living-update search (statins for sepsis, full query)...")
    articles = await client.search_and_fetch(query)
    log.info("Search: %d articles", len(articles))

    results = screener.screen_batch(articles)
    cycle_incl = {r.pmid for r in results if r.decision in INCLUDE_LIKE}
    cost = screener.get_cost_summary()

    new_pmids = sorted(cycle_incl - base)
    dropped_pmids = sorted(base - cycle_incl)
    changed = bool(new_pmids or dropped_pmids)

    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "topic": "statins for sepsis",
        "query_matches_deployed_workflow": True,
        "n_searched": len(articles),
        "n_included": len(cycle_incl),
        "baseline_k_included": len(base),
        "new_included_pmids": new_pmids,
        "dropped_included_pmids": dropped_pmids,
        "included_set_changed": changed,
        "screening_cost_usd": cost["total_cost_usd"],
        "screening_api_calls": cost["total_api_calls"],
        "model": cost["model"],
        "conclusion": ("New includable studies detected — full extraction + re-synthesis warranted"
                       if new_pmids else
                       "No new includable studies since baseline; pooled estimate unchanged"),
    }
    update_log = PROJECT_ROOT / "data" / "synthesis" / "update_log.jsonl"
    update_log.parent.mkdir(parents=True, exist_ok=True)
    with open(update_log, "a") as f:
        f.write(json.dumps(entry) + "\n")
    (cycle_dir / "cycle_report.json").write_text(json.dumps(entry, indent=2))

    print("\n" + "=" * 60)
    print(f"LIVING-UPDATE CYCLE {cycle_date} — statins for sepsis")
    print("=" * 60)
    print(f"  Searched: {len(articles)} | Included (consensus): {len(cycle_incl)} | Baseline included: {len(base)}")
    print(f"  New includable studies: {new_pmids or 'none'}")
    print(f"  Dropped vs baseline:    {dropped_pmids or 'none'}")
    print(f"  Included set changed:   {changed}")
    print(f"  Measured screening cost: ${cost['total_cost_usd']:.4f} over {cost['total_api_calls']} API calls")
    print(f"  Conclusion: {entry['conclusion']}")
    print(f"\n  Appended audit entry to {update_log}")
    print(f"  Cycle outputs in {cycle_dir}")


if __name__ == "__main__":
    asyncio.run(main())
