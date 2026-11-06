# Results of the v0.2 extension

Each section names its dataset's evidence class (`docs/DATASETS.md`) and the protocol that fixed
its analysis. Every number is computed by the cited script from committed outputs. The v0.1
results (Campaign A, RCAEval) are unchanged and are not repeated here.

## Corrections from the remediation (2026-11-05/06)

An external technical audit and the remediation that followed it (`docs/REMEDIATION.md`) left the
registered results below as they were computed, and qualified some of them. The text below is
kept as written; each affected line points here. All checks are post hoc unless stated.

- **C1, the z-score baseline is degenerate (N16).** Its rolling history kept forward-filled levels,
  so its standard deviation collapsed to the 1e-6 floor after three undetermined windows in a row
  (window length 4). SIT-forecast's wins over it (Campaign B 20 against 7, Holm p = 0.047; coding
  agent 51 against 20, p = 0.002) are artifacts. A corrected z-score (history over determined
  windows, sd floored at 0.01) is never significantly behind or ahead of SIT-forecast: Campaign B
  64.4% early recall against 55.6% (3 against 7, Holm p = 0.69), FreeInference 22 against 20
  (p = 1.0), BurstGPT 5 against 2 (p = 1.0), coding agent 50 against 34 (p = 0.51).
  `results/remediation/zscore.json`; paper Table "The z-score baseline".
- **C2, registered intervals never computed (N18).** PROTOCOL_B registers run-bootstrap intervals
  for HB2-lead and every AUROC. HB2-lead: median 0 s, interval [0, 0]. AUROC (all ten, the
  listing below named four): z-score (registered) 0.705 [0.645, 0.755], GBT 0.687 [0.598, 0.760],
  SIT-forecast 0.686 [0.592, 0.760], SIT-level 0.680 [0.620, 0.732], static 0.597, spread 0.593,
  Holt 0.512, Page-Hinkley 0.471, EWMA 0.378, CUSUM 0.341. `results/remediation/campaign_b_intervals.json`.
- **C3, HB1 at 1% is vacuous (N19).** At a 1% target, 9 of 10 Campaign B trackers started at the
  top of their range (CAL-B held fewer than 99 normal windows) and never came down to the
  calibration scores during TEST, so their 0% rate met the 3-point criterion without adapting;
  likewise 6-9 of 10 in three sparse FreeInference strata. `results/remediation/tracker_reach.json`.
- **C4, BurstGPT placement (N17).** Whole-second times place a request up to 2 s early. With every
  request 1 s and 2 s later: 1 against 3 of 24 (bound 18.3) and 0 against 3 of 26 (bound 10.9);
  still underpowered. `results/remediation/bg_shift.json`.
- **C5, bootstrap units (N20).** The "day-cluster bootstrap" of the recall difference resamples the
  stratum-days that hold an eligible episode (registered); every TEST stratum-day or every
  calendar day gives [-1.7, 10.6] and [-2.2, 11.0] for FreeInference. `results/remediation/boot_units.json`.
- **C6, "equivalence shown" (audit F06, F07).** Read "a 10-point gain is excluded under the
  registered rule (independent episodes; for the coding agent, independent UTC hours)", never as
  robust equivalence across days or deployments. The dependence-aware bounds and their coverage
  simulation are in `results/dependence/` and the paper's Table "Inference under dependence".
- **C7, sketch labels (audit F08).** Against exact SLO truth the sketch-backed detector lost 3 of
  25 early warnings (5 when calibrated on sketch windows), because a sketch estimates an order
  statistic below the interpolated p95. `results/sketch_validation/`.
- **C8, the coding agent's timestamps (audit F11).** Read as call starts instead of ends, early
  recall about halves and the comparison's conclusion stands. `results/production/ghcp/test-tsstart/`.
- **C9, provenance (audit F10, F13; deviations Q2, Q3).** See `docs/DATA_ACCESS.md` and
  `docs/DATASETS.md`; the GPT-4/API TEST window count of 2,793 in PROTOCOL_P2 section 3 is 2,800
  on the registered grid (Q3).
- **C10, the review passes (2026-11-06).** Five internal AI review passes (mathematics,
  statistics, systems, experimental design, a skeptical referee; none is independent human review)
  led to further post-hoc checks (`experiments/review_checks.py`, `results/remediation/`) and
  qualifications, none replacing a registered result:
  - *Assay sensitivity.* On the coding agent's Model B (220 of 294 episodes) alarms were only 1.3
    (SIT-forecast) and 1.4 (SIT-level) times as frequent on pre-breach as on normal windows, AUROC
    0.61, early recall 9.1% and 10.0% against 17.5% for independent alarms at the same rate; the
    coding agent's registered exclusion is between near-chance detectors.
  - *Positive control (semi-synthetic).* Widening the spread before every Campaign B breach while
    keeping every p95 exact raised SIT-forecast's early recall from 48.9% to 71.1% (10 to 0,
    p = 0.002) at the largest widening the windows allow (median +15%); +4% and +7% went undetected.
  - *FreeInference.* 4 of the 5 forecast-only episodes fell on one day (within-strata permutation
    p = 0.004, diagnostic); two of the three registered sensitivity analyses do not reach the
    margin even under independence (900 s: 13.3; q0.95: 16.0).
  - *Campaign B.* The SLO sensitivity analyses flip the equivalence decision in both directions;
    with matched configurations the split is 3 to 3; HB2-lead rests on 3 non-tied pairs; the
    contention was a proportional slowdown followed by queue overload; the repeated TRAIN run b-04
    was recorded after ten TEST runs (SLO 4.05 s without it, 3.50 s with it); 43 commits were made
    during runs, 16 inside analysed TEST windows.
  - *Coding agent.* The model-day design effect (14.5) is the fixed difference between its two
    models (ICC 0.078 pooled, -0.007 with model as a fixed factor); a day bootstrap stratified by
    model gives 11.7 over 3 and 2 days.
  - *Fixed thresholds.* The 98% is Page-Hinkley alone on Model B (its registered score drifts on
    stationary input); the busiest FreeInference stream under-alarmed (0.1-3.3%); BurstGPT GPT-4
    over-alarmed for 8 of 10 detectors (12-68%).
  - *Theory.* The efficiency gain of adding the spread is 0.0-3.7% for scale changes and 24-63%
    for location changes (`results/theory/efficiency_v2.csv`); HP1 is implied by Theorem 1 on
    strata with at least 1,832 normal windows.

## 0. Campaign B: the CPU testbed (`PROTOCOL_B.md`, registered)

Registered at 14:46:33 (commit `548f77d`), 74 minutes before run `b-01`. 23 runs of 1,200 s at
2.5 requests per second, 69,000 requests in all (`data/testbed/campaign-2026-11b/`); TRAIN `b-01`
to `b-04` (`b-04` repeated once with the same seed after a container restart, deviation C2), CAL-A
`b-05` to `b-07`, CAL-B `b-08` and `b-09`, TEST `b-10` to `b-23`. No run met the exclusion rule
apart from the interrupted `b-04`; no TEST run had a server exit or a non-timeout error. The
registered analysis (`python -m experiments.campaign_b`) ran once, at 00:52:44 on 2026-11-05,
after the last run; it had been rehearsed end to end on development runs only (b-08 and b-09
standing in for TEST, in a scratch worktree, not a result). Outputs: `results/testbed-b*/`.

- **SLO**: 3.50 s by the registered rule (90th percentile of determined TRAIN-window p95), 9.7
  times the median p95 of quiet TRAIN windows (0.36 s).
- **HB2 (primary): not supported.** 45 eligible TEST episodes, fewer than the 56 projected: both
  forecasters early 21, SIT-forecast alone 4, SIT-level alone 1, neither 19. Early recall 55.6%
  against 48.9%; exact McNemar p = 0.38. Run-bootstrap interval of the difference -2.5 to 14.6
  points. Under chained tracking 5 against 1 (p = 0.22).
- **HB2-equivalence (co-primary): not shown.** Clopper-Pearson bound 19.2 points (with 45 episodes
  the margin needs no forecast-only episode at all). First episode per run: 14 episodes, 1 against
  1, bound 29.7. Run clusters (post hoc): estimated correlation zero, bootstrap 14.6.
- **SLO sensitivity (registered, reported):** 80th percentile (1.45 s): 61 episodes, 8 against 2
  (p = 0.11), bound 22.4, not shown; 95th percentile (5.16 s): 34 episodes, 0 against 1, bound 8.4,
  shown; three times the quiet median (1.08 s): 63 episodes, 2 against 5 (p = 0.45), bound 9.7,
  shown.
- **HB1: holds.** Chained tracking kept all ten detectors within 1.6 points of every target from 1%
  to 20% on 469 normal TEST windows. (At 1%, vacuously for 9 of 10: correction C3.)
- **HB2-lead**: on the 21 episodes both detected, median lead difference 0 s (Wilcoxon p = 0.56).
- **HB3** (Holm over the eight registered comparisons, deviation C3). SIT-forecast beat the spread-only detector (22.2%; 15 against 0, Holm
  p < 0.001), EWMA and CUSUM (0%), Page-Hinkley (4.4%) and Holt (22.2%), and beat the
  static p95 threshold (40.0%; 7 against 0, Holm p = 0.047; 0.0625 over nine) and the z-score (26.7%; 20 against 7,
  Holm p = 0.047); GBT tied (53.3%; 3 against 2). AUROC of pre-breach against normal windows:
  SIT-forecast 0.686, SIT-level 0.680, static 0.597, spread-only 0.593. `paired.csv`, `auroc.csv`.
  (The z-score comparison is an artifact of a defective baseline, correction C1; all ten AUROCs
  with their registered intervals: correction C2.)
- **HB4 (mechanism): not supported.** Of 59 injected disturbances with four clean windows before
  them, the spread exceeded its normal 95th percentile first after 10, the p95 first after 16,
  both in the same window after 30, neither after 3 (two-sided sign test p = 0.33). Ramps of
  0-15 s: 3 against 6 (p = 0.51); ramps of 30-60 s, where widening before the tail is most
  plausible: 7 against 10 (p = 0.63). `hb4.csv`, `hb4.json`.
- **HB5: fails.** Replaying TEST with DDSketch quantiles (1% relative accuracy) changed 25 of 980
  alarm decisions of SIT-forecast at alpha = 0.05 (2.55%; registered limit 1%). `hb5.json`.

Reading: the campaign was sized for about 56 episodes with at most one forecast-only episode; it
produced 45 and four, so it can neither detect nor exclude a 10-point gain. The point estimate
favours the spread-aware forecaster by 6.7 points, as on FreeInference, and is not significant.
The mechanism test, the most direct registered test of the intuition, found the p95 crossing its
normal range first at least as often as the spread, also on slow ramps.

## 1. FreeInference Agentic Trace: production-measured TTFT (`PROTOCOL_P.md`, registered)

TEST weeks 13-16 (2026-08-09 to 09-05) were read at commit `5241b58`
(`results/production/freeinference/TEST_READ.txt`). The TEST run was repeated at 15:39 after a
speed-only change to the GBT scorer (deviation P2), and a third time during the v0.2 checks:
every per-stratum output file except wall-clock `timing.json` was byte-identical to the committed
one. 300 s windows, H = 4 (20-minute horizon), n_min = 20, one run per UTC day.

| Stratum | TEST days | Determined windows | Requests | SLO (TRAIN rule) | Normal windows | Eligible episodes |
|---|---|---|---|---|---|---|
| deepseek-v4-flash / A | 28 | 6,282 | 417,294 | 47.9 s | 3,469 | 102 |
| glm-5.1 / B | 10 | 227 | 15,675 | 23.9 s | 14 | 2 |
| glm-5.2 / B | 27 | 1,049 | 60,918 | 30.4 s | 120 | 2 |
| minimax-m3 / C | 27 | 415 | 25,548 | 12.5 s | 14 | 1 |

**HP2 (primary): no detectable gain; a 10-point gain is excluded only if episodes are
independent.** On the 107 eligible episodes pooled across strata, with per-run tracking at
alpha = 0.05:

- SIT-forecast detected 24 episodes early, SIT-level 20. Five were detected only by SIT-forecast
  and one only by SIT-level. Early recall was 22.4% against 18.7%; exact McNemar p = 0.22.
- **Co-primary equivalence, as registered:** the one-sided 95% upper bound on P(only
  SIT-forecast) is **9.6 points** (exact p = 0.037), below the 10-point margin. The recall gain
  is at most this probability, so under the registered analysis, which treats episodes as
  independent, a gain of 10 points or more is excluded at the 5% level.
- Day-cluster bootstrap of the recall difference: +3.7 points, 95% interval [-1.4, +10.3]; the
  upper end exceeds the margin. (It resamples stratum-days holding an eligible episode: C5.)
- First episode per day only (22 episodes): 1 against 0; the bound is 19.8 points, not informative.
- Per stratum, only deepseek-v4-flash / A is informative (102 episodes, bound 8.7 points, exact
  p = 0.021), and after the registered Holm correction across the four strata its equivalence is
  not shown (p = 0.082). The other three strata hold one or two eligible episodes each.

**The registered conclusion is fragile (post hoc, `robustness.json`; deviation P2).** Three of the
five forecast-only episodes fell on one day (deepseek-v4-flash / A, 2026-08-17), four on one
calendar day:

| Dependence check | Clusters | Intra-cluster correlation | Design effect | Upper bound (pts) |
|---|---|---|---|---|
| None (registered) | -- | -- | -- | 9.6 |
| Stratum-day clusters, design effect | 22 | 0.11 | 1.78 | 12.0 |
| Stratum-day clusters, bootstrap | 22 | -- | -- | 9.8 |
| Calendar-day clusters, design effect | 19 | 0.10 | 1.82 | 12.1 |
| Calendar-day clusters, bootstrap | 19 | -- | -- | 10.7 |
| One more forecast-only episode | -- | -- | -- | 10.8 |

Allowing for clustering by day, a gain of about 10 points cannot be excluded.

**HP2 under chained tracking (post hoc).** Per-run tracking realised 3.20% (SIT-forecast) and
3.00% (SIT-level) false alarms in the dense stratum, not 5%, because each day restarts from the
CAL-B threshold. Chained tracking holds both near 4.95%. Under it the order reverses: one episode
was detected only by SIT-forecast and three only by SIT-level (pooled 21.5% against 23.4% early
recall; McNemar p = 0.63; in the dense stratum 0 against 3). The direction of the small
difference therefore depends on the calibration rule.

**HP2-lead.** On the 19 episodes both detected, the median lead difference is 0 s (Wilcoxon p = 1).

**HP3 (secondary).** Against SIT-forecast at 22.4% early recall:

| Detector | Early recall | Difference (day bootstrap 95% CI) | McNemar p (Holm) |
|---|---|---|---|
| Static p95 threshold | 24.3% | -1.9 [-12.5, +10.0] | 1.0 |
| GBT forecaster | 18.7% | +3.7 [-8.4, +18.6] | 1.0 |
| EWMA chart | 15.9% | +6.5 [-2.2, +15.7] | 0.47 |
| z-score (registered, degenerate: C1) | 11.2% | +11.2 [+4.3, +19.5] | 0.14 |
| Page-Hinkley | 9.3% | +13.1 [+4.1, +23.1] | 0.015 |
| Holt forecaster | 9.3% | +13.1 [+4.4, +21.9] | 0.009 |
| SIT-spread (spread alone) | 6.5% | +15.9 [+6.2, +27.1] | 0.004 |
| CUSUM | 2.8% | +19.6 [+9.2, +31.4] | < 0.001 |

Threshold-free AUROC of pre-breach against normal windows in deepseek-v4-flash / A (708 against
3,469): SIT-forecast 0.730, SIT-level 0.729, SIT-spread 0.717, static p95 0.669.

**The simple p95 threshold is as good as the learned forecasters here.** With the chained tracker
holding every detector between 4.4% (CUSUM) and 5.0% false alarms in deepseek-v4-flash / A, the
static p95 rule detected 33 of 102 episodes early, SIT-level 23 and SIT-forecast 20. The likely explanation: production
TTFT breaches arrive as excursions of the p95 itself, which the current window's p95 shows
directly, while the forecasters smooth with an EWMA and were trained on ten sparse TRAIN days.
The spread alone is the weakest signal (6.5%), in line with the theory of section 4. This is a
description of what was observed, not a causal account.

**HP1 is not supported as registered: calibration held only where the bound bites.** HP1 asked
for every detector within 3 points of every alpha in each stratum. Chained tracking kept all ten
detectors within 0.68 points of every target alpha (0.01-0.2) in deepseek-v4-flash / A, on 3,469
normal TEST windows, where the Theorem 1 bound is 1.6 points. In the three sparse strata, with
14, 120 and 14 normal windows, the largest errors were 44, 11 and 35 points. The bound is
vacuous at 14 normal windows (391 points) and weak at 120 (45.6 points; the `thm1_bound` column of
`calibration.csv` uses the earlier constant, 55/K, and shows 393 and 45.8), so these errors do not
contradict it; HP1 fails in those three strata.
The fixed thresholds show why tracking matters under this shift. At alpha = 0.05 in
deepseek-v4-flash / A, the split-conformal thresholds from CAL-B gave 0.1-3.3% false alarms in
TEST, PAC 0.1-2.6%, and native thresholds 0-16%. Between CAL-B and TEST, daily traffic doubled
and windows held more requests, so their p95 was less noisy.

**Sensitivity (registered).** Under per-run tracking, SIT-forecast is ahead of SIT-level in every
run, by a few points, never significantly:

| Run | Eligible episodes | Only SIT-forecast / only SIT-level | McNemar p | Recall SIT-forecast / SIT-level | Upper bound |
|---|---|---|---|---|---|
| Primary (300 s, q0.9) | 107 | 5 / 1 | 0.22 | 22.4% / 18.7% | 9.6 (shown) |
| 900 s windows | 56 | 3 / 1 | 0.63 | 10.7% / 7.1% | 13.3 |
| SLO quantile 0.8 | 163 | 8 / 2 | 0.11 | 22.1% / 18.4% | 8.7 (shown) |
| SLO quantile 0.95 | 71 | 6 / 2 | 0.29 | 29.6% / 23.9% | 16.0 |

At quantile 0.8, minimax-m3 / C had no normal CAL-B window and was not evaluable.

## 2. BurstGPT: production-measured end-to-end latency (`PROTOCOL_P2.md`, registered)

TEST days 77-109 were read once, at commit `29902ec`. These are end-to-end latencies, not TTFT.

- **HP2: underpowered, as registered.** 24 eligible episodes were pooled (1 in ChatGPT / API
  log, 23 in GPT-4 / API log). That is fewer than the 29 the equivalence margin needs.
  SIT-forecast detected 5 episodes early, SIT-level 8; three episodes were detected only by
  SIT-level and none only by SIT-forecast (McNemar p = 0.25). The bound is 11.7 points.
  Sensitivity runs: 60 s windows (18 episodes, 0 against 0) and SLO quantile 0.8 (36 episodes,
  2 against 5) agree in direction. Under chained tracking (post hoc) the split reverses, 4
  against 1 (McNemar p = 0.38): with 24 episodes neither order is established.
- **HP1 holds.** Chained tracking kept every detector within 0.67 points (ChatGPT, 2,364 normal
  windows) and 1.57 points (GPT-4, 1,792) of every alpha. The fixed thresholds failed under the
  CAL-B to TEST shift (CAL-B held a quarter of TRAIN's daily determined windows for ChatGPT and a
  sixth for GPT-4). For GPT-4 at
  alpha = 0.05, split-conformal thresholds gave 45% (SIT-forecast), 62% (SIT-level) and 68%
  (static p95) false alarms; PAC thresholds gave 0%, detecting nothing.
- AUROC in GPT-4 / API log (159 pre-breach against 1,792 normal windows): SIT-forecast 0.834,
  SIT-level 0.831, SIT-spread 0.816, static p95 0.803.

## 2b. Coding-agent call latency: production-measured, end to end (`PROTOCOL_P3.md`, registered)

Registered at 17:35:29 (commit `df494d9`, received by GitHub at 17:35:30). The archive
digests were pushed at 19:14:52 (`5465816`) and the TEST archives were first opened at 19:16:15
(`results/production/ghcp/TEST_READ.txt`), by the registered conversion. 9,310,255 calls in
301,026 sessions; Saturday and Sunday hold 354,297 and 376,810 calls, 21% of a weekday's
(`convert_all.json`). 15 s windows, H = 4 (one-minute horizon), n_min = 20, one run per model and
UTC day.

| Stratum | TEST days | Determined windows (of 17,280) | Calls | SLO (TRAIN rule) | Normal windows | Eligible episodes |
|---|---|---|---|---|---|---|
| Model A | 3 | 6,664 | 507,265 | 41.2 s | 49 | 74 |
| Model B | 3 | 4,713 | 293,333 | 33.8 s | 2,698 | 220 |

Window labels per TEST day (normal / pre-breach / in breach; eligible episodes):

| Day | Model A | Model B |
|---|---|---|
| Friday 06-05 | 31 / 1,694 / 3,619; 55 | 2,669 / 1,158 / 407; 219 |
| Saturday 06-06 | 4 / 111 / 177; 3 | 29 / 8 / 4; 1 |
| Sunday 06-07 | 14 / 272 / 327; 16 | 0 / 0 / 1; 0 |

Calls by split (determined 15 s windows in brackets, of 5,760 a day): Model A TRAIN 997,773
(11,333), CAL-A 482,708 (5,642), CAL-B 408,733 (5,593), TEST 507,265 (6,664); Model B TRAIN
507,225 (10,055), CAL-A 262,686 (5,145), CAL-B 250,454 (5,044), TEST 293,333 (4,713). Failed,
cancelled or non-OK calls over the week: 24,459 for Model A (1.0%) and 17,534 for Model B (1.3%);
per day in `days.csv`. CAL-A and CAL-B hold slightly more calls than in the development analysis
because calls observed on those days but filed in a TEST-period archive are now included.

TEST is in effect one Friday: at weekend traffic most 15 s windows hold fewer than 20 calls, and
20 of the 294 eligible episodes fall on the weekend. On that Friday, Model A's window p95 was
above its SLO in 67% of determined windows (25% on the CAL-B Thursday, 10% on the earlier
development days); Model B's in 9%, as on its development days (`days.csv`).

**HP1 (calibration): holds in Model B, fails in Model A.** Model B: chained tracking kept all ten
detectors within 0.37 points of every target from 1% to 20% (2,698 normal windows; Theorem 1'
bound 2.0 points). Model A: 49 normal TEST windows; 39 of the 50 detector-target pairs were more
than 3 points off, by up to 46.5 points (CUSUM at alpha = 0.025), and the bound is vacuous (112
points). Fixed thresholds (native, split-conformal, PAC) reached 98-99% false alarms at a 5%
target (Page-Hinkley in Model B, CUSUM in Model A).

**HP2 (primary): not supported; HP2-equivalence (co-primary): shown, as registered.** Pooled over
the two models, with per-run tracking at alpha = 0.05:

- 294 eligible episodes: both forecasters detected 41 early, SIT-forecast alone 12, SIT-level
  alone 6, neither 235. Early recall 18.0% against 16.0%; exact McNemar p = 0.24.
- One-sided 95% Clopper-Pearson bound on P(only SIT-forecast): **6.5 points** (exact p = 0.0001).
  Clustering by UTC hour of TEST (34 hours with eligible episodes) gave an intra-cluster
  correlation estimate of zero, so the design effect is 1.00 and the bound stays **6.5 points**.
  Both are below 10, so under the registered rule a gain of 10 points or more is excluded.

Also reported, as registered:

| Check | Clusters | Upper bound (pts) |
|---|---|---|
| Cluster bootstrap by UTC hour | 34 | 6.2 |
| Cluster bootstrap by calendar day | 3 | 5.6 |
| Cluster bootstrap by model and day | 5 | 12.0 |
| One more forecast-only episode | -- | 6.9 |
| First episode per model-day (5 episodes, 0 against 0) | -- | 45.1 |

- Per model, Holm across the two: **Model A** 8 forecast-only against 0 level-only of 74 (recall
  44.6% against 33.8%; McNemar p = 0.0078, Holm p = 0.016; bound 18.7 points, equivalence not
  shown). **Model B** 4 against 6 of 220 (9.1% against 10.0%; p = 0.75; bound 4.1 points,
  equivalence shown, Holm p < 0.001).
- Under chained tracking: 13 against 6 pooled (15.6% against 13.3%; p = 0.17; bound 6.9); Model A
  9 against 0 (p = 0.004), Model B 4 against 6.
- HP2-lead: on the 41 episodes both detected, Wilcoxon p = 0.67.

Post hoc (`robustness.json`, `episodes.csv`): clustering by model and day gives an intra-cluster
correlation of 0.08 and a design effect of 14.5 over five clusters, and a bound of 20.2 points;
seven of the twelve forecast-only episodes fell on Model A's Friday. Model A's eligible episodes
lasted 16 minutes on average (the eight forecast-only ones 19 minutes), Model B's 38 seconds.
Model A's per-run false-alarm rates on its 49 normal windows were 26.5% (SIT-forecast) and 32.7%
(SIT-level).

Episode length by outcome (post hoc, `results/production/episode_lengths.csv`,
`experiments/production/episode_lengths.py`; episodes, with mean and median minutes in brackets):

| Source | Stratum | Both | Only SIT-forecast | Only SIT-level | Neither |
|---|---|---|---|---|---|
| TEST | Model A | 25 (13.3; 4.0) | 8 (19.3; 12.25) | 0 | 41 (17.0; 5.75) |
| TEST | Model B | 16 (0.59; 0.25) | 4 (0.50; 0.25) | 6 (0.33; 0.25) | 194 (0.66; 0.25) |
| Rehearsal (CAL-B Thursday, not a result) | Model A | 23 (2.8; 0.25) | 10 (9.5; 0.25) | 8 (0.69; 0.25) | 213 (1.5; 0.25) |
| Rehearsal (CAL-B Thursday, not a result) | Model B | 20 (0.54; 0.25) | 3 (0.25; 0.25) | 5 (1.35; 0.75) | 219 (0.59; 0.25) |

The lengths do not separate the outcomes clearly. On Model A's TEST day every outcome lasted
minutes, and the forecast-only episodes were somewhat longer (median 12.25 minutes against 4.0 for
both and 5.75 for neither, from 8 episodes). On the rehearsal, the forecast-only mean (9.5
minutes) comes from a few long episodes: every outcome's median is one 15 s window. On
FreeInference four of the five forecast-only TEST episodes lasted a single 5-minute window and the
fifth two (another stratum). These lengths were computed, and a length-based form of the
hypothesis was written into the manuscript, before the registered secondary and sensitivity
analyses were run; after an internal review the manuscript no longer cites them as support.

Reading: the registered pooled result is equivalence, but at the registered setting it rests on
Model B's brief breaches. On Model A's Friday, mostly in breach, the spread-aware forecaster
detected eight onsets early that the level-only forecaster missed and none the other way (nine
against none under chained tracking, registered beside the primary). The registered SLO and
window sensitivity analyses below do not reproduce this (1 against 2, 4 against 3 and 2 against
0), and one day of one model, an uncalibrated false-alarm rate and clustered episodes add to the
doubt. Whether that Friday's breaches came from the service or from the mix of calls cannot be
told: its median call and median time per output token were the lowest of the week, and its
prompts were longer (`days.csv`). It is a hypothesis for a registered test on streams with long
stretches in breach, not a finding.

**HP3 (Holm over nine comparisons, pooled):** the static p95 threshold reached 22.4% early recall
(32 forecast-only against 45 static-only, Holm p = 0.68) and SIT-spread 24.5% (26 against 45,
p = 0.16). SIT-forecast beat EWMA (32 against 12, p = 0.022), z-score (51 against 20, p = 0.002;
an artifact, correction C1) and Holt (35 against 11, p = 0.004); GBT tied at the registered seed 0 (18 against 18). Unlike on the
other traces, its ten seeds differ here (deviation R2): early recall 15.0-22.8%, and one seed of ten
beat SIT-forecast at p < 0.05 uncorrected (26 against 12, p = 0.034). CUSUM
reached 30.6% (14 against 51, p < 0.001), from Model A, where it alarmed on 85.7% of normal
windows under per-run tracking. In Model B, at matched false-alarm rates (4.7-4.9%), the static
threshold (21.8%; 37 static-only against 9 forecast-only, Holm p < 0.001) and the spread alone
(18.2%; 30 against 10, p = 0.018) beat SIT-forecast (9.1%); in Model A, SIT-forecast beat the
static threshold (23 forecast-only against 8 static-only, p = 0.043). Holm here is over the nine
comparisons within each model.
- AUROC of pre-breach against normal windows: Model A (49 normal) SIT-forecast 0.593, SIT-level
  0.575, SIT-spread 0.584, static 0.591; Model B SIT-forecast 0.611, SIT-level 0.611, SIT-spread
  0.526, static 0.553.

**Registered secondary: 60 s windows, nine models** (`test-w60/`, run 21:06-21:10 after Campaign
B chunk 3; SLOs 25.5-56.5 s by the TRAIN rule):

- HP2 pooled: 551 eligible episodes; both 69, SIT-forecast alone 20, SIT-level alone 15, neither
  447; early recall 16.2% against 15.2%; McNemar p = 0.50. Not supported.
- HP2-equivalence: Clopper-Pearson bound **5.2 points**; clustering by UTC hour (71 hours) gave an
  intra-cluster correlation of zero, so the design-effect bound is also **5.2**. Shown under the
  registered rule. Also reported: bootstrap by hour 5.1, by model-day (21 clusters) 5.2, by
  calendar day (3) 4.6 (design effect 2.84, bound 6.7); one more forecast-only episode 5.4; first
  episode per model-day 1 against 2 of 21 (bound 20.7, uninformative). Chained tracking: 19
  against 16 (p = 0.74, bound 5.0).
- Per model, Holm across nine: no model significant. Model A 2 against 0 of 24; Model B 5 against
  1 of 121; the largest split elsewhere, Model I, 4 against 6 of 54.
- HP2-lead: Wilcoxon p = 0.63 on the 69 episodes both detected.
- HP1: chained tracking within 1.9 points of every target for every detector on the five models
  with 618 or more normal windows (B, D, E, F, I); off by 58-99 points on the four with 8-41
  (A, C, G, H).
- HP3 (pooled, Holm over nine, false-alarm rates 4.8-6.9%): the spread alone (27.4%, 104 against
  42, Holm p < 0.001), the static p95 threshold (24.7%, 97 against 50, p = 0.001) and CUSUM
  (22.9%, p = 0.003) beat SIT-forecast (16.2%); SIT-forecast beat EWMA (36 against 14, p = 0.016);
  the rest tied.

**Registered SLO sensitivity at 15 s** (`test-q0.8/`, `test-q0.95/`, primary alpha only):

| SLO rule | SLO A / B | Eligible | Only F / only L | McNemar p | Bound | Hour clusters | Model A: F / L (eligible) |
|---|---|---|---|---|---|---|---|
| 0.9 (registered) | 41.2 / 33.8 s | 294 | 12 / 6 | 0.24 | 6.5 | 6.5 | 8 / 0 (74) |
| 0.8 | 34.8 / 28.6 s | 309 | 3 / 7 | 0.34 | 2.5 | 6.9 | 1 / 2 (27) |
| 0.95 | 47.0 / 39.0 s | 281 | 8 / 6 | 0.79 | 5.1 | 5.1 | 4 / 3 (141) |

Equivalence is shown under the registered rule at both alternative SLOs. Model A's split does not
recur at either, nor at 60 s.

## 2c. The spread against the p95, paired directly (post hoc, every production trace)

`experiments/production/spread_vs_static.py`, `results/production/spread_vs_static.csv`; written
after the coding agent's sensitivity runs, when the threshold on the current window's spread
reached higher early recall than both forecasters there. No protocol registered this comparison;
no correction across analyses. Per-run tracking at alpha = 0.05; early recall of the spread
threshold against the p95 threshold, discordant episodes, exact McNemar p:

| Trace | Analysis | Eligible | Recall spread / p95 | Only spread / only p95 | p | False alarms spread / p95 |
|---|---|---|---|---|---|---|
| FreeInference | Primary | 107 | 6.5% / 24.3% | 6 / 25 | < 0.001 | 2.4% / 3.0% |
| FreeInference | 900 s | 56 | 5.4% / 25.0% | 1 / 12 | 0.003 | 1.7% / 3.2% |
| FreeInference | SLO 0.8 | 163 | 16.0% / 27.0% | 8 / 26 | 0.003 | 4.9% / 4.7% |
| FreeInference | SLO 0.95 | 71 | 5.6% / 38.0% | 3 / 26 | < 0.001 | 2.9% / 3.4% |
| BurstGPT | Primary | 24 | 16.7% / 33.3% | 3 / 7 | 0.34 | 1.6% / 5.1% |
| BurstGPT | 60 s | 18 | 11.1% / 33.3% | 1 / 5 | 0.22 | 4.3% / 4.9% |
| BurstGPT | SLO 0.8 | 36 | 2.8% / 44.4% | 0 / 15 | < 0.001 | 1.1% / 3.2% |
| BurstGPT | SLO 0.95 | 2 | 0% / 100% | 0 / 2 | 0.50 | 1.6% / 4.8% |
| Coding agent | Primary | 294 | 24.5% / 22.4% | 46 / 40 | 0.59 | 5.0% / 4.8% |
| Coding agent | 60 s | 551 | 27.4% / 24.7% | 85 / 70 | 0.26 | 5.2% / 4.8% |
| Coding agent | SLO 0.8 | 309 | 19.7% / 14.6% | 42 / 26 | 0.07 | 4.9% / 4.9% |
| Coding agent | SLO 0.95 | 281 | 25.6% / 22.4% | 41 / 32 | 0.35 | 5.0% / 4.9% |

The spread-only detector above is SIT-spread as registered and selected on CAL-A: an EWMA of the
spread. FreeInference's selection chose the heaviest smoothing (lambda = 0.1) in all but one
stratum, the coding agent's no smoothing (lambda = 1) in all but one. After the internal review
(F3), `experiments/production/spread_raw.py` repeated the pairing with the spread fixed to the
current window's p90-p75 (lambda = 1) everywhere, nothing else changed
(`results/production/spread_raw.csv`; the static detector's results equal the registered ones):

| Trace | Analysis | Eligible | Recall spread / p95 | Only spread / only p95 | p | False alarms spread / p95 |
|---|---|---|---|---|---|---|
| FreeInference | Primary | 107 | 28.0% / 24.3% | 14 / 10 | 0.54 | 3.6% / 3.0% |
| FreeInference | 900 s | 56 | 23.2% / 25.0% | 7 / 8 | 1.0 | 3.6% / 3.2% |
| FreeInference | SLO 0.8 | 163 | 18.4% / 27.0% | 10 / 24 | 0.024 | 4.4% / 4.7% |
| FreeInference | SLO 0.95 | 71 | 32.4% / 38.0% | 4 / 8 | 0.39 | 3.6% / 3.4% |
| BurstGPT | Primary | 24 | 45.8% / 33.3% | 6 / 3 | 0.51 | 5.0% / 5.1% |
| BurstGPT | 60 s | 18 | 5.6% / 33.3% | 0 / 5 | 0.06 | 4.6% / 4.9% |
| BurstGPT | SLO 0.8 | 36 | 33.3% / 44.4% | 6 / 10 | 0.45 | 3.7% / 3.2% |
| BurstGPT | SLO 0.95 | 2 | 50% / 100% | 0 / 1 | 1.0 | 4.3% / 4.8% |
| Coding agent | Primary | 294 | 24.8% / 22.4% | 45 / 38 | 0.51 | 5.0% / 4.8% |
| Coding agent | 60 s | 551 | 27.2% / 24.7% | 85 / 71 | 0.30 | 5.2% / 4.8% |
| Coding agent | SLO 0.8 | 309 | 19.7% / 14.6% | 42 / 26 | 0.07 | 4.9% / 4.9% |
| Coding agent | SLO 0.95 | 281 | 24.2% / 22.4% | 38 / 33 | 0.64 | 5.0% / 4.9% |

Reading: FreeInference's loss of the registered spread-only detector to the p95 threshold (6
against 25) is the smoothing's: with the current window's spread the primary analysis gives 14
against 10. Unsmoothed, the spread was ahead in 6 of the 12 analyses and behind in 6, never
significantly ahead, and significantly behind once (FreeInference at the 0.8 SLO, 10 against 24,
p = 0.024, uncorrected). On the coding agent it was 2-5 points ahead in every analysis, never
significantly. Nowhere did a threshold on the spread beat a threshold on the p95.

## 3. GenTD26: diffusion-model serving, exploratory (`experiments/production/gentd26.py`)

Image generation, not LLM serving; about 23 hours of container metrics; nothing here is
confirmatory.

- **Alignment.** The container files share an anonymized clock (57 s scrapes) and container ids.
  The user-side request trace shares neither and cannot be joined to telemetry.
- **Distribution shapes differ by stage.** Model-loading latency is far wider than steady-state
  inference: p95/p50 4.7 against 2.3, and (p90-p75)/p50 1.57 against 0.30. End-to-end latency,
  which includes loading, sits between (2.3 and 0.48). Cold starts produce a different shape
  from steady-state slowdowns.
- **Event study** (14 breach onsets of the end-to-end p95, 300 s windows, SLO 68.8 s by the
  rule on the first 60% of windows). The p95 itself exceeded its normal 95th percentile within
  the four windows before onset in 8 of 14 onsets, and the spread in 8 of 14. GPU memory in use
  did so in 10 of 14. Queue time, queue size, GPU duty cycle, QPS and memory did so in none.
  These are lagged correlations; they do not show that memory pressure caused the breaches.
- **RQ4 (telemetry beyond latency) is not answerable here**: the held-out 40% of the day holds 14
  usable windows (AUROC 0.60 latency-only, 0.63 with telemetry, 0.69 telemetry only). The
  user-side trace is too sparse for calibration (5 normal TEST windows at 1 h).

## 4. Theory (`docs/PROOFS_V2.md`, `experiments/mixture.py`)

- Theorem 1 re-derived from the code; tighter constant `(H+1) max(alpha, 1-alpha)`; variable and
  out-of-order delays; the `B/eta` term attained; a localized bound over any block of updates;
  adaptation is asymmetric (at least 1,000 updates to move the threshold down across its range,
  52.6 to move it up); a run of false alarms on normal windows lasts at most 57 windows and a
  silence on normal windows at most 1,100 (both attained; windows that give no feedback are not
  covered, so neither holds on streams with frequent undetermined windows). With the implemented
  start the constant is 42.25 rather than 54.75. All are checked by property-based adversarial
  tests, one of them through the streaming detector itself.
- **When can the spread lead?** With exact quantiles, a spread adds information only along a
  degradation the p95 does not register. A slow subpopulation holding the p95
  (0.05 < pi < 0.10) hides a stretch of the fast body from it exactly when the classes do not
  overlap; with overlapping classes the p95 rises too (0.6% while the spread rises 23%), and the
  spread's lead is one of sensitivity. In finite windows, at 50 requests per window, the p95
  crosses its own threshold first in 80% of such simulated ramps; the spread does so in most
  ramps only at about 1,000 requests per window, and at 50-200 requests it crosses first about
  as often under tail growth, where it has no advantage. The production windows here hold 20 to
  about 150 requests.

## 4b. What the guarantee is worth in operation (exploratory, `experiments/production/guarantee.py`)

Written after the registered analyses, as announced in `PROTOCOL_P.md` section 5. Replaying the
fitted SIT-forecast model and tracker reproduced the committed TEST decisions exactly in all eight
production strata (FreeInference, BurstGPT and the coding agent's two 15 s models), under chained
and per-run tracking, and so did a run that saved and restored the whole detector through
`sit.checkpoint` every 6 hours (924 restores). On the
dense FreeInference stratum (`results/production/guarantee/summary.json`):

- **Long run against short run.** After 3,469 normal windows the chained error was 0.04 points
  against a Theorem 1' bound of 1.6 (1.0 with the implemented start). At 124 normal windows a day
  the bound reaches 5 points after 8.8 days and 2 points after 22. Daily false-alarm rates ranged
  from 1.3% to 8.9% (10th to 90th percentile, maximum 13.5%), and 7% of days exceeded twice the
  target. No day broke Corollary 4's block bound, which was at least 23 points for a day.
- **Wrong start.** From the top of the range the tracker under-alarmed for 35 hours (207 normal
  windows) before rejoining the calibrated trajectory (first-week false alarms 3.1% against 5.1%);
  from the bottom it over-alarmed for 4.3 hours (first week 9.9%). The asymmetry is Proposition
  5's.
- **Restarts.** Cold restarts from the CAL-B threshold every week gave 4.7% false alarms, every
  day 3.2% (the per-run tracking of HP2), against 4.96% for one tracker carried through. Each
  restart adds a constant to the bound: 44 points with daily restarts.
- **Delays and lost labels.** Labels 1 hour late changed nothing measurable; 4 hours late gave
  5.1%; a day late 5.3%, with early recall falling from 19.6% to 13.7%. Losing 30% or 70% of
  labels at random gave 4.8% and 4.7%.

## 4c. Systems (`experiments/bench.py`, `experiments/reliability.py`)

On the idle 2-vCPU host: one detector update (SIT-forecast with tracking) took a median of
19 µs (p99 50-77 µs over five repeats of 20,000 windows; maximum 4.2 ms), one request insert into
a DDSketch window about 1 µs. With 10,000 streams, each added 1.2 KiB of resident memory and a
round over all of them took 213 ms. A detector's pickled state is 1.7 KB. Rebuilding the dense
FreeInference stratum's windows with DDSketch quantiles (1% relative accuracy) changed 2.4-2.8%
of alarm decisions: close to exact, not identical.

Fault injection on synthetic streams (five seeds): a tripled request rate, clock skew, timeouts
censored at twice the SLO and restarts from checkpoints left the false-alarm rate at 5.1% (no
fault: 5.1%) and early recall at 100%; cold restarts every 30 minutes gave 4.9%. A checkpoint
restore every 30 minutes reproduced the uninterrupted decisions exactly. Losing 30% of windows left too few labels (53 normal windows per seed against
380). Requests up to 30 s late were dropped at a rate of 26% by a windower that closes windows
15 s after their end, so a deployment needs a grace period. A broken feature that pushed every
score above the range produced alarm runs of 27 windows on average, within Proposition 6's 57; a
quiet hour of scores below the range lowered the threshold by as much as Proposition 5 allows
and left 11% false alarms afterwards, while the threshold climbed back.

## 5. Cross-dataset summary

| Dataset | Source | Workload | Latency | Metric | Requests | Coverage | Eligible TEST episodes | SLO | Calibration (chained, alpha 0.05) | Early warning (spread vs level) | Main limitations |
|---|---|---|---|---|---|---|---|---|---|---|---|
| CPU testbed A (v0.1) | This project | LLM, Azure 2023 arrivals replayed | Testbed | TTFT | 80,640 | 28 runs x 20 min | 6 | 13.49 s (rule) | 10 detectors 5.1-7.6% | No difference (underpowered) | Tiny model, CPU, few episodes |
| CPU testbed B | This project | Same, denser interference | Testbed | TTFT | 69,000 | 23 runs x 20 min | 45 | 3.50 s (rule) | 10 detectors within 1.6 points (HB1 holds) | Inconclusive: 4 against 1 (p = 0.38), bound 19.2 points; the spread crossed first after 10 of 59 injected disturbances, the p95 after 16 (HB4 not supported) | Tiny model, CPU; four forecast-only episodes leave the bound at 19.2 points (two of three SLO sensitivity analyses exclude 10); sketch decisions differ 2.6% (HB5 fails) |
| FreeInference | Research gateway (Nixon et al.; HarvardMadSys) | Agentic coding LLM requests | **Production** | TTFT | 1,222,199 | 16 weeks | 107 | 12.5-47.9 s per stratum | 4.4-5.0% in the dense stratum; vacuous or weak bound in sparse ones | No detectable gain; bound 9.6 points if episodes are independent, 10.7-12.1 with day clustering; order reverses under chained tracking; static p95 as good; the spread threshold detected less than the p95 threshold (6 against 25, post hoc) | Completed requests only; filtered sessions; anonymized providers; 300 s windows |
| BurstGPT | LLM service logs (Wang et al.; HPMLL) | ChatGPT / GPT-4 API | **Production** | End to end, 1 s resolution | 5,344,021 (file 3) | 110 days | 24 | 33-44 s | 4.1-6.4% | Underpowered; split depends on the tracking rule | Length-driven latency; integer seconds; low CAL traffic |
| Coding agent | Agent service (Liu et al.; Azure Public Dataset) | GitHub Copilot agent LLM calls | **Production** | End to end per call | 9,310,255 calls | 7 days | 294 | 33.8-41.2 s per model | Within 0.37 points in Model B; Model A had 49 normal windows, errors up to 46.5 | A 10-point gain excluded pooled under the registered rule (bound 6.5 points, also with hour clusters; 12.0 by model-day bootstrap, so not across days: C6), and at 60 s over nine models (5.2) and both alternative SLOs; Model A 8 against 0 (Holm p = 0.016; 9 against 0 chained) on a day mostly in breach, at the registered SLO and width only (1 against 2, 4 against 3, 2 against 0 in the sensitivity analyses); 12.0 points with model-day clusters; static p95 and spread thresholds as good or better | Length-driven latency; one week; TEST in effect one Friday; 15 s windows |
| GenTD26 | Production cluster trace (Lin et al.; cluster-data repository) | Diffusion image serving | **Production**, anonymized | End to end, inference, loading, queue | 34,421 container samples | 23 h | -- (exploratory) | 68.8 s | -- | Not evaluable | Container samples, not requests; one day |
| RCAEval RE2 (v0.1) | Benchmark (Pham et al.) | Microservices with injected faults | Testbed | End to end | per case | OB and TT cases | per system | rule | within 0.4 points | Exploratory | Fault benchmark, not SLO labels |
| GPU study | Specified | vLLM, SGLang, two models | -- | -- | -- | -- | not executed | -- | -- | -- | No GPU run exists |

Requests for Campaign B: 23 runs x 1,200 s x 2.5 requests/s = 69,000 planned.
