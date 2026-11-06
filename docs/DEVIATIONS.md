# Deviations from the pre-registered protocol

Each entry: date, what changed, why, and the effect on results. An empty list means the analysis
followed `docs/PROTOCOL.md` exactly.

## D1 (2026-11-04) — add a continuous-stream variant of the tracking calibrator

**What.** In addition to the pre-registered tracking rule, which restarts from the CAL-B threshold
at the start of every test run, we also report `track-chain`: the same tracker carried across the
test runs in time order, as it would run in a continuous deployment.

**Why.** Each 20-minute run contains only about 50-70 normal windows, while Theorem 3's bound is
`(B/eta + H + 1)/K` with `B/eta = 50` at the pre-registered step size. Per run, that bound exceeds
1, so the pre-registered H1 criterion could not fail and would be uninformative. Chaining the runs
gives `K` in the hundreds, where the bound is informative. The pre-registered per-run results are
still reported, unchanged.

**When.** Decided while writing the analysis code, before any test-split result was computed.

## D2 (2026-11-04) — testbed configuration corrected after the first campaign run failed

**What happened.** The first campaign run (`conv-01`, rate 3.5 req/s, two noisy-neighbor worker
processes) entered sustained overload two minutes in, when a burst in the trace segment pushed
arrivals to about 5.7 req/s; the inference server was then killed by the kernel's
out-of-memory killer 15 minutes in (5.6 GB resident). The cause of the memory growth was
llama.cpp's host-memory prompt cache, which defaults to 8 GB and exceeded the VM's memory limit.
`conv-02` was stopped part-way. Both partial runs are kept, unused, in
`data/testbed/campaign-2026-11-aborted/`. No detector was run on any campaign data.

**What changed (all before any evaluation):**
1. `llama-server` runs with `--cache-ram 0` (host prompt cache off; resident memory now stays
   near 1 GB, recorded at 1 Hz in `sysmon.csv`).
2. Conversation-trace rate 3.5 → 2.5 req/s, so trace bursts stay below capacity without
   interference.
3. One noisy-neighbor worker instead of two; episode plateaus 20-90 s (was 30-120 s), ramps
   0/15/30/60 s (was 0/30/60/90 s), at least 90 s quiet between episodes (was 75 s). With two
   workers or longer plateaus, a single episode at 2.5-3.0 req/s created queues of 300-500
   requests that took more than four minutes to drain, so later episodes overlapped earlier ones
   and almost no breach-free windows remained.
4. The CPU-type neighbor now renormalises its matrices each iteration. Before, values overflowed
   to infinity and NaN after a few seconds; floating-point throughput on this CPU is unaffected by
   such values, so the contention was real, but the warnings flooded the log.

**Evidence.** Pilots `pilot6`-`pilot8` (excluded from all analyses) with forced episodes: with
the final settings, a strong memory-bandwidth episode raised window p95 TTFT from about 1 s to
about 32 s and recovered within about a minute of the episode ending, and a milder CPU episode
raised it to about 7 s.

**Unchanged:** run list, seeds, splits, durations, windowing, SLO rule, methods, tuning budget,
calibration rules and statistics. The code-trace rate stays at 2.2 req/s.

## D3 (2026-11-04) — analysis details the protocol left open (clarifications, not changes)

Decided while writing `experiments/make_tables.py`, before any TEST result was computed.

1. **Which tracking rule carries H2 and H3.** The pre-registered per-run rule (`track`) is the
   primary rule for the H2 and H3 tests; the chained rule from D1 is reported beside it as a
   secondary analysis.
2. **GBT in paired tests.** McNemar and Wilcoxon need one detection per episode; for the GBT
   forecaster they use training seed 0. Its metrics in the tables are the mean over the ten
   seeds, as pre-registered; the range over seeds is in `results/summary/pooled.csv` and the text
   (it is zero, see D6 item 6). The tables' brackets give every detector a Wilson interval, for
   the GBT forecaster from seed 0 (changed at about 04:40 MST from showing the seed range in the
   brackets, which looked like a zero-width confidence interval).
3. **Pooling.** False-alarm rate = total false alarms / total normal windows over the TEST runs;
   early recall = total early-detected / total eligible episodes; precision = total alarmed
   pre-breach windows / total alarmed labeled windows. Wilson intervals use the pooled counts and
   do not account for dependence between windows of one run; the run-level bootstrap in the H3
   effect sizes does.
4. **SLO sensitivity** (protocol section 2) is run at the primary `alpha = 0.05` only, with all
   methods and rules.
5. **RCAEval injection measure** (addendum A): a decision is time-stamped at the end of its
   window; "alarm after injection" means a decision time after the logged injection time; the
   delay is measured from the injection to that decision.
6. **Build-harness activity** (post hoc). The campaign shares its 2-vCPU VM with the build
   session that wrote the analysis code. CPU-heavy commands during the campaign were wrapped to
   log their start and end times; `experiments/harness_sensitivity.py` repeats the primary
   metrics without windows that overlap those intervals (plus 60 s, or until the server's queue
   drained, D7). This is a sensitivity analysis, labeled as post hoc wherever it is reported.
7. **Threshold-free score quality** (exploratory, added at about 02:20 MST, before any result):
   the AUROC of each detector's score for separating pre-breach from normal windows, with a
   bootstrap over whole runs, and its paired difference against SIT-forecast. It complements the
   matched-calibration comparison and carries no pre-registered hypothesis.
8. **Event study** (descriptive, added at about 02:30 MST, before any result): the median
   quantile profile and p90-p75 spread around eligible breach onsets, from measured latencies
   only (`results/testbed/event_study.csv`). Extended at about 04:40 MST, after the RCAEval
   detector results were known and before any testbed result, to the RCAEval TEST cases, with a
   per-offset summary: the share of episodes whose spread rose more than their p95, relative to
   each run's normal windows (`experiments/event_study.py`, `results/summary/event_study.csv`).
   Undetermined windows, and windows before the onset that are in breach (the end of an earlier
   episode), are left out; a spread below 1/1000 of the run's normal spread is floored there and
   flagged rather than dropped. It involves no detector and carries no hypothesis test.
9. **Forecaster weights** (exploratory, added at about 04:50 MST, after the RCAEval results and
   before any testbed result): SIT-forecast refit on TRAIN with its chosen configuration, its
   standardized ridge coefficients, the share of their squared norm on spread features, and the
   correlation of the current level and spread features on the rows the forecaster was fit on
   (`experiments/forecast_weights.py`). It reads only TRAIN runs and checks that their list and
   the SLO match the evaluation's.
10. **First-episode recall** (exploratory, added at about 05:00 MST, after the RCAEval results
    and before any testbed result): early recall restricted to the first eligible episode of
    each run or case (`results/summary/first_episode.csv`). Later episodes of a run can be
    repeated breaches during one ongoing disturbance (RCAEval's faults stay on until a case
    ends; more than half of its eligible episodes are such repeats), so episodes within a run are
    not independent; the McNemar tests treat them as independent, the run-level bootstrap does
    not.
11. **Discordance bound** (exploratory, same time): for SIT-forecast against SIT-level, the
    number of eligible episodes on which their early-detection decisions differ and a two-sided
    Clopper-Pearson 95% upper bound on that share, so that "no discordant episode" is reported
    with the largest disagreement rate it is compatible with. At about 08:25 MST (after the
    RCAEval results, before any testbed result) the same bound is also computed on first
    episodes only (`results/summary/first_discordance.csv`), which does not assume that
    repeated breaches within a run are independent.
12. **Injection-aligned event study** (exploratory, added at about 08:25 MST, after the RCAEval
    results were known and before any testbed TEST result was computed; prompted by the second
    adversarial review). The breach-aligned study of item 8 cannot show which statistic moves
    first after contention starts, because a breach onset is defined by the p95 itself and, on
    RCAEval, most onsets fall during a fault that is already on. This view aligns the same
    curves on the logged start of each injected disturbance (testbed: each noisy-neighbor
    episode of the TEST and REPLICATION runs; RCAEval: the fault injection of each TEST case),
    uses injections whose preceding four windows are determined and not in breach, and records
    the first window, from the one in which the injection started to eight windows later, in
    which the p95 and the p90-p75 spread each exceed their own 95th percentile over the run's
    normal windows. Under the pre-tail hypothesis the spread would become unusual first in most
    injections; the summary reports how often each did, ties and injections where neither did,
    with a two-sided sign test over the injections where one led
    (`experiments/event_study.py`, `results/summary/injection_first.csv`). No detector is
    involved.
13. **Selection ties beyond the pre-registered tie-breaks** (recorded at about 10:15 MST, after
    the testbed TEST results; a description of existing behavior, not a change). Protocol
    section 4 selects the configuration with the highest early recall on CAL-A, then the longer
    median lead time, then fewer false alarms, and says nothing about a tie on all three.
    `experiments/evaluate.py` has sorted stably since its first version, so such a tie keeps the
    first configuration in the grid order of protocol section 4. At the pre-registered SLO and
    at the harness-free SLO the two CAL-A runs held no eligible episode and every configuration
    of every detector raised the same number of false alarms on them, so every detector ran with
    the first configuration of its grid; at the 95th-percentile SLO the same held for nine of the
    ten detectors (one CUSUM configuration raised fewer false alarms), and at the 80th-percentile
    SLO CAL-A held two eligible episodes. The paper and the grid table say so (`selection_ties`
    in `experiments/make_tables.py` counts the tied grids from `results/*/selection.csv`).
14. **Reporting additions after the second review's pass B** (post hoc, about 10:15 MST, after
    the testbed TEST results; no analysis choice changed). (a) The SLO-sensitivity table also
    reports the chained tracker, so the per-run and chained orderings can be compared, and the
    CAL-A eligible episodes at each threshold. (b) The injection-aligned summary of item 12 also
    reports the injections after which both statistics became unusual (with the median paired
    lag between them) and the injections followed by an eligible breach onset within the view,
    with how many windows before that onset the p95 became unusual. (c) Paired comparisons with
    no discordant episode print no recall difference instead of a degenerate interval. (d) The
    AUROC table omits a dataset with fewer than ten pre-breach windows (the transfer runs; the
    CSV keeps it). (e) Breach-aligned medians are also exported at two and three windows before
    the onset.

## D4 (2026-11-04) — exact per-run arrival rate; transfer runs serve a second model

**What happened.** The second campaign attempt (started 01:06 MST) completed `conv-01` and
`conv-02`. `conv-01` entered sustained overload: 1,732 of its 3,787 requests (46%) timed out, and
36 of its 70 windows had p95 TTFT at the 120 s client timeout. Looking for the cause (no detector
was run), we found that the request builder rescaled trace time by the *whole trace's* average
rate instead of the chosen segment's, so the per-run mean rate ranged from 1.81 to 3.16 req/s
for the conversation runs (target 2.5) and from 2.19 to 3.21 req/s for the code runs (target
2.2). This contradicts protocol section 3.1 ("time rescaled to the target rate"). `conv-01`'s
segment ran at 3.16 req/s, close to the server's capacity, so every interference episode left a
backlog that did not drain. Because the SLO rule takes the 90th percentile of TRAIN window p95, a
TRAIN run with more than 10% of its windows at the cap would have put `T` at the cap and made
breaches impossible. The attempt was stopped during `conv-03`. Its runs are kept, unused, in
`data/testbed/campaign-2026-11-attempt2/`. (The D2 pilots `pilot6`-`pilot8` used seed 1, whose
segment ran at 3.49 req/s under the old builder, so the D2 sizing was, if anything, conservative.)

**What changed (all before any evaluation):**
1. **Exact rate.** The request builder now takes `round(rate * duration)` consecutive trace
   requests from the seeded start and rescales them to span exactly the run, so every run has
   exactly its target mean rate; relative arrival times within the segment are the trace's own
   (`tests/test_testbed_workload.py`).
2. **Transfer runs (H4) serve a second model instead of replaying the code trace.** In the code
   trace, 73% of one-second intervals have no arrival and 15-second arrival counts have a
   coefficient of variation of 1.61 (conversation trace: 0.26). At the pre-registered 2.2 req/s,
   50-68% of 15-second windows would hold fewer than `n_min = 20` requests (undetermined), while
   bursts of up to 24 req/s over 15 s exceed this server's capacity (about 4 req/s for the
   conversation mix) several times over. The code-trace runs could not produce a usable
   evaluation set on this host. The new transfer setting keeps the conversation trace, the
   interference generator and seeds 101-104, but the server runs **Qwen2.5-0.5B-Instruct**
   (Q4_K_M GGUF, Apache-2.0, SHA-256
   `74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db`) at **1.8 req/s**. The rate
   was sized by one excluded 4-minute pilot without interference (`pilot9`): at 2.5 req/s the
   server ran at 96-98% CPU and only just kept up; 1.8 req/s gives about 70% CPU busy, close to
   the main runs' 66-68%. H4 now asks whether a detector trained on one model transfers to
   another after recalibration on a single run. Run ids: `shift-01` (SHIFT-CAL),
   `shift-02`-`shift-04` (SHIFT-TEST).

**Unchanged:** the 16 main runs (seeds, rates, splits, durations), windowing, SLO rule, methods,
tuning budget, calibration rules and statistics. No detector has been run on any campaign data.
The campaign restarts from its first run as `data/testbed/campaign-2026-11/`.

## D5 (2026-11-04, about 02:15 MST) — a held-out REPLICATION set of eight more runs

**What.** Eight runs are appended to the end of the campaign: `conv-17`-`conv-24` (seeds 17-24,
SmolLM2-360M, 2.5 req/s, same interference generator), split `replication`. They run after the
transfer runs, so they are the latest in time. The analysis applies exactly the detectors,
configurations and calibration data of the TEST analysis to them (`experiments/run_eval.py`,
`retest`) and reports (a) the replication runs alone, as an independent check of the TEST
findings, and (b) TEST and REPLICATION pooled (16 runs), which roughly doubles the number of
eligible episodes for the H2 and H3 tests.

**Why.** A 20-minute run holds only a few eligible breach episodes, so eight TEST runs give the
paired tests little power; a null H2 result could not be distinguished from a small effect. The
pre-registered TEST analysis stays the primary analysis and is reported unchanged; the
replication and pooled analyses are secondary and labeled as such.

**When.** Decided at about 02:15 MST on 2026-11-04 (see the commit time), while `conv-01` of the third campaign attempt was
running, before any detector had been run on any campaign data.

## D6 (2026-11-04, about 02:30 MST) — fixes and clarifications from an independent code review

An independent review of the analysis code (by a separate AI agent that had not written it; an internal check, not independent human review, as clarified on 2026-11-06) was run
before any detector saw campaign data. It found no leakage, no off-by-one error and no flaw in
the tracker or the bound check, and raised the following, all handled before any result:

1. **SLO at the timeout cap.** If more than 10% of TRAIN windows sit at the 120 s timeout, the
   SLO rule puts `T` at the cap and breaches become impossible. `run_eval` now stops the primary
   analysis in that case, and marks an SLO-sensitivity setting or the transfer set as "not
   evaluable" instead of reporting empty results. The share of TRAIN windows at the cap is
   recorded in `meta.json`.
2. **Which windows set `T`** (clarification). Protocol section 2 says "all post-warm-up windows";
   the code uses all *determined* post-warm-up windows, because only determined windows can be
   in breach. Kept as implemented.
3. **The exclusion rule is enforced.** `load_campaign` refuses runs with more than 5% non-timeout
   errors or whose server exited during the run (now recorded by `run_one.py` for runs from
   `conv-06` on; earlier runs are checked by the error share, which a crash would exceed).
4. **Native thresholds in the transfer (H4).** The native threshold is now the one each detector
   was trained with (TRAIN, base SLO), carried over unchanged, as for every other SLO-relative
   native constant; before, the spread score's native threshold was recomputed under the new SLO.
5. **Lead-time tests.** The Wilcoxon test uses the normal approximation with tie correction
   explicitly (lead times are multiples of 15 s, so ties are common), so p-values do not depend on
   the SciPy version; Holm correction now also covers the H3 lead-time tests.
6. **GBT seeds.** At this data size scikit-learn's gradient boosting uses its random state only
   for early stopping and subsampled binning, neither of which is active, so the ten
   pre-registered seeds give identical models (checked). They are still run as pre-registered;
   the reported range is therefore zero.
7. **Pre-breach wording.** An undetermined window is labeled undetermined even when a breach
   follows; `docs/GUARANTEE.md` and the paper now say "determined, not in breach, and ...".
   Recall and false-alarm rates are unaffected.
8. **Precision wording.** Precision is alarms on pre-breach windows over alarms on normal or
   pre-breach windows (in-breach windows excluded); captions now say so.
9. **RCAEval split reading** (clarification of addendum A). "Position in alphabetical case order"
   is the 0-based position among the repetition-2 cases of the same system, sorted by case name;
   even positions are CAL-A.
10. **Time order.** The chained tracker runs over TEST runs sorted by load-start time (testbed)
    or case start time (RCAEval), so a re-run cannot silently reorder the chain.
11. **Non-finite scores.** The tracker maps `+inf` to the top of its range (alarm) instead of the
    bottom; NaN still maps to the bottom. The guarantee holds for any mapping into the range.

## D7 (2026-11-04, about 04:00 MST) — harness activity raised latency in two TRAIN runs; heavy work moved between runs

**What happened.** The build harness (tests, type checks, a check of the GBT seeds) ran on the
same 2-vCPU VM as the campaign. Its CPU-heavy commands were run at the lowest scheduling priority
and logged, on the assumption that they would not disturb the server. The first chunk of runs
shows that assumption was wrong for long commands. In `conv-02` (TRAIN) a 161 s seed check, then
20 s of tests, ran from 16 s to 197 s after load start; the server's deferred-request queue grew
to 234 requests, 79 requests (2.6%) timed out, all of them scheduled in the first 81 s and
before the run's first scheduled interference episode (189 s), and the backlog did not drain
until about 300 s. In `conv-01` (TRAIN) eight logged commands overlapped the run; two test
commands at 994-1031 s coincided with window p95 rising from about 1 s to 11-14 s during a
CPU-contention episode that had not raised it before they started. No logged command overlapped
`conv-03`, `conv-04` or `conv-05`.

**Change in procedure.** From `conv-03` on, no CPU-heavy command runs while a campaign run is
active. Heavy work (the RCAEval and synthetic evaluations, tests, document builds) runs only in
the gaps between chunks of runs; each gap is marked in `harness_activity.log`
(`--- gap after chunk N ...`) and its commands are logged as before. Only editing, reading files
and git operations happen during runs.

**Analysis.** The primary analysis is unchanged: both runs are kept (neither meets the exclusion
rule, which counts non-timeout errors and server exits, not timeouts), and the SLO is computed
from all TRAIN windows as pre-registered. Post hoc, `experiments/harness_sensitivity.py` now
(a) extends each logged interval to 60 s after its end or until the server's deferred queue has
drained, whichever is later (the `conv-02` backlog outlasted the 60 s margin), and (b) writes
`results/testbed/harness_train.csv`: the TRAIN windows this marks and the SLO rule recomputed
without them. The paper reports both SLO values next to the pre-registered SLO-sensitivity
settings. TEST, transfer and replication runs are checked by the same script; under the new
procedure they have no overlapping command.

**When.** Found and decided at about 04:00 MST on 2026-11-04, after the first chunk
(`conv-01`-`conv-05`, TRAIN and the first CAL-A run) and before any detector was run on campaign
data or any CAL-B, TEST, transfer or replication run existed.

**Addendum (2026-11-04, about 07:45 MST, before any detector was run on campaign data).** The
harness-free SLO (`slo_unmarked_s` in `results/testbed/harness_train.csv`, the 90th percentile of
TRAIN window p95 without every marked window) is well below the pre-registered one, so reporting
only its value would leave open whether the conclusions depend on the threshold the harness
inflated. Post hoc, the primary analysis is therefore also run at that threshold
(`python -m experiments.run_eval testbed --slo-harness-free --primary-alpha-only`, results in
`results/testbed-harnessfree/`): detectors are refitted and calibrated at it exactly as in the
pre-registered SLO-sensitivity runs, at alpha = 5% and on the TEST runs only. The paper reports it
as a fourth, marked column of the SLO-sensitivity table; the pre-registered analysis stays primary.
The other variant (`slo_unmarked_outside_s`, which keeps marked windows that overlap an injected
episode) is reported as a value only.
