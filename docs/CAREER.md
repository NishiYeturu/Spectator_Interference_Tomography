# Career assets

> **Superseded on 2026-11-07; do not use.** Kept unchanged below as a record of an earlier
> phase. Its verbs ("built", "wrote", "implemented") predate the contribution record and
> overstate the owner's hands-on share of work an AI coding agent did; use
> `docs/portfolio/` instead (internal AI review 12, M9).

How to present this project. Every number below is produced by a script in this repository and
can be re-derived with `make reproduce-all`; if a number is not in this file, do not quote it.

<!-- BEGIN:career-numbers -->
## Numbers you can quote

Generated from `results/summary/numbers.csv` by `python -m experiments.fill_docs`; each has the
script and file behind it in `paper/CLAIMS.md`.

- **Scale.** 28 testbed runs of 20 minutes (80,640 LLM requests, 98
  injected interference episodes) plus 90 + 90 public benchmark cases; ten
  detectors, five calibration rules, five false-alarm targets, every cell reported.
- **Calibration that holds on real traffic.** Carried across a benchmark's test cases
  (2,322 and 2,208 breach-free windows), the delayed-feedback tracker kept every
  detector's realized false-alarm rate within 0.2 and 0.4
  percentage points of its target, at every target; thresholds fixed after calibration landed
  anywhere from 4.9% to 7.9% for a 5% target, and default thresholds from
  0.1% to 9.4%.
- **The hypothesis that failed.** The pre-tail spread changed no early-warning decision on any of
  the 21 + 35 eligible benchmark episodes under per-case tracking (a
  discordant share above 6.4% is ruled out at 95%); threshold-free AUROC difference
  -0.003 [-0.009, +0.001] and
  +0.000 [-0.002, +0.002].
- **Why the shape adds little.** For proportional slowdowns the p95 has
  1.5-2.5 times the signal-to-noise ratio of the spread, so the spread
  needs 2.2-6.4 times as many requests per window (Bahadur
  representation; 5 latency models); on the testbed the p95 itself became unusual
  inside the warning window before the breaches that followed an injection.
- **The strong simple baseline.** Under the same 5% false-alarm target and per-run tracking, a
  threshold on the window's own p95 was never more than 1 episode behind the
  best detector on the testbed, and it warned early for 57.1% of Train Ticket
  episodes against 37.1% for the ridge forecaster.
- **Cost.** 36 microseconds per window update and 1,282 bytes of state
  per stream.

## Resume bullets

Pick the one that matches the role; keep the numbers exactly as written.

- **Software engineering.** Built an open LLM-serving testbed (llama.cpp, open-loop replay of a
  production trace, seeded noisy-neighbor contention, 1 Hz telemetry) and a streaming
  early-warning monitor in Python with constant memory per stream (36 µs per
  update); ran a 28-run, 80,640-request pre-registered campaign with a
  reproducible pipeline that regenerates every number in the paper.
- **Machine learning.** Designed a delayed-feedback conformal calibration layer with a
  distribution-free false-alarm guarantee and showed, in a pre-registered comparison of ten
  detectors under the same calibration, that carried across runs it held every detector at
  5.1-7.6% false alarms for a 5% target on real LLM traffic while thresholds
  fixed after calibration reached 40.1%; reported the headline hypothesis as
  unsupported.
- **Quantitative research.** Tested whether distribution shape predicts tail-latency breaches,
  with exact McNemar tests, Holm correction, Clopper-Pearson bounds and a cluster bootstrap; found
  no added signal, stated how large an effect the data could still hide, and showed with an
  asymptotic efficiency argument why proportional slowdowns leave the shape statistic little to
  add (2.2-6.4x sample cost).
- **Finance-facing.** Calibrated alarm thresholds so that the realized alarm rate matches a
  chosen target on non-stationary data (the requirement a risk limit's exceedance rate faces in
  backtesting); the realized rate stayed within 2.9 points of target where
  thresholds fixed after calibration missed it by up to 35.1.

## Blurb (two sentences)

SIT asks whether a server's latency distribution widens before its tail breaks a service-level
objective, and answers with a pre-registered experiment on a real LLM-serving testbed and a
public benchmark. The widening did not measurably help, but the calibration layer did: carried
across runs, it held false-alarm rates within 2.9 points of target on real LLM
traffic, where thresholds fixed after calibration missed by up to 35.1.

## 60-second pitch

"LLM services promise latency targets, and on shared machines neighbors break those promises
without warning. A popular idea says you can see it coming: the latency distribution should
widen before the tail crosses the line. I tested that properly. I built a real serving testbed
with controlled interference, wrote down the hypotheses and tests before running anything, and
compared ten detectors at the same false-alarm rate, which needed a new calibration layer with a
guarantee that holds on any data. The result: in this setting the widening added nothing
measurable, because the p95 itself rose inside the warning window, and a short efficiency
argument shows why shape adds little under proportional slowdowns. What does work is the
calibration: it kept false alarms within 0.2 percentage points of target on a
public benchmark, where the detectors' default thresholds landed anywhere between
0.1 and 9.4 percent false alarms. Everything, including the
failed hypothesis, is reproducible from the repository."

## LinkedIn post

I spent the last stretch testing a common intuition about tail latency: that a service's latency
distribution widens before its 95th percentile breaks the objective, so you can warn early.

What I did:
- built an LLM-serving testbed with injected noisy-neighbor contention (28 runs,
  80,640 requests) and used a public microservice benchmark as a second check;
- pre-registered the hypotheses, splits and statistical tests before running anything;
- compared ten detectors under the same false-alarm target, using a delayed-feedback
  calibration layer whose long-run false-alarm rate is guaranteed for any data sequence.

What I found: in this setting the widening added no measurable early warning (the p95 itself rose
inside the warning window, and under proportional slowdowns adding the spread to the p95 gains at
most 3.7% in effective sample size), a calibrated threshold on the p95 itself is a strong
baseline, and calibration is what makes alarm rates predictable. The test had few breach
episodes, so it cannot rule out a moderate effect.

Paper and code: [link once public]. Joint work with Sreenishanth Yeturu.
<!-- END:career-numbers -->

## One-line summary

Built and pre-registered an open, reproducible evaluation of early-warning monitors for
tail-latency SLO breaches in LLM serving: a real inference testbed with injected noisy-neighbor
interference, ten detectors under the same calibrated false-alarm target, and a delayed-feedback
threshold whose long-run false-alarm rate is provably controlled under arbitrary drift.

## Interview questions and answers

These are the questions a strong interviewer will ask. Know every answer without notes.
Check the numbers against the block at the top before quoting any of them.

1. **What problem does SIT solve?** An LLM service promises a p95 latency target per 15-second
   window. On shared machines, neighbors slow it down without warning; a standard SLO alert fires
   only after the breach. SIT tries to warn up to a minute before, with a false-alarm rate the
   operator chooses in advance.

2. **Why separate the score from the threshold?** Any detector warns earlier if you lower its
   threshold, so comparing detectors at their own thresholds is meaningless. Giving every score
   the same calibration layer makes the comparison fair (one false-alarm target for all) and isolates
   what the score contributes.

3. **What exactly is guaranteed?** Only the long-run false-alarm rate on windows that turned out
   breach-free: after `K` such windows it is within `(B/eta + H + 1)/K` of the target, for every
   possible data sequence. Nothing about recall or lead time; those are measured. With our step
   size the bound is `55/K`, so it only bites after a few hundred normal windows.

4. **Why not ordinary conformal prediction?** Split conformal needs exchangeable data. Latency
   streams are autocorrelated and drift with load and interference, so its guarantee does not
   apply; we report its realized false-alarm rate instead of claiming it.

5. **Why is the feedback delayed, and how is that handled?** Whether a window was "normal"
   depends on whether a breach follows within the horizon, so the label is known only `H`
   windows later. The tracker updates on that delayed label; the delay adds the `H + 1` term to
   the bound. The detector computes the labels itself from the p95 values it has already seen, so
   it needs no external feedback in deployment.

6. **How do you avoid label leakage?** Labels come from measured latencies only: never from a
   detector's internals and never from the interference log. An earlier version of this project
   reported r = 0.995 between its score and latency in a simulator that generated latency from the
   same inputs as the score, so the correlation was built in. Auditing that is why labels and
   scores are now kept strictly apart.

7. **Why pre-register?** With ten detectors, five calibration rules and five false-alarm levels,
   there are hundreds of numbers to choose from after the fact. Fixing the hypotheses, splits,
   tuning budgets and tests before running anything, and logging every deviation with its date
   and reason, means the reported comparison is the one that was planned.

8. **What went wrong during the experiment, and what did you do?** Twice the campaign had to be
   stopped and restarted before any detector ran. The first time, the inference server was killed
   by the out-of-memory killer (an 8 GB prompt cache by default). The second time, checking the
   first run's data showed half its requests timing out; the cause was a bug in the load
   generator that let each run's arrival rate drift up to 30% from the target. Both fixes are
   documented as deviations, the broken runs are kept, and nothing was analyzed from them. A
   third problem was subtler: the analysis code was being written on the same 2-vCPU machine,
   and although heavy commands ran at the lowest CPU priority, a long one at the start of a
   training run overloaded the server and timed requests out before any planned interference.
   The fix was procedural (no heavy work while a run is active), the two affected training runs
   were kept because the pre-registered exclusion rule did not cover them, and a sensitivity
   check reports what the SLO would have been without the affected windows (deviation D7).

9. **Why did you replace the code-trace workload?** In that trace, 73% of one-second intervals
   have no requests and 15-second counts vary with a coefficient of variation of 1.6. At the
   planned rate more than half the windows would have had too few requests to estimate a p95,
   while bursts overloaded the server several times over. A transfer test to a different model
   on the same trace answers the same question (does a detector carry over after recalibration?)
   and is closer to what operators face when they upgrade a model.

10. **Explain the efficiency argument.** For a proportional slowdown of a location-scale latency
    distribution, the Bahadur representation gives the asymptotic signal-to-noise ratio of any
    sample quantile statistic. Evaluated for normal, exponential, gamma and log-normal models,
    the p95 itself has 1.5 to 2.5 times the signal-to-noise ratio of the p90 minus p75 spread,
    so the spread needs 2.2 to 6.4 times as many requests to see the same slowdown. The ablation
    asks something sharper, what the spread adds to a model that already has the p95: from the
    same joint covariance, the best combination of the two gains at most 3.7% in effective sample
    size (`results/theory/efficiency.csv`). A precursor can still help if contention changes the
    *shape* of the distribution, which is the empirical question.

11. **How is the streaming implementation efficient?** Per stream: one quantile sketch for the
    open window (DDSketch, 1% relative accuracy, bounded buckets), a few lagged features and the
    pending alarms of the last `H` windows. Memory and time per window are constant in the
    request rate and stream length.

12. **What statistics did you use and why?** Exact McNemar tests for paired early detection
    (each episode is detected or not by both detectors), Wilcoxon signed-rank for paired lead
    times, Holm correction across the eight baseline comparisons, Wilson intervals for
    proportions, and a bootstrap over whole runs for differences in recall, because windows
    within a run are dependent.

13. **What does this not show?** No GPU serving, no real co-tenants, one host, small models,
    one window length and horizon, no deep sequence models. The GPU replication is scripted but
    has not been run.

14. **How would you deploy it?** Run it beside an existing metrics stack: the Prometheus adapter
    turns latency histograms into window summaries; fit the forecast on a few hours of history;
    calibrate on recent breach-free windows; let the tracker adapt online. Alerts go to the
    on-call with the forecast peak level, so they are interpretable.

15. **How did you use AI tools?** Answer this accurately; interviewers will probe it. The
    accurate version for this project: I specified the study (the question, the hypotheses, the
    constraints and the requirement to pre-register), and an AI coding assistant wrote most of
    the code, ran the campaign and the analyses, and drafted the paper from that specification,
    logging every decision and deviation. The paper discloses this, and the assistant is not an
    author. Before you add "and I reviewed every line and can defend every result", make it
    true: read `docs/PROTOCOL.md`, `docs/DEVIATIONS.md`, `src/sit/calibrate.py`,
    `experiments/evaluate.py` and the paper until you can answer questions 1-14 without notes
    and re-run `make reproduce-smoke` yourself.

16. **Your main hypothesis failed. Is the project a failure?** No: the question was whether the
    spread helps, and in this setting the answer is no, consistently: at every SLO threshold on
    the testbed and on the public benchmark the two forecasters disagreed on at most one episode,
    and in the raw latencies the p95 itself became unusual inside the warning window before every
    testbed breach that followed an injection. Say up front what the testbed could not show: the
    pre-registered test had only a handful of breach episodes, and the no-spread forecaster
    already warned for all of them, so the test could not have come out positive; it does not
    rule out a large effect (the benchmark bounds it more tightly). Say also that the SLO rule may
    have been inflated by my own build activity (D7). Because the hypotheses and tests were fixed
    in advance, the negative result is credible, and the calibration layer that made the test
    fair is useful on its own: carried across runs, it kept false-alarm rates within a few points
    of target on real LLM traffic where thresholds fixed after calibration missed by more than
    ten points for several detectors.

17. **Why did the plain p95 threshold do so well?** A breach is defined by the p95 crossing the
    objective, and in the minute before a breach the p95 usually rises toward it; once its
    threshold is calibrated to the same false-alarm rate as everything else, that direct signal is
    hard to beat. On the testbed the forecasters tied with it at the pre-registered threshold (and
    the order at the top changed with the threshold and the tracker); on the public benchmark they rank
    windows slightly better on average (AUROC) but warned less often on one application, because
    early recall at a 5% budget depends only on the top of the normal-score distribution; a
    likely reason is that they smooth the last-minute rise.

18. **Couldn't the tracker hit its target by alarming at random?** Yes, the guarantee allows that,
    which is why it is never presented as evidence of usefulness. Usefulness is recall and lead
    time at the common target, which are measured and reported for every detector. Random alarms
    at a 5% rate would warn for roughly one episode in five (at least one alarm among an
    episode's four warning windows); the calibrated level and forecast scores do clearly better,
    while on the public benchmark the rolling z-score does not.

## Numbers you must not quote

These come from earlier versions of the project and are withdrawn (`docs/V1_AUDIT.md`, A1-A7).
If any of them is on a resume, poster or application, replace it with a number from this file.

- A1 "interference score correlates with p95 at r = 0.995" (circular: the simulator generated
  latency from the same variables the score was computed from).
- A2 "62% reduction in false-positive bias" (no code, data or baseline survives).
- A3 "0 catastrophic events across 90,000 simulations" (a threshold inside the simulator).
- A4 "70.7% lower p99 and 59.7% lower CVaR99 than random placement" (simulation-internal).
- A5 "calibrated against published Triton, Redis and gRPC data" (parameter fitting, not
  validation).
- A6 "45-90 s lead time" (synthetic scenarios with known bugs).
- A7 "ablation F1 = 1.0 without the pre-tail signal" (a broken harness).
