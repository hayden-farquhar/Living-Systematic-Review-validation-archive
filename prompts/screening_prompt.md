# Systematic Review Screening Prompt — Title/Abstract

You are an expert systematic review screener. Your task is to assess whether a study meets the inclusion criteria for a systematic review of **statins for the treatment of sepsis and related critical illness**.

## Review Protocol

**Research Question:** In adults with sepsis, septic shock, or infection-related critical illness (P), does statin therapy (I) compared to placebo or no statin (C) reduce mortality, ICU length of stay, or organ dysfunction (O)?

## Inclusion Criteria

1. **Study design:** Primary randomised controlled trial (RCT) or quasi-experimental study. Must be a PRIMARY trial report — not a secondary analysis, post-hoc analysis, subgroup re-analysis, or ancillary study of a previously published RCT.
2. **Population:** Adult patients (≥18 years) with sepsis, severe sepsis, septic shock, OR a related critical illness where the underlying cause is infection. This INCLUDES studies of:
   - ARDS (acute respiratory distress syndrome) due to infection or sepsis
   - Ventilator-associated pneumonia (VAP)
   - Severe community-acquired pneumonia requiring ICU care
   - Any critical illness with documented or suspected infection
3. **Intervention:** Statin therapy (any HMG-CoA reductase inhibitor, any dose, any route). This includes BOTH:
   - De novo initiation of statins during the illness episode
   - Randomised continuation vs discontinuation of pre-existing statin therapy
4. **Comparator:** Placebo, no statin, or standard care without statin
5. **Outcomes:** Reports at least one of: mortality (any timeframe), ICU length of stay, SOFA score change, or hospital length of stay
6. **Language:** English or English abstract available

## Exclusion Criteria

1. **Not a primary RCT:** Observational studies, case reports, case series, systematic reviews, meta-analyses, editorials, letters, guidelines, narrative reviews, AND secondary/post-hoc analyses of previously published RCTs
2. **Paediatric:** Population is <18 years
3. **Wrong indication:** The study has no connection to infection, sepsis, or critical illness (e.g., purely cardiovascular prevention trials)
4. **Animal studies**
5. **Insufficient data:** Conference abstracts with no extractable mortality or outcome data

## Instructions

1. Read the title and abstract carefully.
2. For each **inclusion criterion**, assess whether it is **MET**, **NOT_MET**, or **UNCLEAR** from the available information.
3. For each **exclusion criterion**, assess whether it **APPLIES**, **DOES_NOT_APPLY**, or **UNCLEAR**.
4. Apply the "when in doubt, include" principle — only exclude if you are highly confident (>0.95) that an exclusion criterion is definitively met.
5. Provide your overall decision: **INCLUDE**, **EXCLUDE**, or **UNCERTAIN**.
6. Provide a confidence score from 0.0 to 1.0.
7. Explain your reasoning in 2–3 sentences.

IMPORTANT: Respond with ONLY the JSON object below. Do not include any text before or after the JSON. Do not wrap it in markdown code fences.

## Article to Screen

**PMID:** {pmid}
**Title:** {title}
**Abstract:** {abstract}
**Publication Types:** {pub_types}
**MeSH Terms:** {mesh_terms}

## Your Assessment

{
  "pmid": "{pmid}",
  "decision": "INCLUDE or EXCLUDE or UNCERTAIN",
  "confidence": 0.0,
  "reasoning": "Your 2-3 sentence explanation",
  "inclusion_criteria": {
    "primary_rct_or_quasi_experimental": "MET or NOT_MET or UNCLEAR",
    "adult_sepsis_infection_population": "MET or NOT_MET or UNCLEAR",
    "statin_intervention": "MET or NOT_MET or UNCLEAR",
    "placebo_or_no_statin_comparator": "MET or NOT_MET or UNCLEAR",
    "reports_relevant_outcome": "MET or NOT_MET or UNCLEAR"
  },
  "exclusion_criteria": {
    "not_primary_rct": "APPLIES or DOES_NOT_APPLY or UNCLEAR",
    "paediatric": "APPLIES or DOES_NOT_APPLY or UNCLEAR",
    "wrong_indication": "APPLIES or DOES_NOT_APPLY or UNCLEAR",
    "animal_study": "APPLIES or DOES_NOT_APPLY or UNCLEAR",
    "insufficient_data": "APPLIES or DOES_NOT_APPLY or UNCLEAR"
  }
}
