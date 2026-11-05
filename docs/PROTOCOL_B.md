# Protocol for Campaign B (pre-registered)

Status: the design was committed as a draft (`bb7d872`, 2026-11-04 14:29 MST) while the one
excluded pilot run was in progress; that draft left three items open (the SLO rule in section 5,
the planned precision in section 6 and the pilot summary in section 9). **The registration is the
commit that fills those three items**, made after the pilot and before run `b-01`. Changes after
the registration go to the deviation log at the end of this file, with date, reason and what was
known at the time.

## 1. Why a second campaign

Campaign A (`docs/PROTOCOL.md`, 28 runs, `data/testbed/campaign-2026-11/`) could not answer its
primary question. At the pre-registered SLO (13.49 s, raised by build activity in two TRAIN runs,
deviation D7) the eight TEST runs held 6 eligible breach episodes; the level-only forecaster
detected all of them, so an exact McNemar test could not reject, and 0 discordant episodes of 6
still allow a 45.9% discordant share (`docs/AUDIT.md`, A3). The CAL-A runs held no eligible
episode, so configuration selection fell back to grid order (A4).

Campaign B keeps the testbed and the question and changes only what limited the answer: the
number of independent, eligible breach episodes. It is a new study with new data; Campaign A's
results stay as reported.

## 2. Question and hypotheses

Does the p90-p75 spread add early warning of p95 SLO breaches to a forecaster that already sees
the p95 level, at a false-alarm rate fixed in advance?

- **HB1 (calibration).** With the tracker carried across the TEST runs in time order, every
  detector's realized false-alarm rate on normal TEST windows is within the bound of Theorem 1
  (holds by construction), and, the informative criterion, within 3 percentage points of alpha
  for every detector at alpha in {0.01, 0.025, 0.05, 0.1, 0.2}. Reported with a run-level
  bootstrap interval.
- **HB2 (primary, confirmatory).** Under per-run tracking at alpha = 0.05, SIT-forecast detects
  early more eligible TEST episodes than SIT-level: exact two-sided McNemar test at level 0.05.
  - **HB2-equivalence (co-primary).** The spread adds no practically meaningful early warning if
    the one-sided 95% Clopper-Pearson upper bound on P(only SIT-forecast detects) is below 10
    points. Because the recall gain is at most this probability, the bound caps the gain.
  - The same two analyses on each run's first eligible episode only (episodes from different
    runs are independent), and a 95% interval for the recall difference from 2000 bootstrap
    resamples of whole runs.
- **HB2-lead (secondary).** On episodes both detect, the paired lead-time difference (Wilcoxon
  signed-rank, two-sided) and its median with a run-level bootstrap interval.
- **HB3 (secondary).** SIT-forecast against each of the eight other detectors, exact McNemar,
  Holm-corrected; threshold-free AUROC of pre-breach against normal windows with run-level
  bootstrap intervals.
- **HB4 (mechanism, confirmatory version of Campaign A's exploratory view).** For each injected
  disturbance whose preceding four windows are determined and not in breach, the first window in
  which the p95, and the p90-p75 spread, exceed their own 95th percentile over the run's normal
  windows. Under the pre-tail hypothesis the spread is first in more disturbances than the p95:
  two-sided sign test. Secondary: the same split by ramp duration (0-15 s against 30-60 s; slow
  ramps are where widening before the tail is most plausible).
- **HB5 (systems).** Replaying the TEST runs through the streaming detector with DDSketch
  quantiles (1% relative accuracy) instead of exact quantiles changes at most 1% of alarm
  decisions of SIT-forecast at alpha = 0.05. Reported as the observed disagreement rate.

## 3. Testbed and interference

Identical to Campaign A (`docs/PROTOCOL.md` section 3, after deviations D2 and D4): the same
llama.cpp build serving SmolLM2-360M-Instruct (Q8_0, 8 slots, 2 threads, continuous batching, no
prompt cache) on the same 2-vCPU VM; open-loop replay of the Azure LLM conversation trace at
exactly 2.5 requests per second, request lengths divided by 32, random-token prompts,
ignore-EOS; 1200 s runs with a 150 s warm-up; client on the same host; 1 Hz system monitor.

Only the noisy neighbor's schedule changes (`scripts/cpu_testbed/run_campaign_b.py`,
`SCHEDULE`), drawn before each run from the run's seed and saved with it:

| | Campaign A | Campaign B |
|---|---|---|
| Quiet gap between disturbances | at least 90 s, mean 150 s | at least 75 s (five windows), mean 105 s |
| Plateau | 20-90 s | 15-45 s |
| Peak intensity | 0.3-1.0 | 0.6-1.0 |
| Ramp (up and down) | 0, 15, 30 or 60 s | unchanged |
| Kinds | CPU, memory bandwidth | unchanged |
| Disturbances per run | about 3.5 | about 5 (4-6 drawn for seeds 201-223) |

Seeds 201-223 select the trace segments and schedules; they are disjoint from Campaign A's.

## 4. Runs and splits

23 runs, executed in this order (splits by time): TRAIN `b-01`-`b-04` (fit learned models, set
the SLO), CAL-A `b-05`-`b-07` (select configurations), CAL-B `b-08`-`b-09` (calibrate thresholds),
TEST `b-10`-`b-23` (used once, at the end). No run of Campaign A is used in any Campaign B fit,
selection, calibration or test.

## 5. Labels, SLO, detectors and analysis

Unchanged from Campaign A unless stated: 15 s windows, horizon H = 4, n_min = 20, labels from
measured TTFT only; the ten detectors and their grids (`experiments/registry.py`); selection on
CAL-A by early recall at alpha = 0.05 with split-conformal thresholds on CAL-A, ties to the
longer median lead, then fewer false alarms, then grid order; calibration on CAL-B by native,
split conformal, PAC (delta 0.1) and tracking (eta = 0.02B), per run and chained.

**SLO rule.** Campaign A's rule, kept by the pilot decision rule (section 9): T is the 90th
percentile of the p95 of determined windows over the four TRAIN runs. Sensitivity analyses
(reported, never primary): the 80th and 95th percentiles, and three times the median p95 of TRAIN
windows that do not overlap an injected disturbance. The operational meaning of T is reported as
its ratio to that quiet median.

## 6. Planned precision and power

`experiments/power_b.py` (exact binomial computations, independent episodes;
`results/planning/power_b.csv`) gives, for n eligible TEST episodes:

- **HB2-equivalence.** The one-sided 95% upper bound on P(only SIT-forecast) is below 10 points
  only if at most k episodes are detected by SIT-forecast alone, with k = 0 for n = 30-45, k = 1
  for n = 46-61, k = 2 for n = 62-75 and k = 3 for n = 76-89 (corrected in C1). Below n = 30
  the margin cannot be reached at all (corrected in C1); v0.1's n = 6 gives a bound of 39.3 points even with no discordant episode. If
  the spread truly never helps (P = 0), the margin is shown with certainty for n >= 30; if it
  helps in 1% of episodes, with probability 0.74 (n = 30), 0.91 (n = 50) or 0.88 (n = 60).
- **HB2 (McNemar, two-sided, level 0.05).** Power against a 10-point gain with no losses is 0.21
  (n = 40), 0.38 (n = 50), 0.56 (n = 60) and 0.82 (n = 80); against 20 points gained and 2 lost,
  0.61, 0.75, 0.85 and 0.95. Campaign B can therefore detect a large gain but is not powered for a
  10-point one; the equivalence analysis is what decides a small or absent gain.
- **Expected n.** The pilot held 4 eligible episodes in one run (section 9). Fourteen TEST runs
  project about 56, inside the k = 1 band, so one episode detected by SIT-forecast alone would
  not by itself prevent the equivalence conclusion. Episodes in one run are dependent, so the
  first-episode-per-run analysis (n = 14 at most) is reported beside every pooled one.

## 7. Exclusions and stopping

A run is excluded if the server exits or more than 1% of its requests fail with a non-timeout
error (Campaign A's rule); an excluded run is repeated once with the same seed at the end of the
campaign. All 23 runs are executed; there is no early stopping and no look at TEST outcomes before
the evaluation, which runs once after the last run.

## 8. Harness procedure

No CPU-heavy command runs while a campaign run is active (Campaign A, D7); heavy work runs only in
gaps between chunks of runs, logged in `harness_activity.log`, which is copied with the data.

## 9. Pilot (excluded)

Run `b-pilot` (seed 299, same settings as every run) is excluded from every analysis. It answers
one question: how many eligible breach episodes a run of this schedule yields under the candidate
SLO rules (`experiments/pilot_b.py`, applied to the pilot's own windows as a stand-in for TRAIN).

**Decision rule, fixed before the pilot's windows were read** (committed with this paragraph):
keep Campaign A's rule (90th percentile of determined TRAIN-window p95) if the pilot yields at
least 3 eligible episodes under it; otherwise use the 80th percentile if that yields at least 3;
otherwise extend TEST by 6 runs (seeds 222-227) and keep the 90th percentile. The operational
rule "three times the median p95 of windows outside injected disturbances" is reported as a
sensitivity analysis in every case, never as the primary rule.

**Pilot result** (`results/planning/pilot_b.json`, run 14:17-14:37 MST, no heavy work during it):
70 windows, 69 determined, 5 injected disturbances. The quiet-window median p95 was 0.39 s.

| Rule | T on the pilot's own windows | Breach windows | Episodes | Eligible |
|---|---|---|---|---|
| 90th percentile (kept) | 1.62 s (4.2 x quiet median) | 7 | 5 | 4 |
| 80th percentile | 1.25 s | 14 | 5 | 4 |
| 3 x quiet median | 1.17 s | 16 | 5 | 4 |

Every disturbance produced its own breach episode under every rule, and all but one were
eligible. The decision rule keeps the 90th percentile. **One design change follows from the
pilot's yield, not from any detector outcome:** TEST is extended from 12 to 14 runs (`b-22` and
`b-23`, seeds 222-223), so that the projected 56 eligible episodes sit inside the band where one
discordant episode still allows the equivalence conclusion (section 6). This change was made
before registration; no Campaign B run other than the pilot existed when it was made.

## 10. Reported regardless of outcome

Every cell of the evaluation; the number of eligible episodes per split; the selection outcome on
CAL-A; HB2 and HB2-equivalence whatever their result; any run excluded and why.

## Deviation log

- **C1 (2026-11-04, committed 15:07 MST in `5241b58`, correction of section 6; before run
  `b-01`).** (The entry first gave 15:20, which cannot be right: the commit that holds it is
  dated 15:07:25 and reached GitHub at 15:07:27.) The bands of k in
  section 6 came from a scan over even n only. The exact bands are k = 0 for n = 29-45, 1 for
  46-60, 2 for 61-75, 3 for 76-88 and 4 from 89 on; the 10-point margin is reachable from n = 29
  (1 - 0.05^(1/29) = 0.098), not 30. No decision depended on the boundaries: the projected n of
  about 56 lies in the k = 1 band either way. Found while writing the production protocol's
  tests (`tests/test_production.py`).
- **C2 (2026-11-04, 23:10 MST; before any TEST run was read).** Run `b-04` (TRAIN, seed 204)
  started at 17:01:59 and was cut short at about 17:04 when the host's container restarted, which
  stopped the server; section 7's rule excludes it, and it was repeated once with the same seed in
  the campaign's final chunk. The runner executes the requested runs in plan order, so the repeat
  ran first in that chunk (from 23:10:07), before `b-20`-`b-23`, rather than after them as "at
  the end of the campaign" suggests. The partial run is kept as `b-04.failed-1793859007` and is
  not analysed. The position cannot change a result: `b-04` is a TRAIN run, used only to fit
  models and set the SLO, and the evaluation runs once, after the last run.
- **C3 (2026-11-05, after the TEST read; a correction of the reporting code to match section 2,
  not a change of analysis).** Section 2 registers HB3 as SIT-forecast against "each of the
  eight other detectors", Holm-corrected. `campaign_b.py` reused the production analysis
  function, which corrects over all nine other detectors, SIT-level included, although SIT-level
  is HB2's comparison and is tested without correction. The reported Holm p-values are
  recomputed over the registered eight from the same uncorrected p-values
  (`experiments/make_tables_v2.py`, `hb3_holm`); the nine-way values stay in
  `results/testbed-b/paired.csv`. One reported value moves across 0.05: SIT-forecast against the
  static p95 threshold, Holm p = 0.047 over eight (0.0625 over nine). Found by the final internal
  review.
