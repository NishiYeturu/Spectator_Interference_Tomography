# Final acceptance review: 07 statistics and 08 systems research — internal AI review

2026-11-07. Commit reviewed: `a867421` (branch `engineering/sit-production-platform`); the untracked `docs/FINAL_REPORT_V3.md` and `results/drills/alert-storm/` were not reviewed. Read only; no tests run; committed JSON, CSV, Parquet and NDJSON parsed with small scripts.

**Traced and matching (condition 1).** The CUMD macros match `results/production/chutes/test-missing-deadline/{equivalence,day_level}.json` and the windows files. I recomputed the breach shares (19,367/70,911 = 27.3%; 33,837/71,026 = 47.6%), Clopper-Pearson 2.87 and McNemar 0.0076. Also traced: the abstract's literals to `v2_power.tex`, `v2_matched_fa.tex` and `v2_spread_static.tex`; "23 to 48%" to `results/dependence/coverage.csv` (22.7-48.4%); 44 points to `results/production/guarantee/summary.json`; 0.88 to `day_level_design.csv`. The ALERTS.md table matches an exact recomputation. E1's macros match `report.json`, `check-k4-rate0.8.json` and `outputs-eval.ndjson`. P4's registration is `e4c28b0` at 17:03:19 UTC, with TEST read at 17:03:30.

## Role 07, probability and statistics: reject

**Failed conditions**

1. *Conditions 2 and 4: the missing-TTFT conclusion goes further than its design.* `07_results.tex:231-232` says "the absence of a gain does not depend on how a missing first token is treated".
   - Only one alternative reading was run. `run.py:243` offers drop or deadline, and review 07 item 3 also asked for +∞.
   - That reading puts a constant 120 s into the quantiles behind both forecasters' features, on every day including TRAIN (`chutes.py:221`, `run.py:181`).
   - In the two streams with the most missing TTFTs, 55.6% and 49.6% of TEST windows have a p95 equal to that constant. Once more than about a quarter of a window's requests lack a TTFT, its p90-p75 spread is 0 by construction. The spread then measures the missing share, not latency.
   - So "SIT-forecast falls behind" (23 against 46) may come from the imputation itself. It cannot show that the null is robust, and the paper does not say so.
2. *Condition 3.*
   - Item 1 is marked "fixed" (`REVIEW_BOARD.md:103`). The per-run bound is in neither the abstract nor Section 7, and it is given for only two sources (`08_discussion.tex:105-109`). For the one-year trace, the primary source, it was never computed: `guarantee/summary.json` has no `cu-` strata.
   - Item 3 is marked "done" with one of the two requested imputations.
   - Items 2, 4 and 8 hold (`slo.py:446-448`; `07_results.tex:30-35`; `results/alerts/`).
3. *Conditions 1 and 2: the claims trace is overstated.*
   - `claims_v3.py:30` matches only `\res{`. The 30 `\resp{}` uses, which are every p-value in the paper, are missing from `CLAIMS.md`.
   - Literals are not checked: the abstract's 22/50/3, 6/0 and 73/190, and "16–23%" and "37–75%" in the discussion.
   - `REVISION.md:24-25` says the check "fails on any number without a generated definition". It does not.
   - New text at `06_evidence.tex:122` calls 26 "discordant episodes". 26 is the forecast-only count; the discordant count is 54 (`test/robustness.json`).
   - `E_reproducibility.tex` is unchanged from v0.2. It still says `make_tables_v2` rebuilds "every number" (line 65) and gives no command for the one-year trace, its post hoc run or `make_tables_v3`.

**Strongest remaining objection.** Item 1 above. The paper's only answer to the missing-data problem on its headline source is an analysis whose imputation corrupts the feature it is testing.

**What would change the verdict**
- A labels-only variant: features from measured TTFTs, labels that count missing requests as slow. Report it whichever way it comes out, and limit the sentence to the readings actually run.
- Per-run bounds for each source, the one-year trace included, in Section 7.
- Corrected rows for items 1 and 3.
- `\resp` uses and literals traced, or the claims about the trace withdrawn.

## Role 08, systems research: reject

**Failed conditions**

1. *Condition 4: E1's SIT arm could not alarm, and the appendix blames the fault.*
   - The fitted tracker started at the top of its range. In `results/experiments/e1/detector.bundle`, `tau` equals `hi` (0.0235); calibration had 23 windows (`export.json`).
   - At that threshold no score can alarm: `decide` applies a strict `>` to a score clipped to `hi` (`calibrate.py:216-217, 230-231`).
   - Over all 217 evaluation windows (`outputs-eval.ndjson`) the threshold only fell to −0.080, still 84% of the way up its range. It never reached the region where a start from 19 or more normal windows lies (at most `hi − B/4`, `05_theory.tex:52-54`).
   - The highest score was −0.072. The closest any score came was 0.059 below the threshold. There were no alarms and no quiet-period warnings.
   - Yet `F_platform.tex:75-77` and `PROTOCOL_E1.md:185-188` say the triggers did not fire "at this fault strength".
   - Review 08 predicted this (`08-systems-research.md:82`, V7). Neither the R9 row nor the disagreement (`REVIEW_BOARD.md:120, 230-236`) addresses it.
2. *Condition 3.*
   - R1 is marked "done" (`REVIEW_BOARD.md:116`). But neither the abstract (`00_abstract.tex:21-22`, "as its guarantee allows") nor the conclusion (`09_conclusion.tex:18-21`) says that the registered HP1 failed in 8 of 17 strata. `REVISION.md:16` claims the conclusion does.
   - R3 is marked "done", but its busiest-stream spread analysis is reported under neither reading. The committed run gives spread-only 27.5% against the p95 threshold's 28.2% (`test-missing-deadline/paired.csv`; registered 42.8 against 39.8). No run exists for that analysis restricted to stream-days with at most 10% missing.
3. *Condition 2.*
   - `E_reproducibility.tex:95-96` still says "(4) A new experiment: none", while appendix F reports E1.
   - The AI-use text understates the AI system's role relative to the contribution record:

     | Point | Manuscript | `CONTRIBUTION_RECORD.md` |
     |---|---|---|
     | Proofs | the AI "drafted ... the proofs" (`ai_use.tex:1-3`, `01_intro.tex:5-7`) | the AI formulated and proved the theorems (39-45) |
     | Study design | the AI designed "the fourth production study" (`01_intro.tex:5-7`) | the AI designed every study (39-45) |
     | Independent check | "no person has yet checked that work" is limited to P4 (`ai_use.tex:12-14`) | nobody has checked any of the work (34-35) |
     | Audit | "an external audit" (`ai_use.tex:8`) | who did the external reviews is not recorded (24-25) |

   - "\res{DRMitigated} ended with an automatic change applied" (`F_platform.tex:48-49`) actually counts any applied change (`make_tables_v3.py:212-213`). Drill C5's change was reverted by a second actor (`AUDIT_V3.md:173`, I55), so once the macros are regenerated the sentence will be false for that drill.

**What held**
- R7: I1 reopened (`AUDIT_V3.md:119`); BENCHMARKS.md and DRILLS.md exist.
- R2's correction (`06_evidence.tex:116-123`), apart from the miscount above.
- R4 is stated as open (`09_conclusion.tex:20-21`).
- E1's protocol was committed before its pilot (`a883388` at 05:55 UTC; the pilot's fault started at 06:52 UTC), and its 0.8 requests/s rule 36 s before the check (`dd5143b`).
- The benchmark meta is clean at `205b4e3`, and v0.2 is unchanged since `524b57c`.
- Condition 5 holds: the negative results, superseded drills and E1's deviations are kept and visible.

**Strongest remaining objection.** Failed condition 1. The paper's only closed-loop result about SIT comes from a tracker still at its start-up ceiling, and the paper presents it as a property of the fault.

**What would change the verdict**
- E1's report and appendix F state that the tracker started at `hi`, give the threshold trajectory, and say that the SIT arm could not alarm near its target rate. Alternatively, E1 is rerun with at least 19 normal calibration windows (review 08 asked for 58).
- The R1 and R3 rows and `REVISION.md` made true.
- The AI-use statement aligned with the contribution record.
- The reproducibility appendix and the drill sentence corrected.
