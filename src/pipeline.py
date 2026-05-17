"""End-to-end pipeline orchestrator for the living systematic review."""

from __future__ import annotations

import asyncio
import json
import logging
import os
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from rich.console import Console
from rich.table import Table

from src.models import (
    PubMedArticle,
    ScreeningDecision,
    ScreeningResult,
    StudyExtraction,
)
from src.config import ReviewConfig, load_config
from src.search.pubmed_client import PubMedClient
from src.search.query_builder import SearchQuery, build_query_from_config, build_statin_sepsis_query
from src.screen.abstract_screener import AbstractScreener
from src.extract.pico_extractor import PICOExtractor
from src.validate.human_comparison import (
    evaluate_screening,
    generate_error_analysis,
    get_included_pmids,
    load_ground_truth,
)
from src.validate.extraction_comparison import compare_extractions

logger = logging.getLogger(__name__)
console = Console()

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _load_env() -> None:
    """Load .env file if present."""
    env_path = PROJECT_ROOT / ".env"
    if env_path.exists():
        load_dotenv(env_path)


class Pipeline:
    """Orchestrates search → screen → extract → validate."""

    def __init__(
        self,
        config_path: Path | str | None = None,
        data_dir: Path | None = None,
        screening_model: str | None = None,
        extraction_model: str | None = None,
    ) -> None:
        _load_env()
        self.config = load_config(config_path)
        self.data_dir = data_dir or PROJECT_ROOT / "data"

        # Use config models unless explicitly overridden
        s_model = screening_model or self.config.screening_model.model
        e_model = extraction_model or self.config.extraction_model.model

        self.pubmed = PubMedClient(
            api_key=os.environ.get("NCBI_API_KEY", ""),
            data_dir=self.data_dir / "search_results",
        )
        self.screener = AbstractScreener(
            model=s_model,
            n_runs=self.config.screening_model.n_runs,
            temperature=self.config.screening_model.temperature,
            log_dir=self.data_dir / "screened",
            prompt_template=self.config.build_screening_prompt() if self.config.inclusion_criteria else None,
        )
        self.extractor = PICOExtractor(
            model=e_model,
            log_dir=self.data_dir / "extracted",
            pico_prompt_template=self.config.build_extraction_prompt() if self.config.primary_outcomes else None,
        )
        gt_path = self.data_dir / "cochrane_reference" / "ground_truth.json"
        self.ground_truth = load_ground_truth(gt_path) if gt_path.exists() else {}

    async def run_search(
        self,
        min_date: date | None = None,
        max_date: date | None = None,
    ) -> list[PubMedArticle]:
        """Stage 1: Search PubMed for candidate studies."""
        console.print("\n[bold blue]Stage 1: PubMed Search[/bold blue]")

        if self.config.intervention_terms_mesh or self.config.intervention_terms_free:
            query = build_query_from_config(self.config, min_date=min_date, max_date=max_date)
        else:
            query = build_statin_sepsis_query(min_date=min_date, max_date=max_date)
        console.print(f"  Query: {query.description}")

        articles = await self.pubmed.search_and_fetch(query)
        console.print(f"  Found [green]{len(articles)}[/green] articles")

        # Check coverage of ground truth studies
        found_pmids = {a.pmid for a in articles}
        gt_pmids = get_included_pmids(self.ground_truth)
        missing = gt_pmids - found_pmids
        if missing:
            console.print(
                f"  [yellow]Warning:[/yellow] Missing {len(missing)} "
                f"ground truth PMIDs: {missing}"
            )
        else:
            console.print(
                f"  [green]All {len(gt_pmids)} ground truth "
                "studies found in search results[/green]"
            )

        return articles

    def run_screening(
        self, articles: list[PubMedArticle]
    ) -> list[ScreeningResult]:
        """Stage 2: LLM abstract screening with majority voting."""
        console.print(f"\n[bold blue]Stage 2: Abstract Screening[/bold blue]")
        console.print(
            f"  Model: {self.screener.model}, "
            f"Runs: {self.screener.n_runs}, "
            f"Temperature: {self.screener.temperature}"
        )
        console.print(f"  Screening {len(articles)} articles...")

        results = self.screener.screen_batch(articles)

        included = sum(
            1 for r in results
            if r.decision in (ScreeningDecision.INCLUDE, ScreeningDecision.UNCERTAIN)
        )
        excluded = sum(1 for r in results if r.decision == ScreeningDecision.EXCLUDE)

        console.print(f"\n  Results: [green]{included} included[/green], "
                       f"[red]{excluded} excluded[/red]")

        cost = self.screener.get_cost_summary()
        console.print(
            f"  Cost: ${cost['total_cost_usd']:.4f} "
            f"({cost['total_api_calls']} API calls, "
            f"{cost['total_input_tokens']:,} input + "
            f"{cost['total_output_tokens']:,} output tokens)"
        )

        return results

    async def run_extraction(
        self,
        articles: list[PubMedArticle],
        screening_results: list[ScreeningResult],
    ) -> list[StudyExtraction]:
        """Stage 3: Extract PICO data from included studies."""
        console.print(f"\n[bold blue]Stage 3: Data Extraction[/bold blue]")
        console.print(f"  Model: {self.extractor.model}")

        # Get included PMIDs
        included_pmids = {
            r.pmid for r in screening_results
            if r.decision in (ScreeningDecision.INCLUDE, ScreeningDecision.UNCERTAIN)
        }
        included_articles = [a for a in articles if a.pmid in included_pmids]
        console.print(f"  Extracting from {len(included_articles)} included studies")

        # Fetch full text where available
        console.print("  Fetching full text from PMC...")
        articles_with_text: list[tuple[PubMedArticle, str | None]] = []
        n_full = 0
        for article in included_articles:
            full_text = None
            if article.pmc_id:
                full_text = await self.pubmed.fetch_full_text(article.pmc_id)
                if full_text:
                    n_full += 1
            articles_with_text.append((article, full_text))

        console.print(
            f"  Full text available: {n_full}/{len(included_articles)} "
            f"({len(included_articles) - n_full} abstract-only)"
        )

        # Run extraction
        console.print("  Running PICO extraction + self-verification + RoB assessment...")
        extractions = self.extractor.extract_batch(articles_with_text)

        # Save extractions
        extraction_path = self.data_dir / "extracted" / "extractions.json"
        extraction_path.parent.mkdir(parents=True, exist_ok=True)
        extraction_data = [e.model_dump() for e in extractions]
        extraction_path.write_text(json.dumps(extraction_data, indent=2, default=str))

        cost = self.extractor.get_cost_summary()
        console.print(
            f"  Cost: ${cost['total_cost_usd']:.4f} "
            f"({cost['total_api_calls']} API calls)"
        )

        # Print extraction summary
        self._print_extraction_summary(extractions)

        return extractions

    def run_screening_validation(
        self,
        screening_results: list[ScreeningResult],
        search_pmids: set[str] | None = None,
    ) -> dict[str, Any]:
        """Stage 4a: Validate screening against ground truth."""
        console.print(f"\n[bold blue]Stage 4a: Screening Validation[/bold blue]")

        gt_pmids = get_included_pmids(self.ground_truth)
        metrics = evaluate_screening(screening_results, gt_pmids, search_pmids)

        console.print(metrics.summary())

        errors = generate_error_analysis(screening_results, gt_pmids)
        if errors["false_negatives"]:
            console.print(
                f"\n  [red]False negatives ({len(errors['false_negatives'])} "
                "missed studies):[/red]"
            )
            for fn in errors["false_negatives"]:
                console.print(f"    PMID {fn['pmid']}: {fn['reasoning'][:80]}")

        return {
            "metrics": {
                "sensitivity": metrics.sensitivity,
                "specificity": metrics.specificity,
                "ppv": metrics.ppv,
                "npv": metrics.npv,
                "accuracy": metrics.accuracy,
                "f1": metrics.f1,
                "cohens_kappa": metrics.cohens_kappa,
                "tp": metrics.tp, "fp": metrics.fp,
                "tn": metrics.tn, "fn": metrics.fn,
                "n_total": metrics.n_total,
            },
            "errors": errors,
        }

    def run_extraction_validation(
        self,
        extractions: list[StudyExtraction],
    ) -> dict[str, Any]:
        """Stage 4b: Validate extraction against ground truth."""
        console.print(f"\n[bold blue]Stage 4b: Extraction Validation[/bold blue]")

        gt_path = self.data_dir / "cochrane_reference" / "ground_truth.json"
        accuracy = compare_extractions(extractions, gt_path)

        console.print(accuracy.summary)

        if accuracy.mortality_errors:
            console.print("\n  [yellow]Extraction discrepancies:[/yellow]")
            for err in accuracy.mortality_errors:
                console.print(
                    f"    {err['author']} {err['year']} (PMID {err['pmid']}): "
                    f"GT {err['gt_intervention']} vs {err['gt_control']} "
                    f"({err['gt_timepoint']}), "
                    f"LLM {err['llm_intervention']} vs {err['llm_control']} "
                    f"({err.get('llm_timepoint', '?')})"
                )

        return {
            "n_studies": accuracy.n_studies,
            "n_with_mortality_data": accuracy.n_with_mortality_data,
            "n_mortality_match": accuracy.n_mortality_match,
            "n_mortality_within_5pct": accuracy.n_mortality_within_5pct,
            "errors": accuracy.mortality_errors,
        }

    async def run_full_pipeline(
        self,
        min_date: date | None = None,
        max_date: date | None = None,
        skip_screening: bool = False,
    ) -> dict[str, Any]:
        """Run the complete search → screen → extract → validate pipeline."""
        console.print("[bold]Living Systematic Review Pipeline[/bold]")
        console.print("=" * 50)

        # Search
        articles = await self.run_search(min_date=min_date, max_date=max_date)
        search_pmids = {a.pmid for a in articles}

        # Screen
        if skip_screening:
            console.print("\n[yellow]Skipping screening — using ground truth inclusions[/yellow]")
            gt_pmids = get_included_pmids(self.ground_truth)
            screening_results = [
                ScreeningResult(
                    pmid=a.pmid,
                    decision=ScreeningDecision.INCLUDE if a.pmid in gt_pmids else ScreeningDecision.EXCLUDE,
                    confidence=1.0,
                    reasoning="Ground truth",
                )
                for a in articles
            ]
            screening_report = {}
        else:
            screening_results = self.run_screening(articles)
            screening_report = self.run_screening_validation(
                screening_results, search_pmids
            )

        # Extract
        extractions = await self.run_extraction(articles, screening_results)

        # Validate extraction
        extraction_report = self.run_extraction_validation(extractions)

        # Save combined report
        report = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "screening": screening_report,
            "extraction": extraction_report,
            "cost": {
                "screening": self.screener.get_cost_summary(),
                "extraction": self.extractor.get_cost_summary(),
            },
        }
        report_path = self.data_dir / "synthesis" / "validation_report.json"
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, indent=2))
        console.print(f"\n  Saved report to {report_path}")

        # Final summary
        self._print_final_summary(articles, screening_results, extractions, report)

        return report

    def _print_extraction_summary(
        self, extractions: list[StudyExtraction]
    ) -> None:
        """Print a summary table of extracted data."""
        table = Table(title="Extracted Studies")
        table.add_column("Author", style="bold")
        table.add_column("Year")
        table.add_column("Statin")
        table.add_column("N")
        table.add_column("Mortality (I)")
        table.add_column("Mortality (C)")
        table.add_column("Timepoint")
        table.add_column("RoB")

        for ext in sorted(extractions, key=lambda e: e.year):
            table.add_row(
                ext.first_author,
                str(ext.year),
                ext.statin_type,
                str(ext.sample_size or "?"),
                f"{ext.mortality_intervention}/{ext.mortality_intervention_n}"
                if ext.mortality_intervention is not None else "—",
                f"{ext.mortality_control}/{ext.mortality_control_n}"
                if ext.mortality_control is not None else "—",
                ext.mortality_timepoint or "—",
                ext.risk_of_bias or "—",
            )

        console.print(table)

    def _print_final_summary(
        self,
        articles: list[PubMedArticle],
        screening_results: list[ScreeningResult],
        extractions: list[StudyExtraction],
        report: dict[str, Any],
    ) -> None:
        """Print final pipeline summary."""
        console.print("\n[bold]Pipeline Summary[/bold]")
        table = Table()
        table.add_column("Metric", style="bold")
        table.add_column("Value")
        table.add_row("Articles searched", str(len(articles)))
        table.add_row(
            "Articles included",
            str(sum(
                1 for r in screening_results
                if r.decision != ScreeningDecision.EXCLUDE
            )),
        )
        table.add_row("Studies extracted", str(len(extractions)))

        if report.get("screening", {}).get("metrics"):
            m = report["screening"]["metrics"]
            table.add_row("Screening sensitivity", f"{m['sensitivity']:.3f}")
            table.add_row("Screening specificity", f"{m['specificity']:.3f}")
            table.add_row("Screening Cohen's kappa", f"{m['cohens_kappa']:.3f}")

        if report.get("extraction"):
            e = report["extraction"]
            table.add_row(
                "Extraction exact match",
                f"{e['n_mortality_match']}/{e['n_with_mortality_data']}",
            )

        total_cost = (
            report["cost"]["screening"]["total_cost_usd"]
            + report["cost"]["extraction"]["total_cost_usd"]
        )
        table.add_row("Total cost", f"${total_cost:.4f}")
        console.print(table)


async def main() -> None:
    """CLI entry point."""
    import argparse

    logging.basicConfig(level=logging.INFO)

    parser = argparse.ArgumentParser(
        description="Run the living systematic review pipeline"
    )
    parser.add_argument(
        "--config", type=str, default=None,
        help="Path to review_config.yaml (default: configs/review_config.yaml)",
    )
    parser.add_argument(
        "--min-date", type=str, default=None,
        help="Start date for search (YYYY-MM-DD)",
    )
    parser.add_argument(
        "--max-date", type=str, default=None,
        help="End date for search (YYYY-MM-DD)",
    )
    parser.add_argument(
        "--screening-model", type=str, default=None,
        help="Override screening model from config",
    )
    parser.add_argument(
        "--extraction-model", type=str, default=None,
        help="Override extraction model from config",
    )
    parser.add_argument(
        "--skip-screening", action="store_true",
        help="Skip screening and use ground truth inclusions for extraction testing",
    )
    args = parser.parse_args()

    min_d = date.fromisoformat(args.min_date) if args.min_date else None
    max_d = date.fromisoformat(args.max_date) if args.max_date else None

    pipeline = Pipeline(
        config_path=args.config,
        screening_model=args.screening_model,
        extraction_model=args.extraction_model,
    )
    await pipeline.run_full_pipeline(
        min_date=min_d,
        max_date=max_d,
        skip_screening=args.skip_screening,
    )


if __name__ == "__main__":
    asyncio.run(main())
