"""Resumable OOS-screening driver. Extends the hardened driver
(`run_oos_screening_safe.py`) with CHECKPOINT + RESUME so that a mid-run
credit/quota exhaustion (or any clean abort) does NOT invalidate the run.

Design (changes orchestration only — never a screening decision):
  - The released screener logs all N runs of an article ATOMICALLY, after the
    article's runs complete. A billing 400 raised mid-article therefore leaves
    that article UNLOGGED; every previously completed article is already durably
    in `screened/screening_log.jsonl`. The log thus only ever holds COMPLETE
    articles (no partial-article corruption).
  - On start we read the existing log, treat every PMID with a full set of
    N run-records as DONE, and screen only the remainder. Completed work is
    never re-screened (no wasted spend) and never re-decided (byte-identical
    decisions).
  - On BillingExhaustedError we PRESERVE the log, print how many are done vs
    remaining, and exit code 3 with a "re-run the same command to resume"
    message. Topping up credit and re-running continues from the checkpoint.
  - Consensus + metrics are ALWAYS reconstructed from the full log after
    screening, so a run assembled across several sessions yields exactly the
    same report as a single-session run.

Use --fresh to wipe the log and start over; default is resume.

This is the runner the paper recommends for any metered-API deployment: the
Failure-mode-3 lesson is "abort loudly", and this adds "abort resumably".
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
from datetime import datetime, timezone
from itertools import combinations
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

import jsonlines
from dotenv import load_dotenv

from src.config import load_config
from src.models import ScreeningDecision, ScreeningResult, CriterionAssessment
from src.search.pubmed_client import PubMedClient
from src.search.query_builder import build_query_from_config

# Reuse the hardened screener + metric helpers UNCHANGED (decision logic identical).
from run_oos_screening_safe import (
    HardenedScreener, BillingExhaustedError,
    screening_metrics, inter_rater,
)

LOG_NAME = "screening_log.jsonl"


def _read_log(log_path: Path) -> dict[str, dict[int, dict]]:
    """Return {pmid: {run_id: record}} from the screening log (empty if absent)."""
    by_pmid: dict[str, dict[int, dict]] = {}
    if not log_path.exists():
        return by_pmid
    with jsonlines.open(log_path) as reader:
        for rec in reader:
            by_pmid.setdefault(rec["pmid"], {})[rec["run_id"]] = rec
    return by_pmid


def _complete_pmids(by_pmid: dict[str, dict[int, dict]], n_runs: int) -> set[str]:
    """PMIDs with every run 0..n_runs-1 present (a fully screened article)."""
    return {p for p, runs in by_pmid.items() if all(r in runs for r in range(n_runs))}


def _rec_to_result(rec: dict) -> ScreeningResult:
    """Rebuild a ScreeningResult from a log record (for faithful consensus)."""
    def crit(d):
        out = {}
        for k, v in (d or {}).items():
            try:
                out[k] = CriterionAssessment(v)
            except ValueError:
                out[k] = CriterionAssessment.UNCLEAR
        return out
    return ScreeningResult(
        pmid=rec["pmid"],
        decision=ScreeningDecision(rec["decision"]),
        confidence=float(rec.get("confidence", 0.5)),
        reasoning=rec.get("reasoning", ""),
        inclusion_criteria=crit(rec.get("inclusion_criteria")),
        exclusion_criteria=crit(rec.get("exclusion_criteria")),
        run_id=rec["run_id"],
        model=rec.get("model", ""),
        prompt_tokens=rec.get("prompt_tokens", 0) or 0,
        completion_tokens=rec.get("completion_tokens", 0) or 0,
        cost_usd=rec.get("cost_usd", 0.0) or 0.0,
    )


async def main():
    p = argparse.ArgumentParser()
    p.add_argument("--config", required=True)
    p.add_argument("--ground-truth", required=True)
    p.add_argument("--out-dir", required=True)
    p.add_argument("--fresh", action="store_true",
                   help="Wipe any existing log and start over (default: resume).")
    args = p.parse_args()

    load_dotenv(PROJECT_ROOT / ".env")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    log = logging.getLogger("oos-resumable")

    out_dir = Path(args.out_dir)
    (out_dir / "screened").mkdir(parents=True, exist_ok=True)
    log_path = out_dir / "screened" / LOG_NAME
    if args.fresh:
        log_path.unlink(missing_ok=True)
        log.info("--fresh: wiped existing log.")

    cfg = load_config(args.config)
    ground_truth = json.loads(Path(args.ground_truth).read_text())
    gt_pmids = {s["pmid"] for s in ground_truth["included_studies"] if s.get("pmid")}
    log.info("Config '%s'; %d PubMed-indexed ground-truth PMIDs", cfg.title, len(gt_pmids))

    pubmed = PubMedClient(api_key=os.environ.get("NCBI_API_KEY", ""),
                          data_dir=out_dir / "search_results")
    screener = HardenedScreener(
        model=cfg.screening_model.model, n_runs=cfg.screening_model.n_runs,
        temperature=cfg.screening_model.temperature, log_dir=out_dir / "screened",
        prompt_template=cfg.build_screening_prompt())

    query = build_query_from_config(cfg)
    log.info("Searching PubMed...")
    articles = await pubmed.search_and_fetch(query)
    log.info("Retrieved %d articles", len(articles))

    # ── checkpoint: which articles are already fully screened? ──
    by_pmid = _read_log(log_path)
    done = _complete_pmids(by_pmid, screener.n_runs)
    todo = [a for a in articles if a.pmid not in done]
    log.info("RESUME STATE: %d/%d articles already complete; %d remaining to screen.",
             len(done), len(articles), len(todo))

    status = "complete"
    if todo:
        log.info("Screening %d remaining articles (%d runs, temp %.1f) "
                 "[RESUMABLE: aborts on billing 400 with work preserved; retries transients]...",
                 len(todo), screener.n_runs, screener.temperature)
        try:
            screener.screen_batch(todo)
        except BillingExhaustedError as e:
            status = "aborted_billing"
            by_pmid = _read_log(log_path)
            done = _complete_pmids(by_pmid, screener.n_runs)
            remaining = len(articles) - len(done)
            log.error("ABORT (billing/credit): %s", e)
            log.error("PRESERVED: %d/%d articles complete in the log. This session spent "
                      "$%.4f over %d calls.", len(done), len(articles),
                      screener.total_cost_usd, screener.total_api_calls)
            log.error("RESUME: top up Anthropic credit, then re-run the IDENTICAL command. "
                      "It will skip the %d completed articles and screen the remaining %d. "
                      "No completed work is lost or re-billed.", len(done), remaining)
            # write a small resume marker so progress is inspectable without parsing the log
            (out_dir / "RESUME_STATE.json").write_text(json.dumps({
                "status": status, "n_total": len(articles), "n_complete": len(done),
                "n_remaining": remaining, "timestamp": datetime.now(timezone.utc).isoformat(),
                "message": "Re-run the identical command to resume from checkpoint.",
            }, indent=2))
            sys.exit(3)
    else:
        log.info("Nothing to screen — all articles already complete. Assembling report from log.")

    # ── all complete: reconstruct consensus + metrics from the FULL log ──
    by_pmid = _read_log(log_path)
    article_titles = {a.pmid: a.title for a in articles}
    INCLUDE_LIKE = (ScreeningDecision.INCLUDE, ScreeningDecision.UNCERTAIN)

    consensus: dict[str, ScreeningResult] = {}
    for pmid, runs in by_pmid.items():
        run_results = [_rec_to_result(runs[r]) for r in sorted(runs)]
        consensus[pmid] = screener._majority_vote(run_results)

    # restrict to retrieved articles, in stable order
    order = [a.pmid for a in articles if a.pmid in consensus]
    y_true, y_pred = [], []
    for pmid in order:
        y_true.append(pmid in gt_pmids)
        y_pred.append(consensus[pmid].decision in INCLUDE_LIKE)
    m = screening_metrics(y_true, y_pred)

    fn_list = [{"pmid": pmid, "decision": consensus[pmid].decision.value,
                "confidence": consensus[pmid].confidence, "reasoning": consensus[pmid].reasoning}
               for pmid in order if pmid in gt_pmids and consensus[pmid].decision not in INCLUDE_LIKE]
    fp_list = [{"pmid": pmid, "decision": consensus[pmid].decision.value,
                "confidence": consensus[pmid].confidence, "reasoning": consensus[pmid].reasoning}
               for pmid in order if pmid not in gt_pmids and consensus[pmid].decision in INCLUDE_LIKE]

    run_decisions = [[by_pmid[pmid].get(r, {}).get("decision", "UNCERTAIN") for pmid in order]
                     for r in range(screener.n_runs)]
    irr = inter_rater(run_decisions)

    search_pmids = {a.pmid for a in articles}
    retrieved_gt = gt_pmids & search_pmids
    missed_by_search = gt_pmids - search_pmids
    n_included = sum(1 for pmid in order if consensus[pmid].decision in INCLUDE_LIKE)

    # cost + integrity from the FULL log (sums across all sessions)
    logged_cost, logged_calls, n_billing_records = 0.0, 0, 0
    with jsonlines.open(log_path) as reader:
        for rec in reader:
            logged_calls += 1
            logged_cost += rec.get("cost_usd", 0.0) or 0.0
            if "credit balance" in (rec.get("reasoning", "") or "").lower():
                n_billing_records += 1

    report = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "config": args.config,
        "harness": "HardenedScreener + resumable checkpoint (skips completed PMIDs; "
                   "aborts on billing 400 with work preserved; retries 429/5xx; decisions identical to release)",
        "resume_status": status,
        "n_billing_error_records": n_billing_records,
        "reference_review": ground_truth.get("reference_review", {}).get("title"),
        "search": {"query": query.query, "n_retrieved": len(articles),
                   "n_ground_truth_pubmed_indexed": len(gt_pmids),
                   "n_ground_truth_retrieved": len(retrieved_gt),
                   "ground_truth_missed_by_search": sorted(missed_by_search),
                   "ground_truth_retrieved_pmids": sorted(retrieved_gt)},
        "screening": {"n_included_by_screener": n_included, **m},
        "inter_rater_agreement": irr,
        "errors": {"false_negatives": fn_list, "false_positives": fp_list},
        "cost": {"total_cost_usd_logged": round(logged_cost, 4),
                 "total_api_calls_logged": logged_calls,
                 "model": screener.model, "n_runs_per_article": screener.n_runs,
                 "temperature": screener.temperature},
    }
    (out_dir / "oos_screening_report.json").write_text(json.dumps(report, indent=2, default=str))
    (out_dir / "RESUME_STATE.json").write_text(json.dumps(
        {"status": "complete", "n_total": len(articles), "n_complete": len(order)}, indent=2))

    print("\n" + "=" * 60)
    print(f"OUT-OF-SAMPLE SCREENING (resumable) — {cfg.title[:60]}")
    print("=" * 60)
    print(f"  Sensitivity {m['sensitivity']:.3f} ({m['tp']}/{m['tp']+m['fn']})")
    print(f"  Specificity {m['specificity']:.3f} ({m['tn']}/{m['tn']+m['fp']})")
    print(f"  PPV {m['ppv']:.3f}  NPV {m['npv']:.3f}  F1 {m['f1']:.3f}  kappa {m['cohens_kappa']:.3f}")
    print(f"  TP={m['tp']} FP={m['fp']} TN={m['tn']} FN={m['fn']} (n={m['n_total']})")
    print(f"  Search retrieval of ground truth: {len(retrieved_gt)}/{len(gt_pmids)}; missed: {sorted(missed_by_search) or 'none'}")
    print(f"  Inter-rater mean kappa: {irr.get('mean_pairwise_kappa', irr.get('overall_kappa')):.3f}")
    print(f"  Cost (logged, all sessions): ${logged_cost:.4f} over {logged_calls} API calls")
    print(f"  Billing-error records in log: {n_billing_records}  (must be 0)")
    print(f"  Resume status: {status}")


if __name__ == "__main__":
    asyncio.run(main())
