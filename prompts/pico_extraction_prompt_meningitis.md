# PICO and Effect Size Extraction Prompt

You are an expert data extractor for systematic reviews. Extract structured PICO elements and effect sizes from the following randomised trial of adjuvant corticosteroid therapy for acute bacterial meningitis.

## CRITICAL RULES

1. **Mortality fields must be INTEGER EVENT COUNTS, never percentages.** If the text reports "mortality was 22%" in a group of 259 patients, you must calculate and report 57 (= round(0.22 × 259)), not 22.
2. **You MUST provide arm-level sample sizes** (mortality_intervention_n and mortality_control_n). If total N is given and randomisation is 1:1, split accordingly.
3. **Preferred mortality timepoint hierarchy:** in-hospital / case-fatality during admission > end-of-treatment > 6-week > 6-month / long-term follow-up. Use the first available timepoint in this hierarchy.
4. **Extract only from the specific study identified below.** If the text describes multiple studies (e.g., a meta-analysis), extract NOTHING — return null for all clinical fields and note this in extraction_notes.
5. If a value is not explicitly stated and cannot be reliably calculated, use null. Do not guess.

## Article Metadata (from PubMed — use these for identification fields)

- **PMID:** {pmid}
- **First Author:** {first_author}
- **Year:** {year}
- **Journal:** {journal}
- **Title:** {title}

## Study Text (abstract or full text)

{text}

## Your Extraction

Respond with ONLY the JSON object below. Do not include any text before or after the JSON.

{
  "pmid": "{pmid}",
  "first_author": "{first_author}",
  "year": {year},
  "journal": "{journal}",

  "population_description": "Brief description of enrolled population (age group, organism if specified, setting)",
  "sample_size": null,
  "sample_size_intervention": null,
  "sample_size_control": null,
  "sepsis_definition": "Diagnostic criteria for bacterial meningitis used (e.g. CSF culture-positive, clinical + CSF pleocytosis)",
  "icu_setting": null,
  "mean_age": null,
  "percent_male": null,

  "statin_type": "The corticosteroid used (e.g. dexamethasone, hydrocortisone, prednisolone)",
  "statin_dose": "e.g. 0.15 mg/kg q6h",
  "statin_route": "e.g. intravenous, oral",
  "treatment_duration": "e.g. 4 days",
  "timing": "e.g. before or with first antibiotic dose",

  "comparator": "e.g. placebo, no corticosteroid",

  "mortality_timepoint": "e.g. in-hospital, end-of-treatment, 6-week, 6-month",
  "mortality_intervention": null,
  "mortality_intervention_n": null,
  "mortality_control": null,
  "mortality_control_n": null,
  "mortality_notes": "How mortality values were derived — e.g. 'directly reported as event counts', 'calculated from 22% × 259 = 57', 'read from survival data'",

  "icu_los_intervention": null,
  "icu_los_control": null,
  "icu_los_measure": "e.g. mean±SD, median(IQR)",

  "hospital_los_intervention": null,
  "hospital_los_control": null,
  "hospital_los_measure": null,

  "extraction_confidence": 0.0,
  "extraction_notes": "Any caveats — ambiguous values, multiple timepoints, factorial design, text appears to be wrong article, etc."
}
