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
2. **The two coding-agent models disagree at the registered setting only.** Pooled, a 10-point
   gain was excluded under the registered rule (independent episodes, and UTC hours as clusters),
   also at 60 s over nine models and at both alternative SLOs; with model-day clusters it was not
   (item 1). On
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
6. **One registered baseline was defective (found in the remediation).** The registered z-score's
   rolling standard deviation collapses to its 1e-6 floor after three undetermined windows in a
   row, so SIT-forecast's significant wins over it are artifacts; a corrected z-score was never
   significantly behind or ahead of SIT-forecast on any source (post hoc,
   `results/remediation/zscore.json`). The other level baselines standardise with fixed TRAIN
   statistics and do not share the defect, but no person has reviewed their implementations.
7. **The simplest comparison is post hoc and depends on smoothing.** The direct pairing of a
   spread threshold with a p95 threshold, the question in its simplest
   form, is post hoc and uncorrected across its twelve analyses, and its answer on FreeInference
   depends on smoothing: the registered (smoothed) spread detector lost 6 to 25, the current
   window's spread tied 14 to 10.

## Data

8. **Observational traces.** The production traces show how detectors behave on real latency
   streams; no result attributes a slowdown to a cause, and lagged correlations with telemetry
   (GenTD26) are descriptions, not mechanisms.
9. **Filtered and anonymized releases.** FreeInference releases only completed requests and drops
   sessions whose harness could not be identified; BurstGPT records whole seconds; the
   coding-agent trace is a uniform sample of sessions from one week; providers and models are
   anonymized throughout.
10. **End-to-end latency mixes speed with response length.** Two of the three production traces
   measure end to end (Spearman 0.69-0.89 between call duration and output tokens on the coding
   agent), so a breach can come from a burst of long responses rather than a slow service.
11. **Window width.** FreeInference and BurstGPT need 5-minute windows (a registered deviation from
   15 s), which sets a 20-minute horizon. Only the coding-agent trace supports 15 s, on two models
   and on weekdays; its weekend TEST days are sparse at that width and hold 20 of its 294 eligible
   episodes.
12. **The SLO is statistical.** Each SLO is the 90th percentile of a stratum's own TRAIN-window
    p95, not a business objective; breaches are therefore frequent by construction. On the
    coding agent's Model A, TEST latency rose so far above the TRAIN-derived SLO that breaches
    were the norm (67% of Friday's determined windows).

## Testbed and systems

13. **Small CPU testbed, and too few episodes.** Campaign B uses a 360M-parameter model on a
    2-vCPU host with a synthetic noisy neighbour; the client shares the host with the server. Its
    TEST runs held 45 eligible episodes, fewer than the 56 projected, and four were detected by
    the spread-aware forecaster alone, so its primary comparison can neither detect nor exclude a
    10-point gain (bound 19.2 points); two of its three SLO sensitivity analyses exclude one. Its
    injected contention ramps over at most a minute, which may be too fast to widen the
    distribution before the tail; the mechanism test found no lead for the spread on slow ramps
    either.
14. **No GPU measurement.** The vLLM/SGLang study is implemented and dry-run tested only; no GPU
    result exists, and BurstGPT's replay mode was not run.
15. **Benchmarks are one machine.** Timings come from one idle 2-vCPU host and are reported with
    it; sketch quantiles changed 2.4-2.8% of alarm decisions on the dense production stream and
    2.55% on Campaign B's TEST runs (above the registered 1% limit), so
    a sketch-based deployment does not reproduce exact decisions. Against exact SLO truth on
    Campaign B (post hoc), the sketch-backed detector lost 3 of the exact detector's 25 early
    warnings and gained none, because a sketch estimates an order statistic, not the
    interpolated p95 the labels use.
16. **Late data are dropped.** The streaming windower drops requests that arrive after their
    window closed (26% at up to 30 s of lateness in the fault-injection study); deployments need a
    grace period.

## Measurement semantics (post hoc checks)

- **Timestamps.** The coding-agent trace's timestamp is read as the call's end, an inference from
  call order that the publisher has not confirmed; read as the start, early recall about halves
  and the comparison's conclusion stands.
- **Whole seconds.** BurstGPT's times are whole seconds; placing every request 1 s or 2 s later
  leaves it underpowered.
- **The 1% target.** With fewer CAL-B normal windows than the split-conformal rank needs (99 at
  1%), a tracker starts at the top of its range; 9 of 10 Campaign B trackers never came down to
  their calibration scores during TEST, so HB1's 1% criterion held without the tracker adapting.

## Theory

17. **Long-run only.** The calibration guarantee bounds a long-run average: on the dense stream it
    reaches 5 points only after about 9 days of traffic, and no single day is covered (daily
    false-alarm rates ranged from 1.3% to 8.9%, 10th to 90th percentile).
18. **Vacuous on sparse streams.** Below 58 normal windows the bound says nothing; at 120 it is
    45.6 points. The coding agent's Model A (49 normal TEST windows) shows it: chained errors
    reached 46.5 points. Undetermined windows give no feedback, so even the alarm-run bound fails
    there.
19. **Nothing about recall or lead time.** A score of pure noise satisfies the same bound.
20. **Sufficient, not necessary.** The mixture analysis gives conditions within its models under
    which a spread can carry information the p95 lacks; it is not a characterization of every
    latency process.

## Process

21. **AI-produced work.** An AI system wrote the code, ran the experiments and drafted the text
    under the author's direction; the internal reviews, and the remediation after the external
    audit, are by AI instances as well. None of this is independent human review. The items in
    `docs/AUTHOR_CHECKLIST.md` (and those marked **[human]** in `REVIEW_V2.md`, `PROOFS_V2.md`,
    `NOVELTY.md` and `TODO_VERIFY.md`) need a person.
22. **Provenance rests partly on local clocks.** The order of the Campaign B pilot rule and the
    pilot's result rests on local commit times (audit A23); two pre-registration statements were
    broader than the facts (deviations P1 and Q2), and one registration-table count was taken on a
    grid 110 s off (Q3; `docs/DATA_ACCESS.md`). The request tables of FreeInference were read by
    column and are not checksum-verified against the source (`docs/DATASETS.md`).
23. **Exact regeneration needs the authoring environment.** With newer libraries every decision,
    count and reported number reproduces, but pandas 3.1 parses some of the testbed's epoch times
    one unit in the last place differently from pandas 3.0, so per-window floats of Campaign B
    differ; byte identity needs `requirements-authoring.txt` and the authoring machine's CPU type
    (finding N42).
24. **Near-chance detectors on the coding agent.** On Model B, which holds three quarters of the
    coding agent's episodes, both forecasters' alarms were barely more frequent before breaches
    than on normal windows (ratio 1.3-1.4, AUROC 0.61), so the trace's registered exclusion of a
    10-point gain compares detectors that barely anticipate breaches (review E, W1).
25. **The testbed did not produce the intuition's mechanism.** Its contention slowed requests in
    proportion and then overloaded the queue; no source exercised a body stretch under a slow
    subpopulation. A planted spread lead was detected (positive control), but widenings of
    4-7% of the spread were not (review D3, E-W4).
26. **Splits not in time order on Campaign B.** The repeated TRAIN run b-04 was recorded after ten
    TEST runs and moves the SLO from 4.05 s to 3.50 s; the production strata were admitted by
    TEST-period traffic (review D8).
27. **Registration is verifiable only from the project's own repository.** No third-party
    timestamp exists (review E, W8; `docs/AUTHOR_CHECKLIST.md` section 6a).

