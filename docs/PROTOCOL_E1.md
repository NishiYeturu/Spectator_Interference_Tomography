# Protocol E1: acting on an early warning in a live loop (local cluster)

**Status.** A new experiment of the production-systems phase, written before any of its episodes
ran (this file's commit is earlier than the first E1 record). It is **not** one of the paper's
registered studies and does not test their hypotheses; it is post hoc to them and is labelled so
wherever it is reported. It is a small engineering pilot: its purpose is to show the closed loop
working (measurement, detection, decision, bounded action, verification, outcome) and to measure
what each trigger policy does on one controlled fault, not to establish that one policy is
better in general.

## Question

When a best-effort neighbour gradually takes memory bandwidth and CPU from an LLM server, does
pausing the neighbour on the SIT early warning reduce the number of slow or failed requests,
compared with pausing it on the conventional alerts, and at what cost in false triggers?

## Setting

The local kind cluster as deployed (`deploy/k8s/overlays/kind`, `KIND_NETPOL=kube-router`), on
one two-vCPU host; synthetic load from `deploy/k8s/testing/loadgen.yaml` (Poisson, 0.5 requests
per second through the gateway, 4:1 to `chat/stable` and `chat/canary`); measured stream
`chat/stable`; TTFT SLO 2 s at 95% (`deploy/config/slo.yaml`); 60 s windows.

**Fault.** `batch-cpu` scaled from 0 to `K` replicas at the episode's start; each replica runs
`sit noise --mode membw --ramp 240 --intensity 1.0` (duty cycle rising to 100% over 4 minutes).
`K` is set from the pilot, drill 1 (`results/drills/cpu-saturation/`), before any E1 episode: the
smallest `K` in {2, 3, 4} that drove the stable stream's window p95 TTFT above 2 s in the pilot,
or 4 if none did. The fault lasts 10 minutes unless mitigated.

**Mitigation.** The existing bounded action `pause-batch-tier` (scale `batch-cpu` to 0), in
`enforce` with an authorization written for the experiment and expiring with it.

## Arms

| Arm | The action triggers on (chat/stable, severity ticket or higher) |
|---|---|
| A0 none | nothing (the action is in `observe`) |
| A1 conventional | `TailLatencyBreach`, `TTFTBurnRate`, `LatencyBurnRate` (the committed trigger) |
| A2 SIT | `SITEarlyWarning` only |
| A3 both | any of the above |

## Detector

Fitted on this platform's own windows (`sit export-windows` from the monitor's outputs file, then
`sit fit`): SIT-forecast, horizon 3 windows, `n_min` 20, SLO 2 s on the window p95 TTFT, width
60 s, delayed-feedback tracking calibration at the defaults of `sit fit`. Training data: three
training episodes T1-T3, run exactly like A0 (no action), each followed by a quiet period;
fitted on T1-T2 with their quiet periods, calibrated on T3 with its quiet period. No evaluation
episode is used for fitting or calibration. The detector is loaded into a monitor started from
an empty state (the previous state is backed up first: a running monitor does not attach a new
detector to existing streams), so all evaluation arms run on the same state history.

## Episodes and order

One episode: a steady-state check (no fast alert or page on `chat/stable` for three samples,
at most 15 minutes), the fault at `t0`, the arm's policy active until `t0 + 15 min`, then the
fault removed if still present and a quiet period of at least 10 minutes. Evaluation: two blocks,
each with the four arms in an order drawn with `random.Random(20261107)`; if time allows only
one block, the second is not run and that is reported.

## Outcomes

Primary, per episode: the number of `chat/stable` requests counted **bad by the TTFT SLO**
(slower than 2 s, or timed out) in the windows that start in `[t0, t0 + 15 min)`, from the
engine's window records (`slo.ttft.bad`), plus the requests counted bad by the availability SLO
in the same windows.

Secondary: seconds from `t0` to the first applied `pause-batch-tier` (from the audit log); whether
`TailLatencyBreach` fired; the number of SIT early warnings and of actions in the quiet periods
(false triggers per hour of quiet); the window p95 TTFT trajectory.

## Analysis

Report every episode, including failed or aborted ones, in a table. Per arm: the mean and the
range of the primary outcome and of the time to mitigation; within each block, the differences
A2 - A1 and A3 - A1. With at most two episodes per arm, no test of significance is run and no
claim of superiority is made; the result is described as what happened in these episodes.

## Stopping and deviations

An episode is aborted (and reported as aborted) if the monitor or Prometheus is down for more
than a minute, a model server restarts for a reason other than the fault, or the host is used
for other work during the episode. Any departure from this protocol is listed below with its
time and reason before the analysis is written.

## Amendments before the first episode (2026-11-07, 06:35-07:08 UTC)

Made after the protocol's commit and before any E1 episode (training or evaluation) ran; each
follows from a problem found while preparing the experiment.

1. **The pilot.** The first attempt at drill 1 (06:17-06:25) was stopped before its fault
   (`results/drills/superseded/README.md`): its drill authorization had put every action in
   `enforce`, and `rollback-canary` removed the canary, so the stable server took all the
   traffic. The pilot is the next complete run of drill 1, which authorizes only
   `pause-batch-tier`. The rule for `K` is unchanged.
2. **One stable model server.** The autoscaler of `llm-stable` could add a second replica, a
   third CPU-bound llama.cpp server on two vCPUs, which changes the conditions between
   episodes (review 09, defect 6). The kind overlay now fixes its maximum at one replica for
   the pilot and every episode.
3. **The canary stays up.** `rollback-canary` stays in `dry_run` in every arm, so the 4:1
   split of the traffic holds throughout (the runner only changes `pause-batch-tier`).
4. **"Other work" on the host.** The abort rule's "the host is used for other work" means
   builds, test suites, benchmarks or other CPU-heavy commands; reading and editing files, git
   and the monitoring queries of the runner are not. Each episode record carries the host's
   1-minute load average every 10 s (`host_load`) and the commit and image digests it ran
   (`build`), so any interference is visible in the data.
5. **The build.** The pilot and the episodes run on commit `734586a` (image
   `sit:eb67c9d8d35b`, deployed 06:51 UTC) with the fixes of the first review wave
   (verification of the observed state, durable kill switch, inputs validated before the
   journal, start-up grace, bounded gateway bodies, probe timeouts), not on the build in place
   when the protocol was written.
6. **Every request generates its token budget.** Under the load as written, about a third of
   the completions ended with no token, so the stable stream had a median of 16 TTFT samples
   in 24 requests per window and only 20% of its windows had the `n_min` of 20 samples needed
   for a window p95 (measured on the last 30 windows before this amendment): most windows could
   be judged neither by `TailLatencyBreach` nor by the detector. The load generator now sends
   `ignore_eos` (`--ignore-eos`), so every request generates its 24 tokens and has a first
   token. The rate, the split and `n_min` are unchanged. The second attempt at the pilot
   (06:35-06:47, before its fault) was stopped for this change.

7. **The pilot and a check of the chosen fault (07:07 UTC).** The pilot (drill 1,
   `results/drills/cpu-saturation/`, K = 2) drove the stable stream's window p95 TTFT to at
   most 1.77 s, below 2 s (`results/experiments/e1/pilot.json`), so the rule gives K = 4.
   The rule never observes K = 4, and an experiment whose fault does not breach the SLO cannot
   compare trigger policies, so one fault-only check at K = 4 is run before the training
   episodes (`e1.py check`: the same steady-state rule, ramp and 10-minute fault, every action
   in its committed mode, `results/experiments/e1/check-k4.json`). Decided before the check:
   if some window's p95 exceeds 2 s, the experiment runs as designed at K = 4; if none does,
   the load generator's rate rises from 0.5 to 0.8 requests per second for the experiment (the
   split and everything else unchanged) and the check is repeated once at K = 4; if that also
   fails, E1 is reported as not runnable on this host and no episode is run. (Before the check,
   kube-state-metrics was redeployed to also export ReplicaSets; nothing on the serving or
   monitoring path changed.)

   **Outcome of the check (07:07:47-07:17:52 UTC, `check-k4.json`).** At K = 4 the stable
   stream's window p95 TTFT stayed at or below 1.67 s, and one request in the ten fault windows
   was bad by the TTFT SLO. By the rule above, the load generator's rate was raised to 0.8
   requests per second (`deploy/k8s/testing/loadgen.yaml`) and the check repeated once at
   K = 4 (`check-k4-rate0.8.json`).

   **Outcome of the repeated check (07:22:44-07:32:49 UTC).** At 0.8 requests per second two
   of the eleven windows exceeded 2 s (3.29 s at 07:25 and 2.08 s at 07:29) and nine requests
   were bad by the TTFT SLO, so E1 runs as designed at K = 4 with the load generator at 0.8
   requests per second.

## Deviations

1. **The detector's deployment needed a second attempt (08:58-09:05 UTC).** The step that backs
   up the monitor and restarts it from an empty state stopped before deleting anything: both pods
   of its backup job were refused a connection to the monitor one second after they started (the
   failure recorded as AUDIT_V3 I27). The runner now tries the backup job up to three times and
   never deletes the state without a completed backup. Nothing about the training episodes, the
   fitted detector or the evaluation changes.
2. **Episode B1-A1 was started twice (10:00:17 and 10:00:51 UTC).** The second evaluation call
   was first started as a detached process, which the session's tooling can stop without notice;
   it was stopped at 10:00:36, 19 s after the episode's start, during its steady-state check (the
   batch tier was still at zero replicas: no fault had been injected, and no record was written),
   and started again as a tracked job at 10:00:51. The first start had already applied arm A1's
   action policy and closed open incidents, which the second start did again. B1-A1's record is
   the second start's.
3. **The host was not idle in the strict sense during the evaluation (09:06-12:44 UTC).** The
   abort rule above names "the host is used for other work during the episode". The operator's
   session kept editing files, linting, committing and pushing throughout, and ran two short
   commands that used the CPU for a few seconds each: a unit-test run of about 2.5 s at about
   10:01:05, eight seconds before B1-A1's steady-state check began, and a query of Prometheus's
   history at about 11:01, during B2-A0's fault. Everything heavier (test suites, the benchmark
   harness's smoke test) ran between evaluation calls, when no episode was running. The episodes'
   host-load records (load average 6.7 to 9.1 during the faults, against 6.9 to 8.5 in the
   training episodes, which ran with no other work) show nothing these commands could explain,
   so no episode was aborted; the deviation is listed so that a reader can judge.

## Outcome (written after all eight evaluation episodes, 2026-11-07 12:44 UTC)

All eight episodes reached a steady state before their fault. **No trigger acted in any
episode:** the SIT early warning never fired. The conventional alerts fired three times, each
time in an arm where they are not a trigger: the window-p95 breach (`TailLatencyBreach`, which
needs two windows in a row above 2 s) in B2-A0 (no action) and B2-A2 (SIT only), and the TTFT
burn-rate alert in B1-A2 (SIT only). In the four episodes where they were the trigger (A1, A3) no
conventional alert fired, although two of them had a single window above 2 s (up to 3.29 s). So
`pause-batch-tier` was never applied or even proposed (no audit record in any episode). That the
alerts fired only where they could not act is chance, with two episodes per arm. Requests bad by the TTFT SLO per episode: none
12 and 11, conventional 6 and 6, SIT 10 and 18, either 6 and 5 (mean and range per arm, and the
within-block differences, in `results/experiments/e1/report.md`). Since every arm ran without an
intervention, those differences are variation from episode to episode under the same fault, not
effects of the policies. What E1 shows is the loop working up to the decision (measurement,
alerting, routing, an authorized policy ready to act) and that, at this fault strength and load,
the conventional trigger did not fire early enough, or at all, to act within the 15-minute
horizon; it shows nothing about whether acting earlier would reduce harm.

**The SIT arm could not alarm (found after the pilot, final review 08, 2026-11-07).** The
detector's tracker was calibrated on 23 windows, too few normal ones for its 5% target: its
conformal start lay above every calibration score and was clipped to the top of its range
(`detector.bundle`: `tau` equals `hi`, 0.0235), where a clipped score can never exceed it
(`sit.calibrate`, strict `>`). Over the 217 evaluation windows the threshold fell to -0.080, only
16% of its range, and stayed at least 0.059 above every score: no alarm and no quiet-period
warning was possible, whatever the fault. Review 08 had predicted this before the analysis
(`docs/reviews/08-systems-research.md`, V7); the pilot ran without acting on it. So the SIT arms
(A2, A3) say nothing about the early warning; they ran as no-action and conventional-only arms.
Figures: `experiments/make_tables_v3.py` (macros `EOne*`), from the committed records. The monitor's own work stayed far below
anything that could shape the measured latency (applying a tick took 2.3 ms at the 99th
percentile, a checkpoint 50 ms; `results/operations/e1-monitor-timings.json`), but the gateway's
own scheduling delay under the fault was not recorded (review 04).

Note (2026-11-07, 13:00 UTC): the pilot's record, cited above at `results/drills/cpu-saturation/`, moved to `results/drills/superseded/cpu-saturation-0652-k2/` when drill 1 was rerun at E1's fault strength; its content is unchanged.

Note (2026-11-07, 15:35 UTC, post hoc, review 03): part of the measured TTFT was spent before the request reached the model server. The windows' `queue` latency (arrival to `started`, in the monitor's outputs) had a p95 of 0.95 s in the worst window (10:03, B1-A1, p95 TTFT 3.29 s), and its p99 was above 20 ms in 10 of the 217 stable windows, while no request waited for admission. So the fault slowed the gateway as well as the model server; whether through its event loop or its share of the CPU was not recorded (AUDIT_V3 I48).

