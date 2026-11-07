# Final acceptance review, round 2: 07 statistics and 08 systems research — internal AI review

2026-11-07. Commit reviewed: `bf32a90` (branch `engineering/sit-production-platform`). HEAD moved to `7289240` while I worked (`c842b0f`, `d96fccb`, `7289240`: operating record and drill harness only); files are cited at `bf32a90`. Untracked files were not reviewed.

**Method.** Read only; no tests, no cluster. I read round 1, the commits `a867421..bf32a90`, the v0.3 sources, the generated macros and the result files, and recomputed with short in-process `python3` scripts (each under 0.6 s; the claims check 1.1 s): exact McNemar and one-sided Clopper-Pearson for the variant; the per-run bound (days × 54.75 / K) for all 14 rows of `v3_perrun.tex` from both guarantee `summary.json` files, and their rates against `chutes/test/calibration.csv`; `replay_check.json`; E1's figures from `detector.bundle` and `outputs-eval.ndjson`; the settings in one stratum's `windows.parquet`; one stratum's `episodes.csv` in both runs; `paired.csv` in all three readings; the drill summaries; three rows of the alerts table. I did not run `claims_v3 --check` because it rewrites `paper/v3/CLAIMS.md`; I ran its functions in memory: 538 uses, 0 undefined, 0 conflicts, output identical to the committed file.

## Role 07, probability and statistics: reject (on text, narrowly)

| Round-1 failure | Now | Evidence |
|---|---|---|
| Missing-TTFT conclusion beyond its design (conditions 2, 4) | Fixed | Detectors see measured TTFTs, truth counts missing as slow (`chutes.py:265-267`, `evaluate.py:283-284`; `test_a_truth_series_scores_the_decisions_and_does_not_steer_them`). `consistency.json`: the 20 stored settings decide identically; episodes equal the deadline reading's. 12 against 15 of 1,129, p = 0.70, bound 1.7 (recomputed). `07_results.tex:231-246` says what each reading changes and that +∞ was not run. The stated mechanism holds in the busiest stream: recall 16.8% on the 119 episodes whose onset matches a registered one, 2.9% on the 136 others. |
| Rows 1 and 3 overstated (condition 3) | Fixed | Row 1 now says "not in the abstract"; `tab:perrun` reproduces (replay exact). Row 3 matches the files. Rows 4 (`07_results.tex:31-32`) and 8 (`docs/platform/ALERTS.md:145-155`, tails recomputed) hold. |
| Claims trace overstated; "26 discordant"; appendix E (conditions 1, 2) | Fixed, one regression (N2) | `claims_v3.py:31` matches `\resp`; `REVISION.md:24-27`; `06_evidence.tex:122-123` (54, `test/equivalence.json`); `E_reproducibility.tex:55-58, 68-76`. No new result literals since `a867421`. |

**New defects**
- N1 (condition 2). `07_results.tex:237`: decisions equal "on all 1,480,320 TEST windows compared". The trace has 74,016 TEST windows (70,911 determined, line 203). 1,480,320 counts decisions: `windows.parquet` stores 4 of the 10 detectors × 5 rules at α = 0.05 (20 × 12,384 rows in the busiest stratum's file). The unit is wrong by a factor of 20, and the sentence implies every detector was compared.
- N2 (condition 1). Appendix E gives no command for the variant (`--chutes-missing labels`, `labels_check`) or the one-year guarantee run; the command it gives (`E_reproducibility.tex:59`) skips that trace by default (`guarantee.py:5-9`).
- N3 (condition 2, minor). "every analysed stratum" (`07_results.tex:378-379`): `tab:perrun` omits the coding agent's registered 60 s analysis, 9 of HP1's 17 strata (`make_tables_v2.py:1231-1232`).

**Conditions afresh.** 1 holds apart from N2; 2 fails (N1, N3); 3, 4 and 5 hold.

**Strongest remaining objection.** The variant shows that the deadline reading's deficit was an artifact, but both forecasters catch only 11% of its episodes early, so its 1.7-point bound is nearly mechanical and Section 7 gives no chance level for it. It says nothing new about whether the spread warns.

**What would change the verdict.** N1 and N3 corrected; the two commands in appendix E.

## Role 08, systems research (the paper): reject

| Round-1 failure | Now | Evidence |
|---|---|---|
| E1's SIT arm could not alarm; the appendix blamed the fault (condition 4) | Fixed by disclosure | `F_platform.tex:72-83`, `PROTOCOL_E1.md:190-199`, AUDIT_V3 I56 (rerun not done, stated). Recomputed: τ₀ = hi = 0.0235, 23 calibration windows, 217 evaluation windows, fall 16.3%, smallest gap 0.059, 0 alarms. |
| R1 and R3 rows; `REVISION.md:16` (condition 3) | Fixed | `00_abstract.tex:21-23`, `01_intro.tex:42-43`, `09_conclusion.tex:21-22`; R3 "partly done" (`REVIEW_BOARD.md:123`). That row understates: `paired.csv` already holds the busiest-stream comparison under both readings (spread-only against p95 threshold: deadline 27.5 vs 28.2%, labels 17.3 vs 15.3%), unreported. |
| Appendix E "(4) none" | Fixed | `E_reproducibility.tex`, item (4). |
| AI-use statement | Fixed on the four points | `ai_use.tex:1-18`, `01_intro.tex:5-9`. Residual: "under the authors' direction", while the record shows only the first author's direction and no contribution by the second (`CONTRIBUTION_RECORD.md:18-19, 28-31, 39`). |
| Drill sentence (condition 2) | Reversed | N4. |

R7 and R9 rows also checked true (`AUDIT_V3.md:119`; BENCHMARKS.md exists; I56 stated).

**New defects**
- N4 (major; conditions 5 and 2). `6dd2753` made appendix F count C5's reverted mitigation (`DRMitigationUndone` 1). `dea4ab0` then moved C5's record to `superseded/` "before its rerun" (its message; 19:37 UTC), and `bf32a90` regenerated the macros a minute later: `DRMitigationUndone` 1→0, `DRFalsePositives` 1→0, `DRPassed` 13→14 with C8 added (`git diff a97f9c8 bf32a90 -- paper/generated/numbers_v3.tex`). The false positive removed is the paper's own SIT early warning firing on an untouched stream (`superseded/fighting-controller-1811/summary.json`). `F_platform.tex:48-50` now reads "in 0 of them a second actor reverted it", and its list of findings (52-55) omits I53, I54, I55, I60 and that false positive. No rerun record exists at `bf32a90` or `7289240`.
- N5 (condition 2). Seven set-aside notes say the drill was run again (`results/drills/superseded/README.md:94, 111, 116, 122, 137, 141, 149`), as do AUDIT_V3 I53, I54 and I60; none has a record, and `OPERATING_RECORD.md:135` says C6, 3, C4 and C3 did not run. `F_platform.tex:56-57` says DRILLS.md "has the table"; it has none (`DRILLS.md:34-35`). `AUDIT_V3.md:173` and `OPERATING_RECORD.md:130` cite `results/drills/fighting-controller/`, which no longer exists.

**Conditions afresh.** 1 holds (the macros reproduce from committed files); 2 fails (N4, N5); 3 holds; 4 holds; 5 fails (N4).

**Strongest remaining objection.** N4. Round 1's drill fix was undone by setting aside the drill it described before any rerun existed, so the paper's drill figures show no false positive and no reverted mitigation.

**What would change the verdict.** Count C5 (and C3, C4) until rerun records exist, or have appendix F state how many runs were set aside without a counted rerun and what they found, the SIT false positive and I55 included; make the rerun claims true or withdraw them; correct the DRILLS.md sentence, the moved path and the AI-use residual.
