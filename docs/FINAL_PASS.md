# Final pass, 2026-11-06: what was done, what was not, and a scorecard

The final directive asked for GitHub verification, a new independent test, statistical,
mathematical and engineering work, manuscript improvements, a TMLR policy check, an honest
contribution record, adversarial reviews, a verification matrix and ten deliverables. This file
indexes them. All of it was done by an AI system (Claude) under the first author's direction; none
of it has been checked by a person yet.

## The ten deliverables

| # | Deliverable | Where |
|---|---|---|
| 1 | Manuscript | `paper/v2/` (anonymous build `paper/build/sit-v2-tmlr.pdf`, named preprint `paper/build/sit-v2-preprint.pdf`) |
| 2 | Repository | PR #11 (`v2/audit` into `main`), commits of 2026-11-06 from `e4c28b0` on |
| 3 | Experimental package | Study P4: `docs/PROTOCOL_P4.md`; code `experiments/production/chutes*.py`, `day_level*.py`; results `results/production/chutes/` (registration record, pre-registration probes, TEST results, sensitivity analyses, post-hoc checks) |
| 4 | Statistical report | `docs/STATS_VERIFICATION.md` section 6 |
| 5 | Mathematical report | `docs/MATH_REPORT.md` |
| 6 | Engineering benchmarks | `docs/ENGINEERING_REPORT.md`; `results/bench/e2e_chutes.json` |
| 7 | TMLR readiness report | `docs/TMLR_READINESS.md` |
| 8 | GitHub contribution report | `docs/GITHUB_CONTRIBUTIONS.md` |
| 9 | Scientific contribution record | `docs/CONTRIBUTION_RECORD.md`; sign-off structure `docs/SIGNOFF.md` |
| 10 | Scorecard | Below |

Reviews: three AI review passes covering six perspectives (statistics, experimental design,
mathematics, code and systems, a TMLR referee, a practitioner), recorded in `docs/REVIEW_V2.md`;
they are AI reviews, not peer review.

## What the new study found

Study P4, registered before its held-out days were read, tested the question on a public year of a
serverless serving platform (6.1 billion requests; six streams; 43 TEST days). Adding the spread
to a level forecaster brought no gain (26 vs 28 of 982 eligible episodes); a 10-point gain is
excluded per episode (3.7 points, little changed by clustering) and, under exchangeable days,
narrowly per day (9.6; 10.6 under one sensitivity analysis). The reviews then showed what limits
this: both forecasters were at chance level on the streams holding most episodes, the TEST period
lost up to 57% of a stream's latency records, and window sizes were smaller than first reported.
In the busiest stream, the only one with windows mostly over a thousand requests, a detector on the
spread alone caught 42.8% of episodes early, about twice chance and on a par with the p95
threshold (exploratory). The paper now says that adding the spread to a level forecaster did not
help and that whether the spread itself warns earlier remains open.

## Verification

- Re-runs from raw data, now including Study P4 from its extract: in the authoring environment all
  five sources byte-identical and every reported number reproduced; with the newest libraries every
  decision and reported number reproduced (`results/reverify/`).
- Full verification matrix (`python scripts/verify_all.py` at `6a553ef`, `docs/logs/`): 45 checks
  passed, `citations-resolve` unavailable (no network), and `anonymity-scan` failed: the new
  author-facing reports put the account's numeric id and the repository's old name into the
  anonymous supplement. They are now left out of it, and the four supplement checks, re-run at
  `8bbe576`, passed (`docs/TEST_REPORT.md`).
- **GitHub Actions did not run** on any push after `e4c28b0` (the registration commit, which passed):
  every job was refused with "The job was not started because recent account payments have failed
  or your spending limit needs to be increased". That is an account setting, not a test failure;
  the owner can fix it under Billing and plans, after which the next push or a re-run of the
  workflows runs CI. The local matrix above stands in for it meanwhile.

## Not done, and why

- **GPU validation.** No GPU in this environment; the link to the first author's computer was
  present but its device was not connected; no spending was authorized, and the environment's
  cloud credentials were not used. The pilot protocol stays a draft (`docs/PROTOCOL_GPU_PILOT.md`).
- **A further testbed campaign** targeting the slow-class mechanism was considered and not run. It
  needed five to six hours of exclusive use of this two-vCPU host, which P4, its sensitivity
  analyses and the verification needed, and the testbed's window sizes (about 90 requests per 15 s
  window) are ones in which the finite-window analysis predicts no lead. This is a decision, not a
  deferred plan.
- **Checks that need a network or a person**: `citations-resolve`; human verification; the
  authors' sign-off; merging; submission.

## Scorecard (0-10)

Written by the AI system about its own work, so it deserves suspicion; every score cites its
evidence. It is not a prediction of a reviewer's or editor's decision.

| Dimension | Score | Evidence |
|---|---|---|
| Question and framing | 8 | A precise question under operator constraints; the abstract now states plainly what is and is not answered |
| Evidence base | 7 | A testbed and four production traces, one of 43 days and 982 episodes; no GPU; the largest test compares chance-level forecasters and has a large data shift |
| Statistical rigor and candour | 8 | Registration before held-out reads, deviations D1-D3 logged, dependence and day-level analyses, a multiplicity audit and power table; many post-hoc analyses, clearly labelled; a borderline day-level result |
| Reproducibility and engineering | 9 | Every number generated from committed results; re-runs from raw data in two software environments (now five sources); CI; benchmarks on production data |
| Theory | 6 | Correct and checked by tests, but modest and building on known results; nothing new claimed this pass |
| Significance and novelty | 5 | A careful, registered, mostly negative result plus a practical recommendation (a tracked threshold on the window p95); one exploratory positive hint |
| Presentation | 7 | Readable title, abstract, primary table and real-data figures; still 45 pages and dense |
| Publication governance | 4 | AI provenance against TMLR's expectation that ideas, claims and results are human-sourced; the second author's contribution is not in the record; registration evidence is self-hosted |

**Overall: 7 out of 10 as a research artifact, and not ready to submit** until the authors complete
`docs/SIGNOFF.md` and `docs/AUTHOR_CHECKLIST.md`. This is lower than the external review's 8.5:
the final pass found, and the paper now discloses, that its newest and largest study is weaker
than first written.
