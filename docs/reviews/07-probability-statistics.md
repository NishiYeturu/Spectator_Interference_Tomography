# Review 07: probability and statistics (internal AI review)

Internal AI review. Read only; no tests, simulations or benchmarks were run.

## 1. Scope and what I examined

- **Theory:** paper/v2/sections/03_problem, 04_method (Algorithm 1), 05_theory and A_proofs; docs/PROOFS_V2.md, GUARANTEE.md and MATH_VERIFICATION.md.
- **Statistics:** 06_evidence, 07_results, 08_discussion and C_results; docs/STATS_VERIFICATION.md and LIMITATIONS_V2.md; experiments/dependence.py, evaluate.py, power_sources.py and production/day_level{,_checks}.py.
- **Code:** src/sit/calibrate.py, detector.py, features.py, sketch.py, ops/slo.py, ops/engine.py and ops/rolling.py.
- **Tests:** tests/test_theory_exhaustive.py, test_tracker_adversarial.py and test_ops_units.py.
- **Platform:** docs/platform/SEMANTICS.md and ALERTS.md; scripts/analysis/burn_detection_times.py; deploy/config/{sit,slo,actions}.yaml.
- **Committed results parsed:** results/dependence/{summary.json, coverage.csv}, results/remediation/matched_fa.json, results/production/guarantee/summary.json and paper/generated/{numbers_v2.tex, v2_matched_fa.tex}.

I re-derived the range lemma, the signed telescoping bounds and the delay, block, storm and silence results against the code (detector.py:196-222, calibrate.py:204-236), and recomputed every constant and all 28 cells of the ALERTS.md burn table. All are correct in exact arithmetic. No counterexample below defeats Theorem G3 as stated; they defeat over-readings of it, one auxiliary statement and the platform's semantics.

## 2. Major defects

**1. The primary comparison runs under a rule whose guarantee is vacuous or weak, and its sensitivity to the operating point is misreported.**

- **Why the bound weakens:** per-run tracking restarts the threshold every run, so the pooled deviation is bounded only by (number of runs × constant)/K.
- **Campaign B:** 469 normal TEST windows over 14 runs (numbers_v2.tex, TBBChainNormal), about 33 per run. A per-run bound stops being vacuous only at 45 normal windows (implemented start, over-alarm side). Pooled, 14 × 42.25/469 > 1.
- **FreeInference, densest stratum:** daily restarts give 34–44 points (results/production/guarantee/summary.json, restarts.cold-daily.bound = 0.442; C_results.tex:320-323). The main text never says that this is the registered rule.
- **Realized rates at a 5% target** (matched_fa.json): 0.0–21.4% on FreeInference, 4.7–32.7% on the coding agent, 2.0–16.2% on the one-year trace.
- **How the paper presents it:**
  - The abstract says the forecasters are "compared at the same false-alarm target, set by delayed-feedback quantile tracking, whose guarantee we re-derive" (00_abstract.tex:6-8).
  - The discussion calls the rates "slightly unequal" and says matching them "changed no conclusion" (08_discussion.tex:105-108; also STATS_VERIFICATION.md:169-171).
- **What the matched check actually shows:** at exactly 5%, FreeInference goes from 5/1 (p 0.22, bound 9.6) to 6/0 (p 0.03, bound 10.8) (v2_matched_fa.tex). The co-primary exclusion fails. Holm over ten re-analyses does not address that.

Recall differences are therefore confounded with false-alarm differences that nothing controls.

**2. The platform's "exact" equivalence between a window-p95 breach and a window burn above 1 is false as implemented, and its test cannot fail.**

- **The claim:** SEMANTICS.md:74-82 and slo.py:41-45 assert the identity for the order statistic of rank ⌈0.95n⌉. sit.yaml:17 and ALERTS.md:57 call TailLatencyBreach "the paper's breach".
- **What the engine computes instead:**
  - a DDSketch estimate of zero-based rank ⌊0.95(n−1)⌋ (sketch.py:13-14, 163-172), which differs from ⌈0.95n⌉ unless n mod 20 ∈ {0, 1};
  - over completed requests only (engine.py:451-458), whereas the TTFT SLO counts timeouts as bad (slo.py:191-192; slo.yaml:25);
  - with up to 1% relative error.
- **The paper's definition differs too:** its p95 is type-7 interpolation with timeouts at their deadline (GUARANTEE.md:9-12; 03_problem.tex:7-9).
- **Counterexamples:**
  - 30 completions, 2 above T: burn 1.33 and the rank-29 statistic exceeds T, but the sketch's rank-28 estimate does not, so no breach is raised.
  - 90 fast completions plus 10 first-token timeouts: burn 2.0, no breach.
  - A measured 25 s TTFT whose request later hits the total timeout is dropped from the p95.
- **The test is a tautology:** test_window_p95_breach_is_exactly_a_window_burn_rate_above_one (test_ops_units.py:181-187) computes both sides from the same k (slo.py:430-434). It passes for any k and never compares the share with 1 − objective. Its docstring cites tests/test_ops_slo.py, which does not exist (slo.py:425).
- **Effect on the detector:** its feedback labels come from this p95 (engine.py:516-535). Timeout-heavy windows can be labelled normal and their alarms counted as false, which raises the threshold during overload. G3 holds for these labels, not for "no SLO burn".

**3. Missing-not-at-random latencies on the headline source are not bounded.**

- **The data:** two streams lack a TTFT for 47% and 57% of TEST requests, against 1–14% in development. The daily missing share rises with the breach share (Spearman 0.62; STATS_VERIFICATION.md:138-146; 07_results.tex:196-205).
- **The only sensitivity analysis** keeps stream-days with at most 10% missing (07_results.tex:218-220). That subset is selected on a correlate of the outcome.
- **Why it matters:** if missing requests are slow, any window with more than 5% of them is in breach whatever its observed p95, which at these rates means nearly every window. The 3.7-point exclusion and HP4-3 rest on an untested assumption.

**4. Figure 1 shows intervals that the paper's own simulation rejects.** Its 95% cluster-bootstrap intervals for each gain (07_results.tex:24-31) use the resampling method that the coverage simulation (run for the P(only SIT-forecast) bound) marks as failing in every source and cluster unit (dependence/summary.json). One-sided false exclusions reach 23.7% (Campaign B, 14 runs), 22.7% (FreeInference, 19 days), 34.0% (BurstGPT, 9 runs) and 48.4% (coding agent, 3 days) against a nominal 5% (coverage.csv). The figure does not say so.

## 3. Minor defects

1. **Implemented start (05_theory.tex:52-55; A_proofs.tex:82-88).** `fit` drops NaN and keeps +∞ (calibrate.py:34-40, 204-217; evaluate.py:143-145).
   - With 19 normal CAL-B windows, one scored NaN, the start is hi.
   - With two +∞ scores, the start is also hi.
   - Either way the under-alarm constant becomes 50.25, not 42.25. The test draws only finite scores (test_tracker_adversarial.py:322-335).
   - Committed SIT results are likely unaffected, because SIT scores every determined window (features.py:10-11).
2. **GUARANTEE.md is stale.** It claims to override the paper, yet cites the v1 paper, "Theorem 3", the v1 constant and tests/test_calibrate.py (lines 3-5, 76-92). It also promises Wilson intervals over autocorrelated windows (106-107). The `tracking_bound` docstring repeats the stale name (calibrate.py:88-93).
3. **Day-level condition omitted.** 07_results.tex:172-174 calls the day-level bound "valid under any dependence within a day" without the identically-distributed-days condition. Without it, the false-exclusion rate reaches 100% (numbers_v2.tex CUDayStepRunning).
4. **Young-series model.** burn_detection_times.py:27-29 fixes the history window. With 60 minutes of good history, the 6h/30m rule at f = 1 on a 95% objective fires at 25.7 minutes, not 18.
5. **"Exact" burn evaluation.** ALERTS.md:47-48 says it is exact, but the ratio and comparison are floating point (rolling.py:170-186). At objective 0.9, 1 bad request in 10 gives a burn of 1.0000000000000002 > 1.
6. **HP1 is decided by K.** It is guaranteed for K ≥ 1,832, and at K = 14 and α = 5% only exactly one alarm passes (07_results.tex:339-350). It is not evidence either way.

## 4. Missing technical evidence

- The bound in force under per-run tracking for each source.
- Disagreement rates on replayed windows between type-7 breaches, rank-⌈0.95n⌉ breaches and sketch breaches over completed requests, and the effect on labels.
- The breach rate from sampling noise alone. At n = 20 and exceedance exactly 5%, P(Bin(20, 0.05) ≥ 2) ≈ 26%, which caps achievable early recall.
- Coverage of the one-year trace's clustered episode bounds; the trace is absent from dependence.py:66-75.
- Efficiency figures without the i.i.d.-within-window assumption (A_proofs.tex:125-138).

## 5. Reproducibility concerns

- I ran nothing, so the pass status of the cited tests is unverified.
- Hypothesis tests have no recorded seed.
- The exhaustive tests run only in the slow job of ci.yml (lines 43-49).
- Byte-exact regeneration needs the authoring environment (LIMITATIONS_V2.md item 23).

## 6. Security or operational risks

- **Hidden overload:** the label bias in Major defect 2 makes the tracker less sensitive during timeout or rejection incidents.
- **Noisy TailLatencyBreach:** on a service exactly at its objective, its breach condition holds in about 26% of 20-request windows, and in about 7% of the consecutive pairs its two-window condition needs, if windows are independent. It can trigger the rollback-canary and pause-batch-tier actions (actions.yaml, dry_run today). ALERTS.md:116-118 calls it the fast signal and gives no false-positive estimate.
- **Labels changed by mitigation:** a mitigation that prevents a breach turns a correct warning into a "false alarm", and the tracker raises its threshold.
- **Restarts:** every refit or cold restart adds a constant to the bound.
- **Uncontrolled alarms:** alarms on undetermined windows receive no feedback (05_theory.tex:75-78).

## 7. Concrete remediation requirements

1. State the per-run bound for each source in the abstract and Section 7, and replace "changed no conclusion" with the 5%-matched FreeInference result (6/0, p 0.03, bound 10.8).
2. Either compute the platform breach as the rank-⌈0.95n⌉ statistic over the SLO's request set, with timeouts at their deadline, or document every difference in SEMANTICS.md section 2, ALERTS.md and sit.yaml.
3. Recompute the one-year trace's primary comparison and HP4-3 with missing TTFTs imputed as +∞ and as the deadline.
4. Mark or replace Figure 1's bootstrap intervals.
5. Restate the start condition as "19 non-NaN scores whose ⌈(n+1)(1−α)⌉-th is finite" and add NaN and +∞ tests.
6. Update GUARANTEE.md and the `tracking_bound` docstring to v2.
7. Fix the young-series model in burn_detection_times.py.
8. Add a TailLatencyBreach false-positive table for n ∈ {20, 50, 100} and exceedance ∈ {1, 2.5, 5}%.

## 8. Verification tests I would require

1. **Per-run bounds:** compute runs × constant/K for each source from committed windows. Pass: reported in the paper, and values ≥ 0.95 called vacuous.
2. **Engine breach:** feed both counterexample windows to the engine. Pass: TailLatencyBreach equals Fraction(bad, valid) > 1 − objective, or the test asserts the documented difference.
3. **Replace the tautological test:** compute k independently and the share in exact rationals. Pass: holds for rank ⌈0.95n⌉ and fails, as documented, for the sketch rank.
4. **Calibration start:** call `fit` on 19 scores with one NaN, and on 19 scores with two +∞. Pass: matches the corrected statement.
5. **Exact-arithmetic tracker:** reimplement Algorithm 1 with `Fraction`. Pass: storm exactly 57 and silence exactly 1,099 at the defaults, and the range lemma holds on 10⁴ adversarial sequences.
6. **Missing-TTFT imputations:** pass when the Clopper-Pearson bound, McNemar test and HP4-3 are reported under each imputation.
7. **Figure 1 coverage:** simulate its interval at each source's cluster count. Pass: at most 5.44% one-sided failure, or the figure flags it.

## 9. Residual uncertainty

- I checked only the upper side of the block bound, not its claimed tightness "to within α".
- I could not measure how often platform labels disagree on real traffic.
- What the missing-TTFT requests are is undocumented.
- Registration timing and deviation D1 can be checked only against the repository's own records.
- I did not assess novelty.

## 10. Verdict

**Accept with required changes.** Theorem G3, its propositions and their constants are correct as stated; I re-derived each against the code. The documents are candid about long-run-only control, vacuity on sparse streams and dependence. The defects lie in what is built on the theory:

- the primary comparison relies on per-run tracking, whose guarantee is vacuous on the testbed and about 44 points on the densest stream;
- the matched-rate summary is wrong at the registered target;
- the platform's breach/burn identity is not what the implementation computes, its test cannot fail, and its labels hide overload;
- the headline source's missing-data assumption is unbounded.

All of this is fixable with text, re-analysis of existing data and corrected platform semantics and tests. No new data is needed.
