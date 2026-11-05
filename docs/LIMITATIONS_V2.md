# Limitations of SIT v0.2

What the evidence of v0.2 cannot show, in order of how much each limit matters for the main
question (does the p90-p75 spread warn earlier than the p95?). The manuscript states the same
limits up front (`paper/v2/sections/01_intro.tex`) and where each matters.

## The main result

1. **The production result depends on how dependence is treated.** On FreeInference the
   registered Clopper-Pearson bound (9.6 points) excludes a 10-point gain only if the 107 breach
   episodes are independent. Four of the five decisive episodes fell on one calendar day (three
   in one stratum); with the design effect or a bootstrap over days the bound is 9.8-12.1 points
   (by calendar day 12.1 and 10.7, by stratum-day 12.0 and 9.8). The cluster-robust analyses
   were added after the results were seen. The coding-agent study registered a dependence
   condition in advance, clustering by hour; the estimated intra-cluster correlation over hours
   was zero (the ANOVA estimate is truncated at zero) and the bound stayed at 6.5 points, but
   dependence across hours of one day remains: over its five model-days a bootstrap gives 12.0
   points and the design effect 20.2 (post hoc). Its protocol lists a bootstrap "by day" without
   saying which clustering; by calendar day (three clusters) it gives 5.6. A bootstrap over three
   to five clusters is itself unreliable.
2. **The two coding-agent models disagree at the registered setting only.** Pooled, the
   forecasters were equivalent, also at 60 s over nine models and at both alternative SLOs. On
   Model A, whose test Friday was mostly above its SLO with breaches lasting minutes, the
   spread-aware forecaster detected 8 episodes early that the level-only one missed and none the
   other way (Holm p = 0.016; 9 against 0 under chained tracking). The registered SLO and window
   sensitivity analyses do not reproduce this (1 against 2 at the 0.8 SLO, 4 against 3 at 0.95,
   2 against 0 at 60 s). That stratum also had 49 normal TEST windows, so neither tracking rule
   is calibrated there (HP1 fails), and 7 of the 8 episodes fell on one day. Whether that day's
   breaches came from the service or from a change in the mix of calls cannot be told: its median
   call was the fastest of the week and its prompts the longest. It is a hypothesis, and a weak
   one.
3. **The direction of a small difference depends on the calibration rule.** Per-run tracking,
   the registered primary rule, realized about 3% false alarms on the dense FreeInference
   stream; under chained tracking (about 5%) the level-only forecaster detected more episodes.
   Neither difference is significant.
4. **Smaller gains are not excluded.** The 10-point margin is a judgement about practical value,
   fixed in advance; a gain of a few points is compatible with every result.
5. **One stream, or one day, dominates.** 102 of FreeInference's 107 eligible episodes come from
   one model on one anonymized provider; 274 of the coding agent's 294 come from one Friday.
6. **The simplest comparison is post hoc and depends on smoothing.** The direct pairing of a
   spread threshold with a p95 threshold, the question in its simplest
   form, is post hoc and uncorrected across its twelve analyses, and its answer on FreeInference
   depends on smoothing: the registered (smoothed) spread detector lost 6 to 25, the current
   window's spread tied 14 to 10.

## Data

7. **Observational traces.** The production traces show how detectors behave on real latency
   streams; no result attributes a slowdown to a cause, and lagged correlations with telemetry
   (GenTD26) are descriptions, not mechanisms.
8. **Filtered and anonymized releases.** FreeInference releases only completed requests and drops
   sessions whose harness could not be identified; BurstGPT records whole seconds; the
   coding-agent trace is a uniform sample of sessions from one week; providers and models are
   anonymized throughout.
9. **End-to-end latency mixes speed with response length.** Two of the three production traces
   measure end to end (Spearman 0.69-0.89 between call duration and output tokens on the coding
   agent), so a breach can come from a burst of long responses rather than a slow service.
10. **Window width.** FreeInference and BurstGPT need 5-minute windows (a registered deviation from
   15 s), which sets a 20-minute horizon. Only the coding-agent trace supports 15 s, on two models
   and on weekdays; its weekend TEST days are sparse at that width and hold 20 of its 294 eligible
   episodes.
11. **The SLO is statistical.** Each SLO is the 90th percentile of a stratum's own TRAIN-window
    p95, not a business objective; breaches are therefore frequent by construction. On the
    coding agent's Model A, TEST latency rose so far above the TRAIN-derived SLO that breaches
    were the norm (67% of Friday's determined windows).

## Testbed and systems

12. **Small CPU testbed, and too few episodes.** Campaign B uses a 360M-parameter model on a
    2-vCPU host with a synthetic noisy neighbour; the client shares the host with the server. Its
    TEST runs held 45 eligible episodes, fewer than the 56 projected, and four were detected by
    the spread-aware forecaster alone, so its primary comparison can neither detect nor exclude a
    10-point gain (bound 19.2 points); two of its three SLO sensitivity analyses exclude one. Its
    injected contention ramps over at most a minute, which may be too fast to widen the
    distribution before the tail; the mechanism test found no lead for the spread on slow ramps
    either.
13. **No GPU measurement.** The vLLM/SGLang study is implemented and dry-run tested only; no GPU
    result exists, and BurstGPT's replay mode was not run.
14. **Benchmarks are one machine.** Timings come from one idle 2-vCPU host and are reported with
    it; sketch quantiles changed 2.4-2.8% of alarm decisions on the dense production stream and
    2.55% on Campaign B's TEST runs (above the registered 1% limit), so
    a sketch-based deployment does not reproduce exact decisions.
15. **Late data are dropped.** The streaming windower drops requests that arrive after their
    window closed (26% at up to 30 s of lateness in the fault-injection study); deployments need a
    grace period.

## Theory

16. **Long-run only.** The calibration guarantee bounds a long-run average: on the dense stream it
    reaches 5 points only after about 9 days of traffic, and no single day is covered (daily
    false-alarm rates ranged from 1.3% to 8.9%, 10th to 90th percentile).
17. **Vacuous on sparse streams.** Below 58 normal windows the bound says nothing; at 120 it is
    45.6 points. The coding agent's Model A (49 normal TEST windows) shows it: chained errors
    reached 46.5 points. Undetermined windows give no feedback, so even the alarm-run bound fails
    there.
18. **Nothing about recall or lead time.** A score of pure noise satisfies the same bound.
19. **Sufficient, not necessary.** The mixture analysis gives conditions within its models under
    which a spread can carry information the p95 lacks; it is not a characterization of every
    latency process.

## Process

20. **AI-produced work.** An AI system wrote the code, ran the experiments and drafted the text
    under the author's direction; the internal reviews are by other AI instances. The items marked
    **[human]** in `REVIEW_V2.md`, `PROOFS_V2.md`, `NOVELTY.md` and `TODO_VERIFY.md` need a person.
21. **Provenance rests partly on local clocks.** The order of the Campaign B pilot rule and the
    pilot's result rests on local commit times (audit A23); one pre-registration statement was
    broader than the facts (deviation P1).
