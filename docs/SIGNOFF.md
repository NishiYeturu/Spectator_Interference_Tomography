# Author sign-off record

To be completed by the authors themselves. The AI system that prepared this file has filled in
only the left-hand columns (what to check and where). **It has signed nothing and must not**: a
row is complete only when an author has done the check, written the result in their own words
and initialled it. Leave a row blank rather than tick it unchecked. Keep this file with the
submission records; it is not part of the anonymous submission.

## Part A. Authorship (TMLR editorial policies)

Each author confirms all three criteria, in their own words, with a one-line description of what
they did. If an author cannot, the author list changes before submission.

| Criterion | Ayaan Khan | Sreenishanth Yeturu |
|---|---|---|
| A substantial intellectual contribution to the work (say which) | | |
| Contributed to drafting or revising the submission (say which sections) | | |
| Takes full responsibility for all content | | |
| Has read `docs/CONTRIBUTION_RECORD.md` and corrected anything wrong in it | | |

## Part B. Claims against evidence

For each claim: read the cited evidence, rerun the command where one is given, and record
"confirmed", "corrected (how)" or "withdrawn".

| # | Claim in the paper | Where to check | Command | Result and initials |
|---|---|---|---|---|
| B1 | No source detected a gain from the spread (abstract, introduction, Table 3) | `results/*/equivalence.json`; Table 3 | `python -m experiments.make_tables_v2` | |
| B2 | One-year trace: 26 vs 28 of 982 episodes; a 10-point gain excluded per episode (3.7) | `results/production/chutes/test/equivalence.json` | `python -m experiments.production.analyze results/production/chutes/test` | |
| B3 | One-year trace, days as units: bound 9.6 < 10 (HP4-3) | `results/production/chutes/test/day_level.json`; `docs/PROTOCOL_P4.md` section 3 | `python -m experiments.production.day_level results/production/chutes/test` | |
| B4 | Study P4 was registered before its TEST latencies were read (17:03:19 UTC; first read 17:03:30) | `git log` of `docs/PROTOCOL_P4.md`; `results/production/chutes/TEST_READ.txt`; deviation D1 | `git log --format='%h %ci' -- docs/PROTOCOL_P4.md` | |
| B5 | Static p95 threshold beat both forecasters on the one-year trace | `results/production/chutes/test/paired.csv` | as B2 | |
| B6 | Tracking held HP1/HP4-1 where stated; fixed thresholds failed in both directions | `calibration.csv` of each source; Section 7.4 | as B1 | |
| B7 | Campaign B results and the mechanism statement (proportional slowdown, queue overload) | `results/testbed-b/`; Section 6 | `python -m experiments.reverify.rerun campaign-b` | |
| B8 | FreeInference, BurstGPT and coding-agent results and their dependence qualifications | `results/production/{freeinference,burstgpt,ghcp}/test/`; `results/dependence/` | `python -m experiments.reverify.rerun freeinference` (etc.) | |
| B9 | Post-hoc checks are labelled post hoc everywhere (matched rates, crossing order, dependence) | Sections 7-8; `docs/STATS_VERIFICATION.md` section 6 | -- | |
| B10 | The one-year trace is described correctly (released, CC BY 4.0, normalized time, TTFT point undocumented) | Hugging Face dataset card; `docs/DATASETS.md` | -- | |

## Part C. Mathematics (a person with a background in probability)

| Statement | Where | Checked by, result |
|---|---|---|
| Lemma 1, Theorem 1 and Theorem 1' | `docs/PROOFS_V2.md` sections 2-3; paper appendix A | |
| Propositions 2-6 (delays, tightness, blocks, speed) | `docs/PROOFS_V2.md` sections 4-6 | |
| Proposition 7, the two-factor counterexample, Proposition 8 | `docs/PROOFS_V2.md` section 9 | |
| The day-level bound's validity (Ville; final-time form by AM-GM) | `docs/MATH_REPORT.md` result A | |

## Part D. Statistics (a statistician)

| Item | Where | Checked by, result |
|---|---|---|
| The registered analyses and the wording "a 10-point gain is excluded under ..." | Paper sections 6-7 | |
| HP4-3's estimand and whether 9.6 vs 10 is a conclusion or borderline | `docs/STATS_VERIFICATION.md` section 6 | |
| Dependence bounds and the coverage simulations | `docs/STATS_VERIFICATION.md` sections 2 and 6.2 | |
| Multiplicity families | `docs/STATS_VERIFICATION.md` section 6.4 | |

## Part E. Code and reproduction

| Item | Where | Checked by, result |
|---|---|---|
| An author can explain the code paths every result depends on | `docs/AUTHOR_CHECKLIST.md` section 3 | |
| Full verification on an author's own machine | `python scripts/verify_all.py`; `docs/AUTHOR_CHECKLIST.md` section 4 | |

## Part F. Final approvals

| Approval | Ayaan Khan (date) | Sreenishanth Yeturu (date) |
|---|---|---|
| I have read the whole manuscript and stand behind every claim in it | | |
| The "Use of AI Tools" section and the first-page footnote are accurate | | |
| Submit to TMLR | | |
