# Review 08: Systems research (internal AI review)

## 1. Scope and what I examined

Skeptical-referee review for TMLR-style and systems-performance venues; snapshot read 2026-11-07, 05:50-06:10 UTC. `src/sit/ops/engine.py` and `docs/AUDIT_V3.md` changed during the review, so their line numbers are approximate. `<P4>` is the one-year trace's results directory (`docs/PROTOCOL_P4.md` L178-181).

Read: the manuscript with its generated numbers, tables and PDF text; the claims ledger and generator; the results, limitations, protocol, remediation, novelty, readiness, statistics and audit documents; the platform documents; the E1 protocol and script; the P4 outputs; and the model, calibration, engine and registry code. Reads, grep, pdftotext and small JSON/CSV parsing only.

## 2. Major defects

1. **The primary comparison is weak by construction, yet leads the abstract.**
   - Both forecasters regress the future maximum level on every determined window, in-breach ones included (`src/sit/models.py` L121-136); the metric counts only onsets after four clean windows (`03_problem.tex` L28-33).
   - In the one-year trace's three busiest streams (873/982 episodes), early recall was at or below independent-alarm chance: 20.2% vs 23.1% (busiest); 24.3%/29.0% vs 46.9%/50.8% where 75% of determined TEST windows were in breach (`v2_assay.tex`). Yet alarms were 2.4-4.6 times more frequent on pre-breach windows: persistence detectors alarming after breaches, not before fresh onsets.
   - The paper concedes this (`07_results.tex` L247-253); the abstract still reports the exclusion as a result (L11-13).

2. **Missing TTFT undermines the one-year labels and the abstract's positive hint.**
   - Busiest stream, share of requests without TTFT: 0.8% TRAIN, 13.6% CAL-B, 46.6% TEST, up to 91% of a day. It rose with the daily breach share (Spearman 0.62; `<P4>/test/posthoc.json`).
   - The CAL-B rise was visible before registration but neither reported nor handled (PROTOCOL_P4 D3(b), L216-221).
   - The registered rule drops these requests (`06_evidence.tex` L85-86), so TEST p95s describe survivors; the project's own platform treats a missing TTFT as never fast (`docs/platform/SEMANTICS.md` L50, L59-65).
   - The at-most-10%-missing check covered only the forecaster comparison, not the busiest-stream spread result.

3. **Exploratory spread results are reported asymmetrically.**
   - The abstract and conclusion cite the one stream where a spread detector matched the p95 threshold (`00_abstract.tex` L14-17; `09_conclusion.tex` L9-11), singled out from six streams and ten detectors without a heterogeneity test.
   - Omitted: pooled over the one-year trace, the spread detector lost to the p95 threshold in all four analyses (p <= 0.01): 73 vs 190 episodes (selected configuration), 88 vs 166 (raw p90-p75) (`v2_spread_static.tex`, `v2_spread_raw.tex`).
   - The abstract's spread is p90-p75; that detector used p90-p50 (selected `p_lo` 0.5; `07_results.tex` L262).

4. **Calibration is softened and compared with a strawman.**
   - HP1 failed as registered in 8 of 17 smaller-trace strata, every one with at most 120 normal windows; it held only from 618 up (`07_results.tex` L339-347).
   - The abstract nonetheless says "Tracking kept false alarms near target where fixed thresholds drifted" (L17-18). Per-run tracking in the primary setting realized 2.0-16.2% at a 5% target (L322-323).
   - The only comparators are thresholds fixed once on CAL-B (`registry.py` L128); periodic re-fitting was never run, so "What we can recommend is the calibration layer" (`09_conclusion.tex` L15-18) does not follow.

5. **Dependence handling omits the headline source.**
   - `06_evidence.tex` L116-121 promises clustered bounds and coverage simulation "for every source"; `v2_dependence.tex` has no one-year rows, and the abstract omits the independence assumption.
   - The clustered values (Kish 3.8, bootstrap 3.5) rest on a correlation estimated from a rare outcome (26/982), a bound type the paper's simulation found under-covering elsewhere.
   - The day-level bound (9.6) needs identically distributed days: with quiet then high days its running form falsely excluded a true 10-point share in 100% of replications (`day_level_checks.json`). TEST days trend, the 0.95-SLO analysis gives 10.6, and dependence between days is never simulated (`B_protocols.tex` L207-208).

6. **Power is not carried into the summary.**
   - Campaign A: 6 eligible episodes, all caught by both; n = 6 gives a 39.3-point bound even with no discordant episode (`docs/PROTOCOL_B.md` L106-107).
   - Probability of excluding 10 points under no gain, and the 80%-power detectable gain: Campaign B 0.36 and 22 points; BurstGPT 0.00 and 50 (`v2_power.tex`).
   - Yet the abstract says "never brought a detectable gain" (L9-10), counting designs that could detect no plausible gain.

7. **v0.2 claims are not traced to generated numbers.**
   - `experiments/claims.py` scans only `paper/sections/` (L5, L23); `paper/CLAIMS.md` has no v0.2 macro (no CUEligible, TBBEligible, FIEligible).
   - The one-year study is absent from `docs/RESULTS_V2.md` and `docs/LIMITATIONS_V2.md` (both last modified before P4's registration). It is also absent from the reproducibility appendix (`E_reproducibility.tex` L8-63), though a re-run record exists in `results/reverify/`.
   - Literals such as "37--75\%" (`08_discussion.tex` L84; matches `runs.csv`) and "13 and 18 of 595" (`07_results.tex` L331; no artifact) are untraced.

8. **Platform documents cite evidence that does not exist.**
   - AUDIT_V3 issue I1 (critical) is "fixed: ... closed-loop experiment E1 (results/experiments/)". That directory does not exist, and `PROTOCOL_E1.md` L6-9, L76-77 says E1 cannot show one policy is better.
   - `ARCHITECTURE.md` L104 cites drills in `docs/operations/DRILLS.md`; L92, L99 and AUDIT_V3 cite `docs/platform/BENCHMARKS.md`. Neither exists. `results/drills/` holds two superseded runs; E1's pilot record (PROTOCOL_E1 L26) is absent.

## 3. Minor defects

- "Registered" means a commit in the project's own repository; P4's push time comes from a local record (`06_evidence.tex` L128).
- Deviation IDs collide: D1-D7 (Campaign A) and D1-D3 (P4) (`B_protocols.tex` L10-11, L146-154).
- AUDIT_V3 L54's "equal tuning budgets" is not literal: 8 configurations for the forecasters, 4 for EWMA/CUSUM/z-score, none for the static threshold (`registry.py` L89-120).
- "A few hundred normal windows and up" (`01_intro.tex` L38): no stratum has 121-617.
- PROTOCOL_P4 L40-41 calls the platform independent; the paper says the releases come from overlapping groups (`08_discussion.tex` L95).
- The "external audit" (`ai_use.tex` L8) is unidentified; continuous-integration (CI) claims conflict (`E_reproducibility.tex` L83, `FINAL_PASS.md` L52-56, AUDIT_V3 I17).
- The abstract should quantify missing latencies (up to 57%).

## 4. Missing technical evidence

- One-year dependence rows and coverage simulation.
- Missing-TTFT sensitivity for the busiest-stream spread result.
- Baselines the paper names (`08_discussion.tex` L55-58): missing-TTFT share, arrival rate, short-window burn rate.
- A rolling-recalibration comparator.
- Alarm-timing evidence (post-breach vs pre-onset), or a forecaster trained for the onset target.
- An autocorrelation-preserving chance baseline; 1-(1-f)^H assumes independent alarms.
- A production positive control: the testbed one plants a perfectly predictive signal in every split, TRAIN included (`positive_control.py` L11-13).
- Platform: E1, drill and benchmark records.

## 5. Reproducibility concerns

- The paper gives no reproduction path for its headline source; CI cannot regenerate it, and range reads prevent checking publisher digests (PROTOCOL_P4 L72-74). Whether CI ran on the build commit is undocumented.
- E1 depends on mutable cluster state; a sandbox restart already caused an unintended enforced rollback (`results/drills/superseded/README.md`). Files changed during this review; reports must pin a commit.

## 6. Security or operational risks

- **E1 shares its host.** PROTOCOL_E1 L81-83 aborts episodes when the host does other work; this review board ran on the same 2-vCPU host during E1, much as Campaign B's agent committed 16 times inside TEST windows (`B_protocols.tex` L39-41). Flag or abort overlapping episodes.
- **The platform's breach label is not the paper's.** It comes, with the detector's input, from sketch quantiles over successful requests only (`engine.py` ~L451-458, ~L481-485, ~L512-517). Timeouts never enter the window p95 or its count, so under overload the breach alert and the detector can go silent while the SLO burns. The quantiles also differ from the paper's exact ones (HB5 failed; the sketch lost 3 of 25 early warnings).
- **E1's traffic is too thin for reliable labels.** Its measured stream gets about 24 requests per 60 s window (0.5 requests/s, `deploy/k8s/testing/loadgen.yaml` L31; 4:1 weights, gateway `deployment.yaml` L42; `n_min` 20, `deploy/config/sit.yaml` L19). By Poisson arithmetic about 18% of windows are undetermined, and only 45% of four-window stretches are fully determined, so labels and tracker feedback are sparse.
- **E1's tracker probably starts at its ceiling.** Calibrated on one episode, it will likely see fewer than 19 normal windows. It then starts at the top of its range (`calibrate.py` L55, L216-217) and can alarm only on near-maximal scores.

## 7. Concrete remediation requirements

- **R1.** In the abstract, introduction and conclusion: state the independence assumption; give per-source detectable gains instead of "never brought a detectable gain"; state that HP1 failed in 8 of 17 strata; report the pooled one-year spread loss beside the busiest-stream result; name the p90-p50 spread.
- **R2.** Add the one-year trace to `tab:dependence` and the coverage simulation. Claim the per-episode exclusion only through bounds that keep coverage.
- **R3.** Run a missing-TTFT sensitivity analysis (post hoc). Re-run the primary and busiest-stream spread analyses on stream-days with at most 10% missing, and with missing requests counted above the SLO.
- **R4.** Compare tracking with a daily split-conformal re-fit on the last 7 days of labelled normal windows before recommending it.
- **R5.** Diagnose the below-chance recall, or move the exclusion out of the abstract's lead.
- **R6.** Extend `experiments/claims.py` to `paper/v2/sections` and `numbers_v2.tex`, failing on untraced numbers. Add P4 to RESULTS_V2, LIMITATIONS_V2 and the reproducibility appendix.
- **R7.** Reopen AUDIT_V3 I1. Create, or stop citing, DRILLS.md, BENCHMARKS.md and `results/experiments/`.
- **R8.** From the platform, a revised paper *may* claim an open implementation with documented semantics, one-host overheads backed by committed, regenerable records, and descriptive E1 outcomes in an appendix labelled as a post hoc engineering pilot. It *may not* claim operational benefit, fewer bad requests, earlier mitigation, operational precision or recall, support for the spread hypothesis, or a production deployment.
- **R9.** E1, or a successor, counts as evidence only with: a registered protocol; SIT-forecast, SIT-level and tracked-p95-threshold arms plus fast conventional signals; enough randomized blocks for a pre-specified paired test with a power calculation; a fault creating a slow subpopulation or body stretch; at least 100 requests per window and 58 normal calibration windows; exact or validated quantiles; and an exclusive, logged host.

## 8. Verification tests I would require

| Test | What to run or check | Pass condition |
|---|---|---|
| V1 | `python -m experiments.claims --check` over v0.2 | Zero untraced numbers |
| V2 | grep the abstract and conclusion | All R1 statements present |
| V3 | `python -m experiments.dependence` with the one-year trace | Every bound cited for it has false-exclusion rate <= 5.44% in every setting |
| V4 | The R3 analyses | Outputs committed and reported, whatever the direction |
| V5 | Rolling recalibration on all 23 strata | False-alarm table beside tracking |
| V6 | `ls` the cited platform files | Files exist and every platform number traces to them |
| V7 | The E1 report | Gives normal calibration windows, starting threshold position, undetermined-window share per arm, and a clean host-activity log per counted episode |
| V8 | Chance recall from circularly shifted alarm sequences | Reported beside `tab:assay` |

## 9. Residual uncertainty

- Numbers were checked against committed outputs, not re-run. Registration and push times, CI history and the auditor's identity are unverified.
- What a missing TTFT means is undocumented, so the bias direction is unknown.
- Defect 1's persistence reading is inferred from assay ratios and training code, not measured.
- E1 was running; its records may appear after this snapshot.

## 10. Verdict

**Accept with required changes.** The body is candid: registered nulls, deviations and post hoc labels are mostly present, and the numbers I checked match committed outputs. But the abstract and conclusion claim more than the data carry: the exclusion compares detectors at or below chance; the calibration recommendation lacks a fair comparator; and the one positive hint was singled out, is confounded by up to 91% missing TTFT, and sits beside an omitted pooled loss. R1-R7 need only rewriting and post hoc analyses of existing data, so the paper is repairable. For a systems-performance venue the evidence would still fall short (no operational baselines, a CPU testbed in the wrong regime, chance-level forecasters). The platform adds nothing reportable to the research question until a properly designed E1 exists.
