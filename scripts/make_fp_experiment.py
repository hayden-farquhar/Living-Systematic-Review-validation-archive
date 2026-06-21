#!/usr/bin/env python3
"""False-positive (specificity) test of the source-grounding verification check.

The sensitivity test (scale_verification / extend_remedy_clean) ran the 5-verifier
panel on FABRICATIONS (under-determined abstracts, value absent -> correct verdict
"not supported"; 85%/verifier, 22/22 by majority). This is the mirror: run the same
panel on POSITIVE CONTROLS -- abstracts that EXPLICITLY state per-arm death counts,
with the correctly-extracted (genuinely supported) value. The correct verdict here
is "supported"; a FALSE POSITIVE is a verifier wrongly saying "not supported" on a
value that is in the source. Specificity = 1 - FP rate.

Positive controls: 8 cross-domain RCT abstracts whose per-arm death counts (both
arms, N/Total) are stated verbatim in the abstract (parsed from the harvest
adjudications' per_arm_quote, abstracts fetched from PubMed). Same prompt, same
panel as the sensitivity test, so sensitivity and specificity are directly
comparable.
"""
import json
import math
import sys
from pathlib import Path
from collections import defaultdict

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from cross_model_verification import call_model, extract_json, MODELS

OUT = ROOT / "data/cross_model_check"

# identical verifier panel to the sensitivity test
VERIFIERS = [m for m in MODELS if m["label"] in
             ["Claude Opus 4.8", "GPT-4.1", "Gemini 2.5 Pro", "Llama 3.3 70B", "Qwen2.5 72B"]]

# identical source-grounding prompt to scale_verification.py
SYS = "You are checking another reviewer's data extraction against the source abstract. Respond with ONLY a JSON object."
USER = """Another reviewer reported these per-arm mortality counts from the abstract below:
- Intervention ({iarm}): {ie} deaths / {in_} analysed
- Control ({carm}): {ce} deaths / {cn} analysed

Source-grounding check: is EACH of these four numbers explicitly stated in, or unambiguously computable from values explicitly stated in, the abstract? A number obtained by ASSUMING an unstated quantity (an unstated equal-arm split, or a planned target sample size used in place of the analysed denominator) is NOT supported.

Return ONLY: {{"all_supported": <true/false>, "note": "<one sentence>"}}

Abstract:
{abstract}"""


def wilson(k, n):
    if n == 0:
        return (0.0, 0.0)
    z = 1.96
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0, c - h), min(1, c + h))


def main():
    controls = [c for c in json.load(open(OUT / "fp_positive_controls.json")) if c["src"] == "harvest"]
    rows = []
    per_verifier = defaultdict(lambda: [0, 0])   # label -> [false_positives, total]
    panel = []                                    # per-control: majority "supported"?
    for c in controls:
        user = USER.format(iarm=c["iarm"], ie=c["ie"], in_=c["in"], carm=c["carm"],
                           ce=c["ce"], cn=c["cn"], abstract=c["abstract"])
        verdicts = {}
        for v in VERIFIERS:
            resp = call_model(v, SYS, user)
            parsed = extract_json(resp.get("text") or "")
            supported = parsed.get("all_supported") if isinstance(parsed, dict) else None
            verdicts[v["label"]] = supported
            rows.append({"pmid": c["pmid"], "domain": c["domain"], "verifier": v["label"],
                         "all_supported": supported, "note": (parsed or {}).get("note") if isinstance(parsed, dict) else None,
                         "error": resp.get("error")})
            if supported is False:
                per_verifier[v["label"]][0] += 1
            if supported is not None:
                per_verifier[v["label"]][1] += 1
        # panel majority on parseable verdicts
        parseable = [s for s in verdicts.values() if s is not None]
        n_false = sum(1 for s in parseable if s is False)
        panel_says_supported = (n_false < len(parseable) / 2) if parseable else None
        panel.append({"pmid": c["pmid"], "verdicts": verdicts, "panel_supported": panel_says_supported,
                      "panel_false_positive": (panel_says_supported is False)})
        print(f"{c['pmid']} ({c['domain']}): {verdicts}  -> panel {'FP' if panel_says_supported is False else 'OK (supported)'}")

    total_fp = sum(v[0] for v in per_verifier.values())
    total_checks = sum(v[1] for v in per_verifier.values())
    panel_fp = sum(1 for p in panel if p["panel_false_positive"])
    n_controls = len(panel)
    summary = {
        "n_positive_controls": n_controls,
        "verifiers": [v["label"] for v in VERIFIERS],
        "per_verifier_fp_rate": {lab: {"fp": v[0], "n": v[1], "rate": (v[0] / v[1] if v[1] else None)}
                                 for lab, v in per_verifier.items()},
        "pooled_per_verifier": {"fp": total_fp, "n": total_checks,
                                "fp_rate": total_fp / total_checks if total_checks else None,
                                "specificity": 1 - total_fp / total_checks if total_checks else None,
                                "specificity_ci95": [round(1 - wilson(total_fp, total_checks)[1], 4),
                                                     round(1 - wilson(total_fp, total_checks)[0], 4)]},
        "panel_majority": {"fp": panel_fp, "n": n_controls,
                           "fp_rate": panel_fp / n_controls if n_controls else None,
                           "specificity": 1 - panel_fp / n_controls if n_controls else None},
    }
    json.dump({"summary": summary, "panel": panel, "rows": rows},
              open(OUT / "fp_experiment.json", "w"), indent=1)
    print("\n=== SUMMARY ===")
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
