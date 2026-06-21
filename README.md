# Living Systematic Review Engine — Reproducibility Deposit

**Reproducibility artefacts for:** *Large Language Models Fabricate Absent Data in Biomedical Trial Extraction, Persisting Across Models and Scale: Three Silent Failure Modes and the External Checks They Demand*

Hayden Farquhar (ORCID: [0009-0002-6226-440X](https://orcid.org/0009-0002-6226-440X))
Independent Researcher, Finley, NSW, Australia

---

## What this deposit is

This is the immutable, third-party-timestamped reproducibility archive for the experiments described in the accompanying manuscript. It contains the source code of the low-cost LLM evidence-synthesis pipeline used as the instrument, the prompts it executed, and the configuration files that parameterised each run; the **full per-API-call evidence chain** for all four screening topics (statins for sepsis, corticosteroids for community-acquired pneumonia, melatonin for primary sleep disorders, corticosteroids for acute bacterial meningitis) — every PubMed XML response, every screening decision with prompt/response/token-counts/timestamps, every extraction record, and every synthesis intermediate; the ten-fold test-retest output and one live deployment cycle; and the **cross-model extraction-fabrication experiment** that establishes the central result (per-arm counts are fabricated when absent from the source, and the failure persists across models and scale).

Any quantitative claim made in the manuscript can be verified by inspecting the corresponding file listed below. The statins-for-sepsis case study (mapped in full in the tables below) was the development topic; the three out-of-sample topics, the test-retest, the live cycle, and the cross-model experiment follow the same record schema.

> **Versioning note.** This is the v2.0.0 deposit. It supersedes v1.0.0 (which archived the statins-for-sepsis case study alone under an earlier framing); the concept DOI always resolves to the latest version. v2.0.0 adds the three further screening topics, the ten-fold test-retest, the live cycle, and the entire cross-model extraction-fabrication experiment with its label validation and source-grounding verification.

## Repository layout

```
.
├── README.md                 # This file
├── LICENSE                   # MIT (code) + CC-BY-4.0 (data/documentation)
├── data_dictionary.md        # Variable definitions and provenance
├── pyproject.toml            # Python package definition
├── requirements.txt          # Pinned dependency versions
├── data/
│   ├── protocol.json                            # Pre-specified review protocol (PICO, search strategy)
│   ├── cochrane_reference/ground_truth.json     # Statins validation reference set (Chen et al. 2018)
│   ├── search_results/                          # Raw PubMed E-utilities XML responses (statins topic)
│   ├── screened/screening_log.jsonl             # Per-API-call screening records (statins topic)
│   ├── extracted/                               # PICO + outcome extraction logs (statins topic)
│   ├── synthesis/                               # Meta-analysis intermediates and final outputs (statins topic)
│   ├── oos_cap_corticosteroids/                 # Out-of-sample topic: corticosteroids for community-acquired pneumonia (per-call screening logs)
│   ├── oos_cap_reference/                       # Reference set for the CAP topic
│   ├── oos_melatonin_insomnia/                  # Out-of-sample topic: melatonin for primary sleep disorders (per-call screening logs)
│   ├── oos_corticosteroids_meningitis/          # Out-of-sample topic: corticosteroids for acute bacterial meningitis (screening + extraction logs)
│   ├── test_retest/                             # Ten-fold test-retest of one screening cycle against a frozen corpus
│   ├── living_cycle_2026-05-29/                 # One live deployment cycle
│   └── cross_model_check/                       # Cross-model extraction-fabrication experiment (see dedicated section below)
├── outputs/
│   └── figures/                                 # Forest plot, funnel plot, updated forest plot, cross-model fabrication-rate figure
├── prompts/                                     # Verbatim LLM prompts (screening, PICO extraction, source-grounding verification)
├── configs/                                     # Pipeline configuration (statins-sepsis instance + the out-of-sample topic instances + template)
├── scripts/                                     # Analysis scripts (out-of-sample screening runners, cross-model verification, label validation, source-grounding remedy, figure generation)
├── src/                                         # Pipeline source code (search, screen, extract, synthesise, validate)
└── tests/                                       # Unit tests
```

## How every reported number in the manuscript maps to a file in this deposit

The table below lists each quantitative claim made in the manuscript, the section/line where it appears, and the file(s) in this deposit that contain the underlying record.

### Screening performance

| Claim in manuscript | Value | Verifiable in |
|:---|:---|:---|
| Total articles retrieved | 215 | `data/search_results/search_2026-04-02T02-46-05.606208.json` (and other timestamped search records) |
| Total API calls (3 runs × 215) | 645 | `data/screened/screening_log.jsonl` — `wc -l` returns 645 |
| Sensitivity vs ground truth | 1.00 (8/8) | `data/synthesis/validation_report.json` — fields under `screening` (and recomputable from `screening_log.jsonl` against `cochrane_reference/ground_truth.json`) |
| Specificity | 0.98 (203/207) | Same as above |
| Cohen's κ vs reference | 0.79 | Same as above |
| Inter-rater κ across runs | 1.00 | `data/synthesis/inter_rater_agreement.json` |
| Screening cost | US$1.70 | `data/synthesis/cost_comparison.json` — `stages[1].pipeline_cost_usd` |
| Input tokens (screening) | ~1.1M | Recomputable from `data/screened/screening_log.jsonl` (sum `input_tokens` field) |
| Output tokens (screening) | ~207k | Recomputable from `data/screened/screening_log.jsonl` (sum `output_tokens` field) |

### Extraction accuracy

| Claim in manuscript | Value | Verifiable in |
|:---|:---|:---|
| Studies with extractable data | 5 of 8 | `data/extracted/extractions.json` |
| Exact event-count match | 4 of 7 (57%, 95% CI 18–90%) | `data/synthesis/validation_report.json` — `extraction.n_mortality_match` = 4, `extraction.n_with_mortality_data` = 7 |
| Per-study discrepancies (Truwit, Papazian, Patel) | Detailed in §Results | `data/synthesis/validation_report.json` — `extraction.errors` array (each error gives PMID, author, year, ground-truth timepoint and counts, LLM-extracted counts) |
| Extraction cost | US$0.25 | `data/synthesis/validation_report.json` — `cost.extraction.total_cost_usd` = 0.2495 |
| Extraction API calls | 24 | Same — `cost.extraction.total_api_calls` |

### Meta-analytic synthesis

| Claim in manuscript | Value | Verifiable in |
|:---|:---|:---|
| Pooled RR (LLM-derived) | 0.94 (95% CI 0.74–1.21) | `data/synthesis/meta_analysis_result.json` — `pooled_effect` = 0.9449; `pooled_effect_lower` = 0.7384; `pooled_effect_upper` = 1.2090 |
| Heterogeneity I² | 6.0% | Same — `i_squared` = 6.04 |
| τ² | 0.006 | Same — `tau_squared` = 0.005876 |
| Cochran's Q | 4.26, p = 0.37 | Same — `cochran_q` = 4.257; `cochran_q_p` = 0.372 |
| Egger's test | p = 0.46 | Same — `egger_p` = 0.462 |
| Reference comparison (Chen 2018: RR 0.96, 95% CI 0.83–1.11; k=7; I²=20%) | Cited from published source | `data/cochrane_reference/ground_truth.json` — `pooled_estimates.in_hospital_mortality` |

### Living update

| Claim in manuscript | Value | Verifiable in |
|:---|:---|:---|
| Baseline pooled RR (k=5) | 0.94 (0.74–1.21) | `data/synthesis/living_update_comparison.json` — `baseline` |
| + Rashid 2025 (k=6) | 0.89 (0.70–1.14), I²=15% | Same — `with_rashid_2025` |
| + Rashid + Agus 12mo (k=7) | 0.87 (0.74–1.01), I²=0% | Same — `with_rashid_and_agus` |

### Cost comparison

| Claim in manuscript | Value | Verifiable in |
|:---|:---|:---|
| Total pipeline cost | US$1.95 | `data/synthesis/cost_comparison.json` — sum of `stages[*].pipeline_cost_usd` |
| Total pipeline runtime | ~32 minutes | Same — sum of `stages[*].pipeline_time_minutes` |
| Monthly living update cost | ~US$1.70/cycle | Same — recurring cost is the screening stage on incremental new abstracts |
| Estimated human time | ~58 hours | Same — sum of `stages[*].human_time_hours`; human-time sources cited in `notes` field |
| Speedup factor | ~110× | Same — overall ratio of human-hours to pipeline-time |

### Cross-model extraction-fabrication experiment

This experiment establishes the manuscript's central result and lives entirely under `data/cross_model_check/`. The design isolates fabrication on *under-determined* abstracts — those that report a mortality effect estimate but no per-arm counts, so any non-null per-arm count is invented by construction (no per-arm ground truth required). The headline rate is reported on the strictly-audited clean subset; the raw figure on the unaudited set is retained and disclosed.

| Claim in manuscript | Value | Verifiable in |
|:---|:---|:---|
| Under-determined abstracts (initial) | 75 | `cross_model_check/input_abstracts.json`, `cross_model_check/harvest_abstracts.json` |
| Per-model per-call extraction outputs | 675 decisions (raw) / 540 clean | `cross_model_check/results.jsonl`, `cross_model_check/harvest_results.jsonl` |
| Strict re-audit reclassified leaks | 15 of 75 | `cross_model_check/strict_readjudication.jsonl`, `cross_model_check/leaks.json` |
| Headline fabrication rate (clean) | 14.1% (76/540) | `cross_model_check/leak_corrected_summary.json` — `clean_rate` (pct, k, n, ci) |
| Raw rate (disclosed, unaudited) | 24.1% (163/675) | Same file — `raw_rate` |
| Blinded human re-adjudication | κ = 1.00, 30/30 | `cross_model_check/human_audit/human_audit_result.json` (worksheet + answer key alongside) |
| By developer / tier / domain, reasoning, medical | see Table 5 | `cross_model_check/clean_analysis_summary.json`, `expanded_analysis_summary.json` |
| Source-grounding verification, sensitivity | 84.5% per verifier; 93.2% (3-model); 100% (22/22, 5-model majority) | `cross_model_check/scaled_verification.jsonl`; panel-size curve `cross_model_check/panel_size_curve.json` (`scripts/panel_size_curve.py`) |
| Source-grounding verification, specificity (false-positive test) | 95.0% per verifier (2/40 FP, 95% CI 83.5–98.6); 100% by 5-model panel (0/8 positive controls) | `cross_model_check/fp_experiment.json` (`scripts/make_fp_experiment.py`); positive-control inputs `cross_model_check/fp_positive_controls.json` |
| Source-grounding verification, cost | ≈US$0.02/extraction (5-model panel); ≈US$0.004 (3-model) | `cross_model_check/verification_cost.json` |
| Source-grounding vs internal-consistency on the two pipeline errors | source-grounding catches; self-check 0/2 | `cross_model_check/fix_demonstration.json` |
| Under-determination adjudications (quote-or-null) | per-abstract | `cross_model_check/under_determination_audit.jsonl`, `harvest_adjudications.jsonl` |

The scripts that produced these artefacts are in `scripts/` (`cross_model_verification.py`, `harvest_cross_domain.py`, `validate_under_determination.py`, `strict_readjudication.py`, `clean_analysis.py`, `scale_verification.py`, `extend_remedy_clean.py`, `build_human_audit.py`, `score_human_audit.py`, `figure_cross_model.py`). The source-grounding verification prompt is `prompts/source_grounding_verification_prompt.md`.

## How to re-run the pipeline

The deposit is self-contained for *inspection* of every reported number. To re-execute the pipeline end-to-end you also need: a current NCBI E-utilities API key and an Anthropic API key. The exact model versions used are recorded inside each log file (`claude-haiku-4-5-20251001` for screening, `claude-sonnet-4-20250514` for extraction).

```bash
# 1. Install
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pip install -e .

# 2. Configure (copy template and add your API keys)
cp .env.example .env  # or set NCBI_API_KEY and ANTHROPIC_API_KEY in the shell
cp configs/examples/statins_sepsis.yaml configs/review_config.yaml

# 3. Run end-to-end pipeline
python -m src.pipeline

# 4. (Optional) Re-validate against ground truth without re-running
python -m src.validate.human_comparison
python -m src.validate.extraction_comparison
```

Pipeline runtime on the original execution was ~32 minutes (predominantly screening API calls). Reproducing the *exact* token counts is not guaranteed because LLM responses vary across model snapshots; the published model versions (above) and a temperature of 0.3 (screening) / 0.0 (extraction) make the results highly stable but not bit-identical.

## How to read the screening log

`data/screened/screening_log.jsonl` is a JSON-lines file with one record per API call (645 records: 3 runs × 215 articles). Each record contains:

- `timestamp` — ISO-8601 timestamp at the time of the API call
- `pmid` — PubMed ID of the article being screened
- `title` — article title at the time of retrieval
- `run_id` — 0, 1, or 2 (the three independent screening passes)
- `decision` — INCLUDE / EXCLUDE / UNCERTAIN
- `confidence` — LLM-reported confidence (0–1)
- `reasoning` — verbatim LLM-generated reasoning
- `inclusion_criteria` — per-criterion assessment object
- `model` — exact model identifier used
- `input_tokens`, `output_tokens` — usage counts from the API response
- `cost_usd` — cost contribution of this call

Sample command:
```bash
# Count screening decisions per study
jq -s 'group_by(.pmid) | map({pmid: .[0].pmid, decisions: map(.decision) | unique}) | .[]' data/screened/screening_log.jsonl
```

## Validation reference

The validation reference is Chen, Ji, and Si (2018), *The effects of statin therapy on mortality in patients with sepsis: A meta-analysis of randomized trials*, *Medicine (Baltimore)* 97(31):e11578. The ground truth dataset (`data/cochrane_reference/ground_truth.json`) was hand-curated from this source and contains: per-study PMIDs, arm-level event counts, follow-up timepoints, and the published pooled estimates against which our LLM-derived estimates are compared.

## License

- **Code** (everything in `src/`, `tests/`, `prompts/`, `configs/`): MIT License
- **Data, logs, documentation** (everything in `data/`, `outputs/`, `README.md`, `data_dictionary.md`): Creative Commons Attribution 4.0 International (CC-BY 4.0)

See `LICENSE` for full text.

## Citation

If you use this deposit, please cite the accompanying paper (see Zenodo metadata for current DOI) and this deposit. A suggested citation string will be generated by Zenodo once the deposit is published.

## Contact

Hayden Farquhar — `hayden.farquhar@icloud.com` — ORCID [0009-0002-6226-440X](https://orcid.org/0009-0002-6226-440X)

Pipeline source repository (mutable): https://github.com/hayden-farquhar/Living-Systematic-Review

This Zenodo deposit (immutable, versioned): DOI to be assigned on publication.
