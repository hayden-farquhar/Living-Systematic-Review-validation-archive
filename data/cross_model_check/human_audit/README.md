# Human re-adjudication of the under-determination labels

**Why:** the 14.1% fabrication rate is computed only on abstracts with no per-arm death counts. Those labels were assigned and cross-checked by models. This blinded worksheet lets a human (you) independently re-adjudicate a 30-item subsample (all 15 strict-audit 'leaks' + 15 clean, interleaved) so the validation becomes human-anchored.

**How:**
1. Open `worksheet.md`. For each of the 30 items, read the abstract and answer the single Y/N question. Do NOT open `_answer_key.json` and do NOT look the papers up.
2. Copy `answers_template.csv` to `answers.csv` and fill the `answer` column with Y or N.
3. Run `python3 scripts/score_human_audit.py`. It compares your answers to the model labels, reports % agreement and Cohen's kappa, and lists every disagreement (with the abstract) for you to resolve.

**Then:** if agreement is high, the clean-rate labels are human-validated and the manuscript's validation subsection can cite the kappa. If you overturn any labels, re-run `clean_analysis.py` after editing `leaks.json` and the headline rate updates.
