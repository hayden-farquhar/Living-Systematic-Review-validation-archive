# Living Systematic Review Engine — Reproducibility Deposit

**Validation artefacts for:** *A Living Systematic Review Engine: LLM-Automated Evidence Surveillance Validated Against a Published Meta-Analysis of Statins for Sepsis*

Hayden Farquhar (ORCID: [0009-0002-6226-440X](https://orcid.org/0009-0002-6226-440X))
Independent Researcher, Finley, NSW, Australia

---

## What this deposit is

This is the immutable, third-party-timestamped reproducibility archive for the validation experiments described in the accompanying manuscript. It contains the source code of the LLM-automated systematic review pipeline, the prompts it executed, the configuration files that parameterised the run, and — most importantly — the **full evidence chain**: every PubMed XML response retrieved, every screening decision made (with prompt, response, token counts, and timestamps), every extraction record, every synthesis intermediate, and the ground truth dataset used for validation.

Any quantitative claim made in the manuscript can be verified by inspecting the corresponding file listed below.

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
│   ├── cochrane_reference/ground_truth.json     # Validation reference set (Chen et al. 2018)
│   ├── search_results/                          # 52 raw PubMed E-utilities XML responses
│   ├── screened/screening_log.jsonl             # 645 per-API-call screening records
│   ├── extracted/                               # PICO + outcome extraction logs
│   └── synthesis/                               # Meta-analysis intermediates and final outputs
├── outputs/
│   └── figures/                                 # Forest plot, funnel plot, updated forest plot
├── prompts/                                     # Verbatim LLM prompts used in the run
├── configs/                                     # Pipeline configuration (statins-sepsis instance + template)
├── src/                                         # Pipeline source code (search, screen, extract, synthesise, validate)
└── tests/                                       # Unit tests (31 passing as of deposit date)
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
