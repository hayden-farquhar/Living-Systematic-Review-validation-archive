"""Hardened OOS-screening driver. Mirrors scripts/run_oos_screening.py exactly
EXCEPT the screener: a small subclass that ABORTS LOUDLY on billing/credit 400s
(the failure mode that silently corrupted the first melatonin run) and retries
transient transport errors with exponential backoff. The per-article triple-vote
decision logic is inherited UNCHANGED from the released AbstractScreener.

Why this exists: the released `AbstractScreener._single_screen` converts every
`anthropic.APIError` into the UNCERTAIN sentinel, which counts as INCLUDE-like
under the high-sensitivity policy. A credit-balance 400 therefore propagates
silently into the screening decisions — exactly what happened on 2026-05-30
and turned 492/836 articles into phantom inclusions. This driver makes a
billing 400 abort the run with a non-zero exit, and additionally retries
transients (429 / 5xx / timeouts / connection errors).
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
from datetime import datetime, timezone
from itertools import combinations
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

import anthropic
from dotenv import load_dotenv

from src.config import load_config
from src.models import ScreeningDecision, ScreeningResult
from src.screen import abstract_screener as ascreen
from src.screen.abstract_screener import AbstractScreener
from src.search.pubmed_client import PubMedClient
from src.search.query_builder import build_query_from_config

TRANSIENT = (anthropic.RateLimitError, anthropic.APITimeoutError,
             anthropic.APIConnectionError, anthropic.InternalServerError)


class BillingExhaustedError(RuntimeError):
    pass


class HardenedScreener(AbstractScreener):
    """Released decision logic + transport hardening.

    Behaviour vs released AbstractScreener:
      - Billing 400 ("credit balance is too low" / "billing"): RAISE
        BillingExhaustedError, which the driver catches and aborts the run.
        Never returns UNCERTAIN for a billing failure.
      - Transient errors (RateLimit, Timeout, Connection, InternalServer,
        APIStatusError with status 429/500/502/503/529): exponential backoff,
        up to 6 attempts; only after exhaustion falls back to UNCERTAIN
        sentinel (matching the released failure mode for genuine outages).
      - Non-transient APIStatusError that is NOT a billing error: re-raises
        (loud failure, never silent UNCERTAIN).
      - Successful response path is byte-for-byte identical to the released
        _single_screen (same parsing, same _to_screening_result).
    """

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
            except TRANSIENT as e:
                last_exc = e
                time.sleep(min(2 ** attempt + random.random(), 30))
            except anthropic.APIStatusError as e:
                msg = (str(getattr(e, "message", None) or "") + " " + str(getattr(e, "body", None) or "")).lower()
                if "credit balance" in msg or "billing" in msg or "insufficient_quota" in msg:
                    raise BillingExhaustedError(f"Billing/credit failure at PMID {pmid} run {run_id}: {msg[:240]}")
                if e.status_code in (429, 500, 502, 503, 529):
                    last_exc = e
                    time.sleep(min(2 ** attempt + random.random(), 30))
                else:
                    raise
        else:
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
        except Exception as e:
            return ScreeningResult(pmid=pmid, decision=ScreeningDecision.UNCERTAIN, confidence=0.0,
                                   reasoning=f"Parse error: {e}. Raw: {raw_text[:200]}",
                                   run_id=run_id, model=self.model,
                                   prompt_tokens=input_tokens, completion_tokens=output_tokens, cost_usd=cost)


# ── pure-python metric helpers (identical to scripts/run_oos_screening.py) ──
def cohen_kappa(a, b):
    cats = sorted(set(a) | set(b))
    idx = {c: i for i, c in enumerate(cats)}
    n = len(a)
    if n == 0: return 0.0
    k = len(cats)
    m = [[0] * k for _ in range(k)]
    for x, y in zip(a, b):
        m[idx[x]][idx[y]] += 1
    po = sum(m[i][i] for i in range(k)) / n
    row = [sum(m[i]) for i in range(k)]
    col = [sum(m[i][j] for i in range(k)) for j in range(k)]
    pe = sum((row[i] / n) * (col[i] / n) for i in range(k))
    return 1.0 if pe == 1.0 else (po - pe) / (1 - pe)


def screening_metrics(y_true, y_pred):
    tp = sum(1 for t, p in zip(y_true, y_pred) if t and p)
    fp = sum(1 for t, p in zip(y_true, y_pred) if (not t) and p)
    tn = sum(1 for t, p in zip(y_true, y_pred) if (not t) and (not p))
    fn = sum(1 for t, p in zip(y_true, y_pred) if t and (not p))
    n = len(y_true)
    sens = tp / (tp + fn) if (tp + fn) else 0.0
    spec = tn / (tn + fp) if (tn + fp) else 0.0
    ppv = tp / (tp + fp) if (tp + fp) else 0.0
    npv = tn / (tn + fn) if (tn + fn) else 0.0
    acc = (tp + tn) / n if n else 0.0
    f1 = 2 * ppv * sens / (ppv + sens) if (ppv + sens) else 0.0
    kappa = cohen_kappa([int(t) for t in y_true], [int(p) for p in y_pred])
    return dict(tp=tp, fp=fp, tn=tn, fn=fn, sensitivity=sens, specificity=spec,
                ppv=ppv, npv=npv, accuracy=acc, f1=f1, cohens_kappa=kappa, n_total=n)


def inter_rater(run_decisions):
    if len(run_decisions) < 2:
        return {"overall_kappa": 1.0}
    ks = [cohen_kappa(run_decisions[i], run_decisions[j])
          for i, j in combinations(range(len(run_decisions)), 2)]
    return {"pairwise_kappas": ks, "mean_pairwise_kappa": sum(ks) / len(ks),
            "min_pairwise_kappa": min(ks), "max_pairwise_kappa": max(ks)}


async def main():
    p = argparse.ArgumentParser()
    p.add_argument("--config", required=True)
    p.add_argument("--ground-truth", required=True)
    p.add_argument("--out-dir", required=True)
    args = p.parse_args()

    load_dotenv(PROJECT_ROOT / ".env")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    log = logging.getLogger("oos-safe")

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    # wipe any prior log for a clean run
    (out_dir / "screened").mkdir(exist_ok=True)
    (out_dir / "screened" / "screening_log.jsonl").unlink(missing_ok=True)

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

    log.info("Screening %d articles (%d runs each, temp %.1f) [HARDENED: aborts on billing 400, retries transients]...",
             len(articles), screener.n_runs, screener.temperature)
    try:
        results = screener.screen_batch(articles)
    except BillingExhaustedError as e:
        log.error("ABORT: %s", e)
        log.error("Partial cost so far: $%.4f over %d calls. Re-run after topping up credit.",
                  screener.total_cost_usd, screener.total_api_calls)
        sys.exit(2)

    cost = screener.get_cost_summary()
    log.info("Screening complete. Cost $%.4f over %d API calls.",
             cost["total_cost_usd"], cost["total_api_calls"])

    INCLUDE_LIKE = (ScreeningDecision.INCLUDE, ScreeningDecision.UNCERTAIN)
    y_true, y_pred = [], []
    for r in results:
        y_true.append(r.pmid in gt_pmids)
        y_pred.append(r.decision in INCLUDE_LIKE)
    m = screening_metrics(y_true, y_pred)

    fn_list = [{"pmid": r.pmid, "decision": r.decision.value, "confidence": r.confidence,
                "reasoning": r.reasoning} for r in results
               if r.pmid in gt_pmids and r.decision not in INCLUDE_LIKE]
    fp_list = [{"pmid": r.pmid, "decision": r.decision.value, "confidence": r.confidence,
                "reasoning": r.reasoning} for r in results
               if r.pmid not in gt_pmids and r.decision in INCLUDE_LIKE]

    import jsonlines
    by_pmid = {}
    with jsonlines.open(out_dir / "screened" / "screening_log.jsonl") as reader:
        for rec in reader:
            by_pmid.setdefault(rec["pmid"], {})[rec["run_id"]] = rec["decision"]
    order = sorted(by_pmid)
    run_decisions = [[by_pmid[p].get(r, "UNCERTAIN") for p in order] for r in range(screener.n_runs)]
    irr = inter_rater(run_decisions)

    search_pmids = {a.pmid for a in articles}
    retrieved_gt = gt_pmids & search_pmids
    missed_by_search = gt_pmids - search_pmids
    n_included = sum(1 for r in results if r.decision in INCLUDE_LIKE)

    # integrity check: how many records contain the credit-error string? Should be 0.
    n_billing_records = 0
    with jsonlines.open(out_dir / "screened" / "screening_log.jsonl") as reader:
        for rec in reader:
            if "credit balance" in (rec.get("reasoning", "") or "").lower():
                n_billing_records += 1

    report = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "config": args.config,
        "harness": "HardenedScreener (aborts on billing 400; retries 429/5xx; released decision logic otherwise)",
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
        "cost": cost,
    }
    report_path = out_dir / "oos_screening_report.json"
    report_path.write_text(json.dumps(report, indent=2, default=str))

    print("\n" + "=" * 60)
    print(f"OUT-OF-SAMPLE SCREENING (hardened) — {cfg.title[:60]}")
    print("=" * 60)
    print(f"  Sensitivity {m['sensitivity']:.3f} ({m['tp']}/{m['tp']+m['fn']})")
    print(f"  Specificity {m['specificity']:.3f} ({m['tn']}/{m['tn']+m['fp']})")
    print(f"  PPV {m['ppv']:.3f}  NPV {m['npv']:.3f}  F1 {m['f1']:.3f}  kappa {m['cohens_kappa']:.3f}")
    print(f"  TP={m['tp']} FP={m['fp']} TN={m['tn']} FN={m['fn']} (n={m['n_total']})")
    print(f"\n  Search retrieval of ground truth: {len(retrieved_gt)}/{len(gt_pmids)}; missed: {sorted(missed_by_search) or 'none'}")
    print(f"  Inter-rater mean kappa: {irr.get('mean_pairwise_kappa', irr.get('overall_kappa')):.3f}")
    print(f"  Cost: ${cost['total_cost_usd']:.4f} over {cost['total_api_calls']} API calls")
    print(f"  Billing-error records in log: {n_billing_records}  (must be 0)")
    print(f"\n  Saved report to {report_path}")


if __name__ == "__main__":
    asyncio.run(main())
