"""Living systematic review HTML report generator."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.models import MetaAnalysisResult, StudyExtraction
from src.synthesise.meta_analysis import LeaveOneOutResult, SubgroupResult


def generate_report(
    extractions: list[StudyExtraction],
    result: MetaAnalysisResult,
    leave_one_out_results: list[LeaveOneOutResult] | None = None,
    subgroup_results: list[SubgroupResult] | None = None,
    screening_metrics: dict[str, Any] | None = None,
    extraction_metrics: dict[str, Any] | None = None,
    cost_summary: dict[str, Any] | None = None,
    save_path: Path | str = "data/synthesis/living_report.html",
) -> str:
    """Generate an HTML living review report.

    Returns the HTML string and saves to file.
    """
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    # Build study table rows
    study_rows = ""
    for ext in sorted(extractions, key=lambda e: e.year):
        mort_i = f"{ext.mortality_intervention}/{ext.mortality_intervention_n}" if ext.mortality_intervention is not None else "—"
        mort_c = f"{ext.mortality_control}/{ext.mortality_control_n}" if ext.mortality_control is not None else "—"
        study_rows += f"""
        <tr>
            <td>{ext.first_author} {ext.year}</td>
            <td>{ext.statin_type}</td>
            <td>{ext.statin_dose}</td>
            <td>{ext.sample_size or '?'}</td>
            <td>{mort_i}</td>
            <td>{mort_c}</td>
            <td>{ext.mortality_timepoint or '—'}</td>
            <td>{ext.risk_of_bias}</td>
        </tr>"""

    # Leave-one-out table
    loo_rows = ""
    if leave_one_out_results:
        for loo in leave_one_out_results:
            loo_rows += f"""
            <tr>
                <td>{loo.excluded_study}</td>
                <td>{loo.pooled_effect:.2f} [{loo.pooled_lower:.2f}, {loo.pooled_upper:.2f}]</td>
                <td>{loo.i_squared:.1f}%</td>
            </tr>"""

    # Subgroup table
    sub_rows = ""
    if subgroup_results:
        for sub in subgroup_results:
            sub_rows += f"""
            <tr>
                <td>{sub.subgroup}</td>
                <td>{sub.n_studies}</td>
                <td>{sub.pooled_rr:.2f} [{sub.pooled_lower:.2f}, {sub.pooled_upper:.2f}]</td>
                <td>{sub.i_squared:.1f}%</td>
            </tr>"""

    # Conclusion text
    if result.pooled_effect_lower <= 1.0 <= result.pooled_effect_upper:
        conclusion = "The pooled estimate crosses the null (RR = 1.0), indicating <strong>no statistically significant effect</strong> of statins on mortality."
        conclusion_class = "neutral"
    elif result.pooled_effect_upper < 1.0:
        conclusion = "The pooled estimate favours <strong>statin therapy</strong> for reducing mortality."
        conclusion_class = "positive"
    else:
        conclusion = "The pooled estimate suggests <strong>potential harm</strong> from statin therapy."
        conclusion_class = "negative"

    # Cost section
    cost_html = ""
    if cost_summary:
        total = sum(v.get("total_cost_usd", 0) for v in cost_summary.values() if isinstance(v, dict))
        cost_html = f"""
        <div class="card">
            <h3>Pipeline Cost</h3>
            <p>Total: <strong>${total:.2f}</strong></p>
            <ul>
                <li>Screening: ${cost_summary.get('screening', {}).get('total_cost_usd', 0):.2f} ({cost_summary.get('screening', {}).get('total_api_calls', 0)} calls)</li>
                <li>Extraction: ${cost_summary.get('extraction', {}).get('total_cost_usd', 0):.2f} ({cost_summary.get('extraction', {}).get('total_api_calls', 0)} calls)</li>
            </ul>
        </div>"""

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Living Systematic Review — Statins for Sepsis</title>
    <style>
        body {{ font-family: -apple-system, system-ui, sans-serif; max-width: 1000px; margin: 0 auto; padding: 20px; color: #333; }}
        h1 {{ color: #1a1a2e; border-bottom: 3px solid #2171b5; padding-bottom: 10px; }}
        h2 {{ color: #2171b5; margin-top: 30px; }}
        .card {{ background: #f8f9fa; border-radius: 8px; padding: 20px; margin: 15px 0; border-left: 4px solid #2171b5; }}
        .highlight {{ font-size: 1.3em; font-weight: bold; color: #2171b5; }}
        table {{ border-collapse: collapse; width: 100%; margin: 15px 0; font-size: 0.9em; }}
        th {{ background: #2171b5; color: white; padding: 10px 8px; text-align: left; }}
        td {{ padding: 8px; border-bottom: 1px solid #dee2e6; }}
        tr:hover {{ background: #f1f3f5; }}
        .conclusion {{ padding: 15px; border-radius: 8px; margin: 15px 0; }}
        .neutral {{ background: #fff3cd; border: 1px solid #ffc107; }}
        .positive {{ background: #d4edda; border: 1px solid #28a745; }}
        .negative {{ background: #f8d7da; border: 1px solid #dc3545; }}
        .meta {{ color: #6c757d; font-size: 0.85em; }}
        .forest-img {{ max-width: 100%; border: 1px solid #dee2e6; border-radius: 4px; margin: 10px 0; }}
    </style>
</head>
<body>
    <h1>Living Systematic Review — Statins for Sepsis</h1>
    <p class="meta">Last updated: {now} | Automated by LLM pipeline</p>

    <div class="card">
        <h3>Current Evidence Summary</h3>
        <p>Pooled Risk Ratio: <span class="highlight">{result.pooled_effect:.2f}</span>
           (95% CI: {result.pooled_effect_lower:.2f} – {result.pooled_effect_upper:.2f})</p>
        <p>Studies included: <strong>{result.n_studies}</strong> |
           Effect measure: {result.effect_measure} |
           Model: DerSimonian-Laird random effects</p>
        <p>Heterogeneity: I² = {result.i_squared:.1f}%, τ² = {result.tau_squared:.4f},
           Q = {result.cochran_q:.2f} (p = {result.cochran_q_p:.3f})</p>
        {"<p>Prediction interval: " + f"{result.prediction_interval_lower:.2f} – {result.prediction_interval_upper:.2f}" + "</p>" if result.prediction_interval_lower else ""}
        {"<p>Egger's test for publication bias: p = " + f"{result.egger_p:.3f}" + "</p>" if result.egger_p else ""}
    </div>

    <div class="conclusion {conclusion_class}">
        <strong>Conclusion:</strong> {conclusion}
    </div>

    <h2>Forest Plot</h2>
    <img src="forest_plot.png" alt="Forest plot" class="forest-img" onerror="this.style.display='none'">

    <h2>Funnel Plot</h2>
    <img src="funnel_plot.png" alt="Funnel plot" class="forest-img" onerror="this.style.display='none'">

    <h2>Included Studies</h2>
    <table>
        <thead>
            <tr>
                <th>Study</th>
                <th>Statin</th>
                <th>Dose</th>
                <th>N</th>
                <th>Events (I)</th>
                <th>Events (C)</th>
                <th>Timepoint</th>
                <th>Risk of Bias</th>
            </tr>
        </thead>
        <tbody>{study_rows}
        </tbody>
    </table>

    {"<h2>Leave-One-Out Sensitivity Analysis</h2><table><thead><tr><th>Excluded Study</th><th>Pooled RR [95% CI]</th><th>I²</th></tr></thead><tbody>" + loo_rows + "</tbody></table>" if loo_rows else ""}

    {"<h2>Subgroup Analysis (by statin type)</h2><table><thead><tr><th>Subgroup</th><th>k</th><th>Pooled RR [95% CI]</th><th>I²</th></tr></thead><tbody>" + sub_rows + "</tbody></table>" if sub_rows else ""}

    {cost_html}

    <hr>
    <p class="meta">Generated by the Living Systematic Review Engine.
    Search: PubMed E-utilities | Screening: Claude Haiku (3-run majority vote) |
    Extraction: Claude Sonnet (2-pass with self-verification) |
    Synthesis: DerSimonian-Laird random-effects meta-analysis.</p>
</body>
</html>"""

    path = Path(save_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html)

    return html
