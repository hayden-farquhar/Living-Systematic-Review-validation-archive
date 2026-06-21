"""Out-of-sample SCREENING validation driver.

Runs the released, config-driven pipeline components (PubMedClient +
AbstractScreener with a config-generated screening prompt) on a NEW topic and
scores the screening decisions against an independently-verified ground-truth
set — WITHOUT re-using or modifying the validated pipeline code.

The point of this script is generalisation: the screening prompt methodology
(triple-run, temperature 0.3, "when in doubt include", criterion-level
structured JSON) is identical to the development topic; only the YAML config
changed. The included-PMID list is loaded ONLY for scoring after the run, never
to tune the query or criteria.

The extraction stage is intentionally NOT run here: the released extraction
prompt is still statin-specific, and the reviewer's key request was an
out-of-sample SCREENING test.

Note on metrics: the screening confusion-matrix / Cohen's-kappa arithmetic is
computed inline here (pure numpy) using the SAME definitions as
src/validate/metrics.py. This is deliberate — importing sklearn pulls in the
whole pandas stack, which on this machine triggers a multi-minute macOS
code-signing verification per binary. The screening itself (search + LLM
screening) uses the unmodified released components.

Usage:
    python scripts/run_oos_screening.py \
        --config configs/examples/corticosteroids_cap.yaml \
        --ground-truth data/oos_cap_reference/ground_truth.json \
        --out-dir data/oos_cap_corticosteroids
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

from dotenv import load_dotenv

from src.config import load_config
from src.models import ScreeningDecision
from src.search.pubmed_client import PubMedClient
from src.search.query_builder import build_query_from_config
from src.screen.abstract_screener import AbstractScreener


# ── sklearn-free metric helpers (identical definitions to src/validate/metrics.py)
def cohen_kappa(a: list, b: list) -> float:
    """General Cohen's kappa for two equal-length label sequences."""
    cats = sorted(set(a) | set(b))
    idx = {c: i for i, c in enumerate(cats)}
    n = len(a)
    if n == 0:
        return 0.0
    k = len(cats)
    m = [[0] * k for _ in range(k)]
    for x, y in zip(a, b):
        m[idx[x]][idx[y]] += 1
    po = sum(m[i][i] for i in range(k)) / n
    row = [sum(m[i]) for i in range(k)]
    col = [sum(m[i][j] for i in range(k)) for j in range(k)]
    pe = sum((row[i] / n) * (col[i] / n) for i in range(k))
    return 1.0 if pe == 1.0 else (po - pe) / (1 - pe)


def screening_metrics(y_true: list[bool], y_pred: list[bool]) -> dict:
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


def inter_rater(run_decisions: list[list[str]]) -> dict:
    if len(run_decisions) < 2:
        return {"overall_kappa": 1.0}
    ks = [cohen_kappa(run_decisions[i], run_decisions[j])
          for i, j in combinations(range(len(run_decisions)), 2)]
    return {"pairwise_kappas": ks, "mean_pairwise_kappa": sum(ks) / len(ks),
            "min_pairwise_kappa": min(ks), "max_pairwise_kappa": max(ks)}


async def main() -> None:
    parser = argparse.ArgumentParser(description="Out-of-sample screening validation")
    parser.add_argument("--config", required=True)
    parser.add_argument("--ground-truth", required=True)
    parser.add_argument("--out-dir", required=True)
    args = parser.parse_args()

    load_dotenv(PROJECT_ROOT / ".env")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    log = logging.getLogger("oos")

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    cfg = load_config(args.config)
    ground_truth = json.loads(Path(args.ground_truth).read_text())
    gt_pmids = {s["pmid"] for s in ground_truth["included_studies"] if s.get("pmid")}
    log.info("Config '%s'; %d PubMed-indexed ground-truth PMIDs", cfg.title, len(gt_pmids))

    pubmed = PubMedClient(api_key=os.environ.get("NCBI_API_KEY", ""),
                          data_dir=out_dir / "search_results")
    screener = AbstractScreener(
        model=cfg.screening_model.model, n_runs=cfg.screening_model.n_runs,
        temperature=cfg.screening_model.temperature, log_dir=out_dir / "screened",
        prompt_template=cfg.build_screening_prompt())

    # ── Stage 1: search ────────────────────────────────────────────────
    query = build_query_from_config(cfg)
    log.info("Searching PubMed...")
    articles = await pubmed.search_and_fetch(query)
    search_pmids = {a.pmid for a in articles}
    retrieved_gt = gt_pmids & search_pmids
    missed_by_search = gt_pmids - search_pmids
    log.info("Retrieved %d articles; ground-truth retrieval %d/%d (missed: %s)",
             len(articles), len(retrieved_gt), len(gt_pmids), sorted(missed_by_search) or "none")

    # ── Stage 2: screen (released component, unmodified) ───────────────
    log.info("Screening %d articles (%d runs each, temp %.1f)...",
             len(articles), screener.n_runs, screener.temperature)
    results = screener.screen_batch(articles)
    cost = screener.get_cost_summary()
    log.info("Screening complete. Cost $%.4f over %d API calls.",
             cost["total_cost_usd"], cost["total_api_calls"])

    # ── Stage 3: score (ground truth used ONLY here) ──────────────────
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

    # Inter-rater agreement across the 3 runs, from the screening log
    import jsonlines
    by_pmid: dict[str, dict[int, str]] = {}
    with jsonlines.open(out_dir / "screened" / "screening_log.jsonl") as reader:
        for rec in reader:
            by_pmid.setdefault(rec["pmid"], {})[rec["run_id"]] = rec["decision"]
    order = sorted(by_pmid)
    run_decisions = [[by_pmid[p].get(r, "UNCERTAIN") for p in order]
                     for r in range(screener.n_runs)]
    irr = inter_rater(run_decisions)

    n_included = sum(1 for r in results if r.decision in INCLUDE_LIKE)

    report = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "config": args.config,
        "reference_review": ground_truth.get("reference_review", {}).get("title"),
        "search": {
            "query": query.query,
            "n_retrieved": len(articles),
            "n_ground_truth_pubmed_indexed": len(gt_pmids),
            "n_ground_truth_retrieved": len(retrieved_gt),
            "ground_truth_missed_by_search": sorted(missed_by_search),
            "ground_truth_retrieved_pmids": sorted(retrieved_gt),
        },
        "screening": {"n_included_by_screener": n_included, **m},
        "inter_rater_agreement": irr,
        "errors": {"false_negatives": fn_list, "false_positives": fp_list},
        "cost": cost,
    }
    report_path = out_dir / "oos_screening_report.json"
    report_path.write_text(json.dumps(report, indent=2, default=str))

    print("\n" + "=" * 60)
    print("OUT-OF-SAMPLE SCREENING RESULT (corticosteroids for CAP)")
    print("=" * 60)
    print(f"  Screening sensitivity: {m['sensitivity']:.3f} ({m['tp']}/{m['tp']+m['fn']})")
    print(f"  Screening specificity: {m['specificity']:.3f} ({m['tn']}/{m['tn']+m['fp']})")
    print(f"  PPV {m['ppv']:.3f}  NPV {m['npv']:.3f}  F1 {m['f1']:.3f}  kappa {m['cohens_kappa']:.3f}")
    print(f"  TP={m['tp']} FP={m['fp']} TN={m['tn']} FN={m['fn']}  (n={m['n_total']})")
    print(f"\nSearch retrieval of ground truth: {len(retrieved_gt)}/{len(gt_pmids)}")
    if missed_by_search:
        print(f"  Missed by search: {sorted(missed_by_search)}")
    print(f"Screener included: {n_included} of {len(articles)}")
    print(f"False negatives: {len(fn_list)}, False positives: {len(fp_list)}")
    print(f"Inter-rater (mean pairwise kappa): "
          f"{irr.get('mean_pairwise_kappa', irr.get('overall_kappa')):.3f}")
    print(f"Cost: ${cost['total_cost_usd']:.4f} over {cost['total_api_calls']} API calls")
    print(f"\nSaved report to {report_path}")


if __name__ == "__main__":
    asyncio.run(main())
