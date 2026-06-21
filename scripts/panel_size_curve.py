#!/usr/bin/env python3
"""Panel-size sensitivity curve for source-grounding verification.

For each clean fabrication we have 5 independent verifier verdicts
(flagged_unsupported) in scaled_verification.jsonl. This computes the catch rate
of a size-k verifier panel (majority vote) for k = 1..5, averaged over all
size-k subsets of the 5 verifiers and over all fabrications. Writes
panel_size_curve.json. No API calls (re-uses the stored verdicts)."""
import json
import statistics
from itertools import combinations
from collections import defaultdict
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "data/cross_model_check"


def main():
    rows = [json.loads(l) for l in open(OUT / "scaled_verification.jsonl")]
    leaks = set(json.load(open(OUT / "leaks.json"))["leaks"])
    byaid = defaultdict(dict)
    for r in rows:
        if r.get("flagged_unsupported") is not None:
            byaid[r["aid"]][r["verifier"]] = bool(r["flagged_unsupported"])
    clean = {a: v for a, v in byaid.items() if a not in leaks and len(v) == 5}

    def caught(flags, k):
        subs = list(combinations(flags, k))
        maj = k // 2 + 1
        return sum(1 for s in subs if sum(s) >= maj) / len(subs)

    curve = {str(k): round(statistics.mean(caught(list(v.values()), k) for v in clean.values()), 4)
             for k in (1, 2, 3, 4, 5)}
    panel5_caught = sum(1 for v in clean.values() if sum(v.values()) >= 3)
    out = {"n_clean": len(clean), "curve": curve,
           "per_check_sensitivity": curve["1"], "panel5_majority_caught": panel5_caught}
    json.dump(out, open(OUT / "panel_size_curve.json", "w"), indent=1)
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
