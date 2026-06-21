"""M6 — test-retest reliability of the living-cycle included set (statins for sepsis).

Reviewer point M6: the Makris flip (3/3 EXCLUDE -> 2/3 INCLUDE on re-run) showed
that the "locked, reproducible" baseline is itself stochastic. This experiment
quantifies that: run the SAME search + the SAME full triple-vote screen N times
and measure how stable the consensus included set is across identical re-runs.

Design / integrity notes
-------------------------
* Search is run ONCE (PubMed retrieval is deterministic); the N cycles re-screen
  the identical article set, so all variation is screening stochasticity.
* Each cycle uses the RELEASED per-article triple-vote logic UNCHANGED
  (AbstractScreener.screen_article -> 3 runs at temperature 0.3 -> majority vote).
* The only harness additions are (a) exponential-backoff retry on transient API
  errors — so a rate-limit blip cannot masquerade as the UNCERTAIN/include
  sentinel and corrupt the included set — and (b) article-level concurrency for
  wall-clock (independent calls). Neither changes the screening decision
  distribution.
* Results are written incrementally (data/test_retest/cycles.jsonl) so a partial
  run is never lost; final metrics go to data/synthesis/test_retest.json.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import random
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from itertools import combinations
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

import anthropic
from dotenv import load_dotenv

from src.models import ScreeningDecision, ScreeningResult
from src.screen import abstract_screener as ascreen
from src.screen.abstract_screener import AbstractScreener
from src.search.pubmed_client import PubMedClient
from src.search.query_builder import build_statin_sepsis_query

INCLUDE_LIKE = (ScreeningDecision.INCLUDE, ScreeningDecision.UNCERTAIN)
TRANSIENT = (
    anthropic.RateLimitError,
    anthropic.APITimeoutError,
    anthropic.APIConnectionError,
    anthropic.InternalServerError,
)


class RetryScreener(AbstractScreener):
    """Released screener with retry-on-transient-error and no shared-file logging.

    Decision logic (prompt, 3 runs, temperature, majority vote, parsing) is
    inherited unchanged. Only the transport layer is hardened.
    """

    def _log_runs(self, article, run_results) -> None:  # noqa: D401 - disabled for thread-safety
        return

    def _single_screen(self, prompt: str, pmid: str, run_id: int) -> ScreeningResult:
        last_exc = None
        for attempt in range(6):
            try:
                response = self.client.messages.create(
                    model=self.model,
                    max_tokens=1024,
                    temperature=self.temperature,
                    messages=[{"role": "user", "content": prompt}],
                )
                break
            except TRANSIENT as e:  # transient -> back off and retry
                last_exc = e
                time.sleep(min(2 ** attempt + random.random(), 30))
            except anthropic.APIStatusError as e:
                if e.status_code in (429, 500, 502, 503, 529):
                    last_exc = e
                    time.sleep(min(2 ** attempt + random.random(), 30))
                else:
                    raise
        else:
            # exhausted retries -> fall back to the released UNCERTAIN sentinel
            logging.error("PMID %s run %d: retries exhausted (%s)", pmid, run_id, last_exc)
            return ScreeningResult(pmid=pmid, decision=ScreeningDecision.UNCERTAIN,
                                   confidence=0.0, reasoning=f"API error after retries: {last_exc}",
                                   run_id=run_id, model=self.model)

        input_tokens = response.usage.input_tokens
        output_tokens = response.usage.output_tokens
        self.total_api_calls += 1
        self.total_input_tokens += input_tokens
        self.total_output_tokens += output_tokens
        cost = (input_tokens * self.input_cost_per_m + output_tokens * self.output_cost_per_m) / 1_000_000
        self.total_cost_usd += cost
        raw_text = response.content[0].text
        try:
            parsed = ascreen._parse_llm_response(raw_text, pmid)
            return ascreen._to_screening_result(parsed, pmid, run_id, self.model, input_tokens, output_tokens)
        except Exception as e:  # parse error is a real (non-transient) outcome of the released logic
            return ScreeningResult(pmid=pmid, decision=ScreeningDecision.UNCERTAIN, confidence=0.0,
                                   reasoning=f"Parse error: {e}. Raw: {raw_text[:200]}",
                                   run_id=run_id, model=self.model,
                                   prompt_tokens=input_tokens, completion_tokens=output_tokens, cost_usd=cost)


def ground_truth_pmids() -> set[str]:
    gt = json.loads((PROJECT_ROOT / "data/cochrane_reference/ground_truth.json").read_text())
    pmids = set()
    for s in gt.get("included_studies", gt.get("studies", [])):
        p = s.get("pmid")
        if p:
            pmids.add(str(p))
    return pmids


def cohens_kappa_binary(a: dict[str, int], b: dict[str, int], keys: list[str]) -> float:
    n = len(keys)
    po = sum(1 for k in keys if a[k] == b[k]) / n
    pa1 = sum(a[k] for k in keys) / n
    pb1 = sum(b[k] for k in keys) / n
    pe = pa1 * pb1 + (1 - pa1) * (1 - pb1)
    return 1.0 if pe == 1.0 else (po - pe) / (1 - pe)


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cycles", type=int, default=10)
    ap.add_argument("--workers", type=int, default=6)
    args = ap.parse_args()

    load_dotenv(PROJECT_ROOT / ".env")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    log = logging.getLogger("test_retest")

    out_dir = PROJECT_ROOT / "data" / "test_retest"
    out_dir.mkdir(parents=True, exist_ok=True)
    cycles_log = out_dir / "cycles.jsonl"
    cycles_log.unlink(missing_ok=True)

    client = PubMedClient(api_key=os.environ.get("NCBI_API_KEY", ""), data_dir=out_dir / "search_results")
    articles = await client.search_and_fetch(build_statin_sepsis_query())
    pmids_all = [a.pmid for a in articles]
    log.info("Search retrieved %d articles", len(articles))

    gt = ground_truth_pmids()
    screener = RetryScreener(log_dir=out_dir / "_unused")
    shared = anthropic.Anthropic()
    screener.client = shared

    cycle_records = []
    for cyc in range(args.cycles):
        t0 = time.monotonic()
        with ThreadPoolExecutor(max_workers=args.workers) as ex:
            results = list(ex.map(screener.screen_article, articles))
        by_pmid = {r.pmid: r for r in results}
        included = sorted(p for p, r in by_pmid.items() if r.decision in INCLUDE_LIKE)
        cost = sum(r.cost_usd for r in results)
        rec = {
            "cycle": cyc,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "n_searched": len(articles),
            "n_included": len(included),
            "included_pmids": included,
            "cost_usd": round(cost, 4),
            "secs": round(time.monotonic() - t0, 1),
        }
        cycle_records.append(rec)
        with open(cycles_log, "a") as f:
            f.write(json.dumps(rec) + "\n")
        log.info("Cycle %d/%d: included=%d cost=$%.3f %.0fs",
                 cyc + 1, args.cycles, len(included), cost, rec["secs"])

    # ---- test-retest metrics ----
    incl_count = Counter()
    for rec in cycle_records:
        for p in rec["included_pmids"]:
            incl_count[p] += 1
    N = len(cycle_records)
    ever = sorted(incl_count)
    core = sorted(p for p in ever if incl_count[p] == N)        # included in EVERY cycle
    volatile = sorted(p for p in ever if 0 < incl_count[p] < N)  # flips across cycles

    # binary include vectors per cycle over all retrieved articles
    vectors = [{p: (1 if p in set(rec["included_pmids"]) else 0) for p in pmids_all} for rec in cycle_records]
    pairwise_kappa, pairwise_jaccard = [], []
    for i, j in combinations(range(N), 2):
        pairwise_kappa.append(cohens_kappa_binary(vectors[i], vectors[j], pmids_all))
        si, sj = set(cycle_records[i]["included_pmids"]), set(cycle_records[j]["included_pmids"])
        pairwise_jaccard.append(len(si & sj) / len(si | sj) if (si | sj) else 1.0)

    sizes = [rec["n_included"] for rec in cycle_records]
    gt_retention = {p: incl_count.get(p, 0) for p in sorted(gt)}
    gt_ever_dropped = sorted(p for p in gt if incl_count.get(p, 0) < N)

    summary = {
        "experiment": "M6 test-retest of living-cycle included set (statins for sepsis)",
        "n_cycles": N,
        "n_searched": len(articles),
        "harness_note": ("Released per-article triple-vote screening logic unchanged; harness added "
                         "exponential-backoff retry on transient API errors and article-level concurrency "
                         "(workers=%d). Decision distribution unchanged." % args.workers),
        "included_set_size": {"min": min(sizes), "max": max(sizes), "mean": round(sum(sizes) / N, 2)},
        "n_core_every_cycle": len(core),
        "n_volatile": len(volatile),
        "core_pmids": core,
        "volatile_pmids": {p: incl_count[p] for p in volatile},
        "mean_pairwise_cohens_kappa": round(sum(pairwise_kappa) / len(pairwise_kappa), 4) if pairwise_kappa else None,
        "min_pairwise_cohens_kappa": round(min(pairwise_kappa), 4) if pairwise_kappa else None,
        "mean_pairwise_jaccard": round(sum(pairwise_jaccard) / len(pairwise_jaccard), 4) if pairwise_jaccard else None,
        "ground_truth_retention_per_cycle": gt_retention,
        "ground_truth_ever_dropped": gt_ever_dropped,
        "total_cost_usd": round(sum(r["cost_usd"] for r in cycle_records), 4),
        "cycles": cycle_records,
    }
    (PROJECT_ROOT / "data/synthesis/test_retest.json").write_text(json.dumps(summary, indent=2))
    print("\n" + "=" * 64)
    print(json.dumps({k: v for k, v in summary.items() if k not in ("cycles", "core_pmids")}, indent=2))
    print("=" * 64)


if __name__ == "__main__":
    asyncio.run(main())
