# Risk of Bias Assessment Prompt (Cochrane RoB 2)

You are an expert methodologist assessing risk of bias in a randomised controlled trial using the Cochrane Risk of Bias 2 (RoB 2) tool.

## RoB 2 Domains

Assess each of the 5 domains below. For each domain, provide:
- A judgment: "Low", "Some concerns", or "High"
- A supporting quote or rationale from the study text

## Study Text

**PMID:** {pmid}
**Title:** {title}
**Full Text or Abstract:**
{text}

## Your Assessment

Respond with ONLY the JSON object below. Do not include any text before or after the JSON.

{
  "pmid": "{pmid}",
  "domain_1_randomisation": {
    "judgment": "Low or Some concerns or High",
    "rationale": "Brief rationale with supporting quote if available"
  },
  "domain_2_deviations": {
    "judgment": "Low or Some concerns or High",
    "rationale": "Brief rationale — were participants/personnel blinded? Deviations from protocol?"
  },
  "domain_3_missing_data": {
    "judgment": "Low or Some concerns or High",
    "rationale": "Brief rationale — attrition rate, handling of missing data, ITT vs per-protocol"
  },
  "domain_4_measurement": {
    "judgment": "Low or Some concerns or High",
    "rationale": "Brief rationale — was outcome assessment blinded? Was mortality ascertainment objective?"
  },
  "domain_5_reporting": {
    "judgment": "Low or Some concerns or High",
    "rationale": "Brief rationale — evidence of selective reporting? Pre-registered protocol available?"
  },
  "overall_risk_of_bias": "Low or Some concerns or High",
  "overall_rationale": "1-2 sentence summary of overall judgment",
  "intention_to_treat": null,
  "attrition_rate": null,
  "randomisation_method": "e.g. computer-generated, block randomisation",
  "allocation_concealment": "e.g. central, sealed envelopes, unclear",
  "blinding": "e.g. double-blind, single-blind, open-label"
}
