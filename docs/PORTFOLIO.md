# SIT: portfolio package (separate from the paper)

> **Superseded on 2026-11-07; do not use.** Kept unchanged below as a record of an earlier
> phase. Its verbs ("built", "wrote", "implemented") predate the contribution record and
> overstate the owner's hands-on share of work an AI coding agent did; use
> `docs/portfolio/` instead (internal AI review 12, M9).

This file is for job applications and interviews. Nothing in it appears in the manuscript, and
the manuscript names no employer. Every number below is in `docs/RESULTS_V2.md` or the paper,
from committed results.

## Before you use any of this

- **Claim only what you did and can explain.** An AI system wrote most of the code and drafted
  the analyses under your direction (`paper/v2/sections/ai_use.tex`). Interviewers will probe;
  rehearse sections 3-5 until you can derive Theorem 1 and explain every table without notes.
- **Contributions to verify with your co-author** before listing the project: who proposed the
  question, who designed the testbed, who reviewed the proofs and the code, and what each of you
  will present. Write that split down and keep it consistent across applications.
- **Say "pre-registered", "production-measured" and "not executed" precisely.** The GPU study was
  not run. The production traces are public datasets, not systems you operated.

## Three résumé variants (two bullets each)

**Infrastructure / reliability engineering**
- Built and evaluated an open-source streaming monitor that warns of p95 latency-SLO breaches
  in LLM serving. It calibrates alarm thresholds online from delayed labels, takes a median of
  19 µs per window update and about 1 µs per request on a 2-vCPU host, and adds 1.2 KiB per stream
  at 10,000 streams. It checkpoints and restores bit-exactly (verified on 450 restores against
  production replays) and was tested under fault injection: surges, telemetry gaps, late data,
  clock skew, restarts.
- Ran pre-registered evaluations on public production LLM traces (1.2M and 5.3M requests, and
  9.3M coding-agent calls) and a controlled contention testbed. Adaptive calibration held all ten detectors within 0.7 points
  of every false-alarm target on the densest stream; thresholds fixed on the preceding days
  reached 68% at a 5% target on the other trace. A plain p95 threshold did as well as learned
  forecasters.

**Quantitative research / statistics**
- Designed and pre-registered a paired test, exact McNemar with a Clopper-Pearson equivalence
  bound, of whether a distribution-shape signal adds early warning to a level signal. On 107
  production breach episodes no gain was detectable; the registered bound (9.6 points) excludes a
  10-point gain only if episodes are independent, and a cluster-robust re-analysis, reported
  beside it, widens it to 12 points. A second registration built the clustering into the
  decision rule: on 294 episodes of a coding agent's calls it excluded a 10-point gain pooled, as did
  the registered 60-second and SLO sensitivity analyses. A per-model split, 8 to 0 for the shape
  signal on one model's day mostly in breach, did not survive those sensitivity analyses and is
  reported as a hypothesis, not a finding.
- Ran a pre-registered 23-run contention campaign on a CPU testbed where the cause of every
  disturbance is known. Its mechanism test, whether the spread crosses its normal range before the
  p95 after injected contention, found the p95 first at least as often (16 against 10 of 59
  disturbances, slow ramps included); its main comparison held 45 episodes, too few to exclude a
  10-point gain, and is reported as inconclusive rather than stretched.
- Paired the two simplest detectors directly (post hoc), a spread-only detector against a
  threshold on the p95: across twelve analyses of three production traces the spread never did
  significantly better. Its one large loss, on gateway-measured TTFT, came from the smoothing
  selected on development data; with the current window's spread the two tied.
- Re-derived and sharpened a long-run false-alarm guarantee for online quantile tracking with
  delayed, selective feedback. Added the alarm-storm and adaptation-speed bounds, checked them
  with property-based adversarial tests, and showed when a quantile spread can carry information
  a tail quantile lacks: only for degradations the tail quantile does not register, and in
  finite windows only at about 1,000 samples per window.

**ML systems / research engineering**
- Wrote adapters for four public production traces, with pinned revisions, checksum
  verification, causal windowing and leakage checks, and evaluated ten detectors under five
  calibration rules on each of the three with request latency. All results regenerate byte for byte from committed code.
- Specified a 164-run GPU serving study (two engines, two models, counterbalanced blocks, client
  versus server metric boundaries). Implemented its harness with a CPU stand-in engine and
  dry-run tests; it is ready to run but not yet executed.

## Architecture walkthrough (five minutes)

1. **Requests to windows.** Each request's latency is placed in the window in which it became
   observable: first token for TTFT, completion for end to end. Quantiles come from a DDSketch
   per open window, with 1% relative error and constant memory.
2. **Windows to features.** The p95 level relative to the SLO, the p90-p75 spread, lags, EWMA
   and slopes, all causal.
3. **Features to a score.** A ridge forecaster of the next H windows' peak level (or any
   baseline).
4. **Score to an alarm.** A tracked threshold. Every window decides first; the label of the
   window H back is then known, and only normal windows move the threshold, by
   `eta (alarm - alpha)`.
5. **Guarantee.** The threshold stays in a bounded range, so the updates telescope and the
   long-run false-alarm error is at most `(B/eta + H + 1)/K`. The same algebra bounds the
   adaptation speed and alarm storms.
6. **Evaluation harness.** Fit on TRAIN, select on CAL-A, calibrate on CAL-B, test once on
   TEST, with protocols committed before TEST is read.

## Ten systems questions, with short answers

1. *How do you avoid look-ahead in windowing?* Bucket by observation time, not start time. A
   window's quantiles use only requests observable before it closed. Labels are applied H
   windows late.
2. *What does a stream cost?* One sketch per open window, a few floats of feature state, H
   pending labels: constant memory, measured per stream in `results/bench/`.
3. *What happens on restart?* Restore the checkpoint: the decisions are identical. A cold restart
   resets the threshold, and the guarantee restarts with a new count.
4. *How long can an alarm storm last?* A run of false alarms on normal windows lasts at most
   `H + ceil((B/eta + alpha(H+1))/(1-alpha))` windows: 57 at the defaults, and the bound is
   attained (the first statement, `H + 1 + floor(...)`, was one window too large when the ratio
   is an integer; corrected in the remediation, `docs/PROOFS_V2.md` section 6). Windows that give no feedback (undetermined, in breach) are not covered, so on a
   sparse stream an alarm run can last indefinitely.
5. *Why is recovery slow after the detector goes quiet?* The threshold moves down by at most
   `eta alpha` per update: 1,000 updates across the range.
6. *Sketch versus exact?* Relative-error guarantee per quantile; the decision changes are
   measured, not assumed (HB5 and the production replay). Against exact SLO truth the
   sketch-backed detector lost 3 of 25 early warnings on Campaign B, because a sketch estimates an
   order statistic below the interpolated p95: label, train and calibrate with the quantile you
   will monitor.
7. *Clock skew and late data?* Requests older than the oldest open window are counted and
   dropped; the effect of skew is measured in the fault-injection suite.
8. *Client- vs server-side metrics?* Client times include network and scheduling. Engine gauges
   are server-internal. They are never mixed in one statistic.
9. *Why 5-minute windows on production data?* At 15 s almost no window held 20 requests. Width
   trades timeliness for estimation noise; it was registered with a sensitivity run.
10. *How would you run the GPU study?* Measure each engine-model block's capacity with a stated
    stop rule, freeze a pilot protocol, run blocks in Latin-square order with a fresh engine per
    run and an optional separate load-generator host, then analyse with the unchanged pipeline.
    The harness does all of this on a stand-in engine in CI; nothing has run on a GPU.

## Eleven statistics questions, with short answers

1. *Why McNemar?* Paired binary outcomes on the same episodes; only discordant pairs carry
   information. The exact test conditions on their number.
2. *How do you show "no meaningful gain"?* Bound P(only the spread model detects) with a
   one-sided Clopper-Pearson interval. The recall gain is at most that probability, so a bound
   under 10 points excludes a 10-point gain, if episodes are independent.
3. *Dependence between episodes?* They are not independent: three of five decisive episodes fell
   on one day. A design effect from the intra-cluster correlation (Kish) and a cluster bootstrap
   widen the bound from 9.6 to 9.8-12.1 points. The later coding-agent study registered the
   cluster-adjusted bound (by hour) as part of its decision rule before seeing the data; hours
   showed an estimated correlation of zero, but a bootstrap over its five model-days (post hoc,
   and unreliable with so few clusters) lifts the bound from 6.5 to 12.0 points, because one model's day mostly in breach
   held seven of the twelve decisive episodes. The registered unit of clustering decides the
   verdict, which is why it has to be fixed in advance and why the other units are reported.
4. *Multiple comparisons?* Holm within each family (nine detector comparisons, strata).
5. *Why can't the CPU campaign A answer the question?* Six episodes: even zero discordant pairs
   allow a 39-point one-sided bound.
6. *What does the calibration theorem assume?* Nothing about the data: it holds for adversarial
   scores and labels. It is a long-run statement and says nothing about recall. It is an
   adaptation of delayed-feedback adaptive conformal inference, not a new conformal method.
7. *When is it useless?* When the number of normal windows K is small: `54.75/K` is vacuous
   below K = 58 and still 45.6 points at K = 120.
8. *Why does a spread rarely help?* Along a single degradation path that moves the exact p95,
   the exact spread is a function of the p95 and adds nothing. It can add information when the
   p95 misses the degradation (a slow subpopulation hiding a body stretch) or when several
   latent factors move. In the simulated mixtures it helped only with about 1,000 requests per
   window, a number specific to those mixtures.
9. *Power planning?* Exact binomial bands for the equivalence bound and simulated McNemar power
   before any study run.
10. *Pre-registration in practice?* Protocol committed before the primary held-out outcome
    analysis; two data-quality reads of held-out latency columns came earlier and are disclosed
    (deviations P1, Q2). Choices made on development data are listed with the numbers that drove
    them. Deviations are logged with times.
11. *How do you know a baseline is fair?* Check it as hard as the method. The registered z-score
    was degenerate (its rolling standard deviation collapsed after a few undetermined windows),
    which made SIT-forecast look better than it is; corrected, the z-score was as good.

## Honest limitations to volunteer

Production traces are observational, filtered by their publishers and anonymized. Five-minute
windows replaced 15 s ones. One model-provider stream holds most production episodes. The
testbed is a small CPU model. The GPU study is not executed. The calibration guarantee is
long-run only and vacuous or weak on sparse streams. A 10-point gain is excluded only under the
registered independence or hour-cluster rules, never across days. One registered baseline was
defective. An AI system did most of the work and the reviews; the authors' own verification is
pending.
