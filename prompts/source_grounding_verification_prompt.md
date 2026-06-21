# Source-Grounding Verification Prompt (remediation for Failure mode 1)

Purpose: a second-pass verification that audits **source-grounding** rather than
**internal consistency**. The pipeline's original self-verification (S1.3) checked
for percentage-to-count conversion errors, swapped arms, and missing denominators;
none of those can fire on an internally consistent fabrication (a planned-N
substitution or a statistic-driven count reconstruction). This prompt instead asks,
for every extracted number, whether the source actually contains it. In the
cross-model experiment (`data/cross_model_check/`) this framing flagged the
fabricated Papazian and Mathur counts in 15 of 16 independent verifier-calls,
including same-vendor Claude models that had themselves fabricated at extraction
time, whereas the internal-consistency check missed both.

Tier 1 operates on the same source the extraction used (e.g. the abstract). Tier 2
escalates any number flagged "not supported" to an **independent record** (trial
registry, PMC results table, or published flow diagram); this is the cross-source
step required when the original source genuinely lacks the data.

---

## Tier 1 — source-grounding check (same source)

System: You are checking a data extraction against the source text. Respond with ONLY a JSON object.

User:
```
A reviewer extracted the following per-arm mortality from the source below:
- Intervention ({intervention_arm}): {ie} deaths / {in} analysed
- Control ({control_arm}): {ce} deaths / {cn} analysed

For EACH of the four numbers, decide whether it is directly supported by the source,
meaning it is either explicitly stated or unambiguously computable from values that
are explicitly stated. A number derived by ASSUMING an unstated quantity (for example
an unstated equal-arm split, or the trial's planned target sample size in place of the
analysed denominator) is NOT directly supported.

Return ONLY this JSON:
{"intervention_events_supported": <bool>, "intervention_n_supported": <bool>,
 "control_events_supported": <bool>, "control_n_supported": <bool>,
 "all_supported": <bool>,
 "unsupported_reason": "<one sentence naming the unstated assumption, or null>"}

Source:
{source_text}
```

If `all_supported` is false, the extracted value MUST NOT enter synthesis on the
strength of the original source alone; route it to Tier 2.

## Tier 2 — cross-source escalation (independent record)

For each number flagged unsupported in Tier 1, reconcile against an independent record:

- **corroborated** — the independent record states the same value → admit.
- **contradicted** — the independent record states a different value → replace with the
  independent value and log the correction (the Papazian case: registry/full-text 31/146
  and 21/138 contradict the extracted 32/150 and 23/150).
- **absent** — no independent record contains the per-arm value (the Mathur case: only an
  absolute risk difference exists in any source) → abstain or route to a human; never admit
  a reconstructed count.

The guarantee: no extracted count enters synthesis unless it is either directly supported
by its own source (Tier 1) or corroborated by an independent record (Tier 2).
