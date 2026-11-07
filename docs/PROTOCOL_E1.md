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

## Deviations

(none yet)
