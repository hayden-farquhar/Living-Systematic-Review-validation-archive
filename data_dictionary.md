# Data Dictionary

Definitions of every dataset and field in this deposit.

## `data/protocol.json`

The pre-specified review protocol (PROSPERO-style PICO, search strategy, eligibility criteria).

| Field | Type | Description |
|:---|:---|:---|
| `pico.population` | string | Adult patients with sepsis, septic shock, ARDS, ventilator-associated pneumonia, or infection-related critical illness |
| `pico.intervention` | string | Any statin therapy, any dose, oral or intravenous |
| `pico.comparator` | string | Placebo or no statin |
| `pico.outcomes` | array | Mortality (in-hospital, 28-day, 90-day), ICU length of stay, organ dysfunction |
| `inclusion_criteria` | array | Free-text criteria applied during screening |
| `exclusion_criteria` | array | Free-text criteria applied during screening |
| `search_strategy.databases` | array | Currently PubMed only |
| `search_strategy.query` | string | The Boolean query (MeSH + free-text) sent to NCBI E-utilities |
| `validation_design.reference` | string | Chen et al. 2018 meta-analysis (PMID and DOI) |

## `data/cochrane_reference/ground_truth.json`

The hand-curated validation reference set: nine RCTs from Chen et al. 2018, with per-arm event counts and the published pooled estimate.

| Field | Type | Description |
|:---|:---|:---|
| `source.citation` | string | Chen M, Ji M, Si X. *Medicine (Baltimore)*. 2018;97(31):e11578 |
| `source.doi` | string | 10.1097/MD.0000000000011578 |
| `studies[].pmid` | string | PubMed ID (8 of 9 studies have PMIDs; El Gendy 2014 does not and is excluded from PMID-based validation) |
| `studies[].first_author` | string | First author surname |
| `studies[].year` | integer | Publication year |
| `studies[].n_intervention` | integer | Sample size in the statin arm |
| `studies[].n_control` | integer | Sample size in the comparator arm |
| `studies[].events_intervention` | integer | Mortality events in the statin arm |
| `studies[].events_control` | integer | Mortality events in the comparator arm |
| `studies[].timepoint` | string | Follow-up timepoint for the mortality outcome (e.g. "hospital", "28-day", "90-day") |
| `pooled_estimates.in_hospital_mortality.rr` | float | 0.96 |
| `pooled_estimates.in_hospital_mortality.ci_lower` | float | 0.83 |
| `pooled_estimates.in_hospital_mortality.ci_upper` | float | 1.11 |
| `pooled_estimates.in_hospital_mortality.i2_pct` | float | 20 |
| `pooled_estimates.in_hospital_mortality.k` | integer | 7 |

## `data/search_results/*.xml`

Raw responses from the NCBI E-utilities API (`esearch` and `efetch`). Filenames encode the query batch and ISO-8601 retrieval timestamp. Multiple files exist per PMID range because the pipeline retried failed batches.

| Filename pattern | Contents |
|:---|:---|
| `search_<timestamp>.json` | Output of `esearch.fcgi` — list of PMIDs matching the search query |
| `fetch_<pmid-range>_<timestamp>.xml` | Output of `efetch.fcgi` — full PubMed records (title, abstract, MeSH, etc.) for a range of PMIDs |
| `pmc_<pmcid>_<timestamp>.xml` | Output of `efetch.fcgi` against PMC — full text of open-access articles |

## `data/screened/screening_log.jsonl`

One JSON record per API call. The full screening pass for this run was 3 runs × 215 articles = 645 calls.

| Field | Type | Description |
|:---|:---|:---|
| `timestamp` | string (ISO-8601) | Time of API call |
| `pmid` | string | PubMed ID of the article being screened |
| `title` | string | Article title at retrieval time |
| `run_id` | integer (0/1/2) | The three independent screening passes |
| `decision` | string | INCLUDE / EXCLUDE / UNCERTAIN |
| `confidence` | float (0–1) | LLM-reported confidence |
| `reasoning` | string | Verbatim LLM reasoning |
| `inclusion_criteria` | object | Per-criterion assessment object (PRISMA-compatible) |
| `model` | string | Exact model identifier (e.g. `claude-haiku-4-5-20251001`) |
| `temperature` | float | Sampling temperature used (0.3 in this run) |
| `input_tokens` | integer | Token count of the prompt sent to the model |
| `output_tokens` | integer | Token count of the model's response |
| `cost_usd` | float | Cost contribution of this call (based on Anthropic's published rates at run time) |

## `data/extracted/`

| File | Contents |
|:---|:---|
| `extraction_log.jsonl` | One record per API call during the PICO + outcome extraction stage |
| `extractions.json` | Final structured extraction output, one record per included study, containing population, intervention, comparator, outcome events, timepoint, and risk-of-bias judgments |

## `data/synthesis/`

| File | Contents |
|:---|:---|
| `meta_analysis_result.json` | DerSimonian–Laird random-effects pooled estimate, per-study weights, heterogeneity statistics |
| `cost_comparison.json` | Stage-by-stage cost and time comparison between manual and automated workflows |
| `validation_report.json` | Screening and extraction validation outcomes against ground truth, including per-study discrepancies |
| `inter_rater_agreement.json` | Pairwise Cohen's κ across the three screening runs |
| `living_update_comparison.json` | Baseline pooled RR and updated estimates after incorporating post-2018 studies (Rashid 2025, Agus 2017) |
| `complete_results.json` | All result metrics in a single composite file (superset of the others) |
| `living_report.html` | Human-readable HTML report of the full meta-analysis |

## `outputs/figures/`

| File | Description | Generated by |
|:---|:---|:---|
| `forest_plot.png` | Forest plot of the baseline meta-analysis (k=5) | `src/synthesise/forest_plot.py` |
| `funnel_plot.png` | Funnel plot for publication-bias assessment | `src/synthesise/forest_plot.py` |
| `forest_plot_updated.png` | Forest plot after incorporating Rashid 2025 (k=6) | `src/synthesise/forest_plot.py` |

## `prompts/`

Verbatim Markdown templates of the LLM prompts used at each pipeline stage.

| File | Stage |
|:---|:---|
| `screening_prompt.md` | Title/abstract screening (Claude Haiku, temperature 0.3, 3 runs majority vote) |
| `pico_extraction_prompt.md` | PICO + outcome extraction (Claude Sonnet, temperature 0.0, two-pass with self-verification) |
| `quality_assessment_prompt.md` | Cochrane Risk of Bias 2 assessment per included study |

## `configs/`

| File | Description |
|:---|:---|
| `review_config.template.yaml` | Blank template for adapting the pipeline to a new clinical topic |
| `examples/statins_sepsis.yaml` | Concrete configuration used for the statins-in-sepsis validation run reported in the manuscript |
