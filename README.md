# SIT: early warning of LLM latency-SLO breaches, tested honestly and run as a service

[![CI: run locally, not yet on GitHub](https://img.shields.io/badge/CI-run%20locally%2C%20not%20yet%20on%20GitHub-lightgrey)](docs/operations/CI_LOCAL_RUN.md)
![Python 3.10-3.13](https://img.shields.io/badge/python-3.10--3.13-blue)
![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-green)

Two things live here.

1. **A research study.** When a shared machine slows an LLM service down, does the latency
   distribution widen *before* its 95th percentile breaks the service-level objective, and can a
   monitor use that to warn ahead at a false-alarm rate fixed in advance? Registered tests on a
   contention testbed and four public production traces (`paper/v3/`, revising `paper/v2/`).
2. **An operations platform around the detector** (`src/sit/ops`, `deploy/`): a gateway in front
   of real model servers that measures every request's lifecycle, a streaming monitor with
   service-level objectives, burn-rate alerts and SIT's early warning, an incident workflow, and
   bounded, audited, dry-run-by-default mitigations. It runs on a local Kubernetes cluster with
   Prometheus, Alertmanager, Grafana and OpenTelemetry, and is exercised by scripted incident
   drills, a closed-loop experiment and benchmarks.

## Status (November 2026)

| | State |
|---|---|
| Registered studies | complete; v0.3 of the manuscript (`paper/v3/`) rescopes their summaries after an internal review ([REVISION.md](paper/v3/REVISION.md)); v0.2 (`paper/v2/`) is kept unchanged; not peer reviewed |
| GPU study | implemented and dry-run tested on a stand-in engine; **not executed** (no GPU was available) |
| Platform on a local kind cluster | operated from 2026-11-07 04:18 UTC on one two-vCPU sandbox, with a sandbox restart at 05:02 and a pause from 12:54 to 14:13; synthetic traffic and injected faults only, no users ([operating record](docs/operations/OPERATING_RECORD.md)) |
| Incident drills | <!-- BEGIN:drills -->22 of the 23 scripted drills (15 incident drills and 8 failure experiments on the monitoring plane) have a counted record, and 16 of those met every expectation set before they ran; the 6 that did not are drills 1 (sudden CPU saturation), 3 (inference queue overload), 9 (network latency spike), C3 (time synchronisation problem), C4 (kubernetes API unavailable to the controller), C6 (controller restart in the middle of an action); not yet run: C7. A GPU drill needs hardware and was not run, and 16 earlier runs are kept as superseded, each with its reason<!-- END:drills --> ([DRILLS.md](docs/operations/DRILLS.md)) |
| Closed-loop experiment E1 | an engineering pilot, not a registered study, complete: in eight episodes no trigger acted: the SIT arm's tracker started at the top of its range and could not alarm (AUDIT_V3 I56), and the conventional rules did not fire at the fault's strength ([protocol and outcome](docs/PROTOCOL_E1.md), [report](results/experiments/e1/report.md)) |
| Cloud (GKE Autopilot) | Terraform and the overlay are validated; **never deployed** (that needs the owner's authorization and a budget) |
| CI/CD workflows | written and checked locally; **have not run on GitHub**, because Actions are not available on the account |
| Review | a board of internal AI reviewers ([docs/reviews/](docs/reviews/REVIEW_BOARD.md)); not human or peer review |

## The question, and what the registered studies found

A common intuition holds that degradation first widens the body of the latency distribution, so
the gap between upper-middle quantiles, the p90-p75 *spread*, should warn before the p95 breaks
its objective. SIT tests this under an operator's constraints. It separates **what looks
alarming** (a score) from **when to alarm** (a threshold):

- **Score.** SIT-forecast predicts the peak p95 level over the next H windows (H = 4) from causal
  features of each window: the level `log(p95 / T)` and the spread `log((p90 - p75) / T)`, with
  lags, an EWMA and a slope. Its ablation, SIT-level, drops the spread, so "does the spread help?"
  is one paired test.
- **Threshold.** Any score, SIT's or a baseline's, is thresholded by delayed-feedback quantile
  tracking: the threshold moves only on windows that turned out to be breach-free, using labels
  the detector derives itself H windows later. For every sequence of scores and labels, the
  false-alarm rate over the first `K` normal windows is within a constant over `K` of the target
  ([PROOFS_V2.md](docs/PROOFS_V2.md); an adaptation of delayed-feedback adaptive conformal
  inference, not a new conformal method).

```
requests ──> window (sketch) ──> features (level, spread) ──> score s_t ──> alarm if s_t > tau_t
                  │                                                              ▲
                  └──> label of window t-H from its own p95 ──> tau += eta (A - alpha) if normal
```

Each study was registered before its held-out outcomes were analysed; results marked post hoc
came later. In short (v0.3's wording; every number is generated from `results/`):

| Source (protocol) | Latency, window | What it showed |
|---|---|---|
| A public year of a serverless serving platform, 6 streams ([P4](docs/PROTOCOL_P4.md)) | TTFT, 5 min | 982 eligible breach episodes over 43 days: the forecaster with the spread alone caught 26 early, the one without it 28 (p = 0.89). A 10-point gain is excluded per episode only if episodes are independent (bound 3.7 points; per day 9.6). On the streams holding most episodes both forecasters did no better than chance; over the trace a threshold on the current p95 caught more (39.4% early recall against 22.9%). Up to 57% of a stream's test-period requests have no recorded TTFT |
| FreeInference agentic trace ([P](docs/PROTOCOL_P.md)) | TTFT, 5 min | no detectable gain in 107 episodes; with both forecasters matched at exactly 5% false alarms (post hoc) the spread-aware one caught 6 episodes the other missed and the reverse none (p = 0.03, uncorrected), so the 10-point exclusion does not survive matching |
| BurstGPT ([P2](docs/PROTOCOL_P2.md)) | end to end, 5 min | underpowered (24 episodes) |
| Public coding-agent trace ([P3](docs/PROTOCOL_P3.md)) | end to end per call, 15 s | 294 episodes: a 10-point gain excluded under the registered rule (bound 6.5), not with model-day clusters (12.0) |
| CPU contention testbed, Campaign B ([B](docs/PROTOCOL_B.md)) | TTFT, 15 s | 4 episodes caught only with the spread against 1 (p = 0.38; 45 episodes); after 59 injected disturbances the spread left its normal range first 10 times and the p95 16 |
| GPU study ([plan](docs/GPU_EXPERIMENT.md)) | -- | not executed |

With 80% power the designs could detect very different gains: 22 points on the testbed, 50 on
one trace and 3 on the largest. A detector on the spread alone caught fewer breaches early than a
threshold on the current p95 on every production trace but one; in the one-year trace's busiest
stream a detector on another spread, p90-p50, matched it (exploratory). Tracking held its target
on dense streams, where fixed thresholds drifted (on the one-year trace, a threshold fixed on the
preceding week reached 50% false alarms at a 5% target), and missed it on sparse ones, as its
guarantee allows. Whether the spread itself warns earlier
remains open. The paper's discussion lists what the evidence does not show.

## The platform

```
clients ─▶ gateway ─▶ llama.cpp stable / canary          (OpenAI-style HTTP, streaming)
              │ lifecycle events (durable ack)
              ▼
          monitor: event-time windows ─▶ SLOs, burn rates, SIT early warning ─▶ incidents
              │                                                    ▲
              │ bounded actions (scale subresource, routing)       │ Alertmanager webhook
              ▼                                                    │
          Kubernetes  ◀── Prometheus (scrapes everything) ──▶ Alertmanager ──┘   Grafana
```

What it guarantees and what it does not is written down first:
[SEMANTICS.md](docs/platform/SEMANTICS.md) (event time, lateness, duplicates, missing data,
recovery, and where the platform's window p95 differs from the paper's),
[ALERTS.md](docs/platform/ALERTS.md) (every rule, its arithmetic, and why a 95% latency objective
cannot page in under 43 minutes), [ACTIONS.md](docs/platform/ACTIONS.md) (13 safety requirements of
automatic mitigation, each with a unit, property or manifest test; the controller's permissions
also checked on the cluster), [ARCHITECTURE.md](docs/platform/ARCHITECTURE.md)
(components, failure modes, alternatives rejected).

What running it found is recorded as it happened:
[OPERATING_RECORD.md](docs/operations/OPERATING_RECORD.md) (every unplanned event),
[DRILLS.md](docs/operations/DRILLS.md), [BENCHMARKS.md](docs/platform/BENCHMARKS.md),
[CAPACITY.md](docs/operations/CAPACITY.md), the threat model and scans
([docs/security/](docs/security/THREAT_MODEL.md)) and the issue register
([AUDIT_V3.md](docs/AUDIT_V3.md)). Some of what running it found: llama.cpp's default 8 GiB
prompt cache let a model server grow into its memory limit and be OOM-killed twice; every
automatic mitigation undid itself after 60 seconds because the Kubernetes API omits a zero
replica count; the first failure of each kind (a bad reload, a timeout) was invisible to the
alert rules because its counter series did not exist yet; and the drills themselves had defects
(a recovery step that rolled a deployment back too far, load that the cluster's pod security
refused). The platform fixes have regression tests or a manifest check; the drill-harness fixes
were checked by running the drills again. An internal review found that a single malformed
webhook could have made the monitor unrecoverable (fixed, with a test). The operator's guide is
[OWNER_MANUAL.md](docs/operations/OWNER_MANUAL.md).

## Quick start

The library and the research pipeline (CPU only):

```bash
python -m pip install -e ".[dev,eval]"
make test              # unit, property and regression tests (coverage gate on src/sit)
make reproduce-smoke   # the whole research pipeline on labelled synthetic data, under a minute
```

The platform without Docker (stand-in model servers, the gateway and the monitor as local
processes; an injected fault, an incident and an authorized canary rollback, about 7 minutes):

```bash
sit demo --out demo-output
```

The platform on a local Kubernetes cluster with a real CPU-served model (Docker and kind, about
6 GB of memory and two CPUs; the model is a GGUF file you download):

```bash
MODEL_DIR=/path/to/models scripts/local/kind-up.sh   # cluster, images, secrets, overlay, load
scripts/local/kind-forward.sh                         # Grafana :13000, Prometheus :19090, monitor :18080
python3 scripts/drills/drill.py list                  # the incident drills
python3 scripts/drills/drill.py run error-rate        # one drill, with its machine-made record
```

The library from Python, streaming request completions in and one decision per window out
(the example below runs as written; `tests/test_readme.py` checks it):

```python
import numpy as np
from sit import (DelayedQuantileTracker, Detector, FeatureConfig, SITForecast, StreamingWindower,
                 WindowClass, breach_indicator, window_classes, windows_from_requests)
from sit.synthetic import SyntheticConfig, simulate

# Labeled synthetic stand-in for your own request logs: (completion time, latency) pairs.
runs = [simulate(SyntheticConfig(duration_s=1800.0), seed) for seed in range(4)]
series = [windows_from_requests(r.t_complete, r.latency, 15.0) for r in runs]
horizon, n_min = 4, 20  # warn up to one minute (4 windows of 15 s) ahead
# SLO "p95 <= T": here T is the 90th percentile of training-window p95, as in the paper.
slo = float(np.nanquantile(np.concatenate([s.quantile(0.95)[s.n >= n_min] for s in series[:3]]), 0.9))

model = SITForecast(FeatureConfig(slo=slo, n_min=n_min), horizon)
model.fit(series[:3])  # learn the forecast on training runs

# Calibrate the threshold on breach-free ("normal") windows of a held-out run.
cal = series[3]
b, d = breach_indicator(cal.quantile(0.95), cal.n, slo, n_min)
normal = model.score_series(cal)[window_classes(b, d, horizon) == WindowClass.NORMAL]
tracker = DelayedQuantileTracker(alpha=0.05)  # target 5% false alarms on normal windows
tracker.fit(normal[np.isfinite(normal)])

# Stream: feed requests as they complete, get one decision per 15 s window.
det = Detector(model, tracker, slo=slo, n_min=n_min, horizon=horizon)
win = StreamingWindower(width=15.0, t0=0.0)
live = simulate(SyntheticConfig(duration_s=900.0), seed=99)
alarms = 0
for t, lat in zip(live.t_complete, live.latency):
    win.add(t, lat)
    for w in win.flush_until(t):
        alarms += det.update(w).alarm
print("alarms:", alarms, "threshold now:", round(det.calibrator.threshold, 3))
```

or from the command line (`sit windows`, `sit fit`, `sit replay`; see `sit --help`). A
Prometheus adapter (`sit.adapters.prometheus`) turns latency histograms into the same window
summaries with PromQL's `histogram_quantile` interpolation. It differences each series separately,
so the restart of one pod or model is handled as PromQL's `rate()` does; it refuses a damaged
scrape without changing its state, and re-baselines when the scrape clock steps back, so pass
scrape times from a clock that does not step. `StreamingWindower.add`/`flush_until` and
`Detector.update`/`sit.checkpoint.save` may be called from different threads; use one
`HistogramWindower` per scraping loop. A window the detector cannot apply is refused before any
state changes, and a detector whose update failed part-way can be neither saved nor loaded.

## Reproduce the papers

The built papers are in `paper/pdf/` (v0.2: TMLR submission, named preprint and arXiv bundle;
v0.1: TMLR submission, preprint, workshop version). Everything below runs on a CPU.

```bash
python -m pip install -e ".[dev,eval,testbed]"
python scripts/verify_all.py       # every check below, with JSON and text logs in docs/logs/
make test test-slow test-e2e       # unit, property, regression, exhaustive-theory, reproduction
                                   # and GPU-harness dry-run tests
python -m experiments.make_tables_v2           # v0.2 macros and tables from results/
make -C paper v2 v2-preprint v2-arxiv          # v0.2 PDFs
python -m experiments.reproduce_all --check    # v0.1: rerun and compare with results/MANIFEST.sha256
```

Re-running v0.2 from raw data: Campaign B's raw request logs are committed
(`python -m experiments.reverify.rerun campaign-b`); the production traces are downloaded and
checked against committed SHA-256 digests (`docs/DATA_ACCESS.md`, `make data`), then
`python -m experiments.reverify.rerun freeinference|burstgpt|ghcp`. Each re-run compares every
output file and every macro and table of the manuscript with the committed ones
(`results/reverify/`). `experiments/reverify/campaign_b.py` and `production.py` recompute the
primary analyses with independent code.

How exact a regeneration is depends on the software and the machine. With the library versions
that produced the committed results (`requirements-authoring.txt`, Python 3.13) on the authoring
machine, every file is byte-identical. With the same versions on another machine, every float
agrees to a relative 1e-9. With the newest libraries (`requirements-lock.txt`), every decision,
count and reported number is the same, but pandas 3.1 parses some of the testbed's epoch times
one unit in the last place differently from pandas 3.0, so some per-window floats of Campaign B
differ (`tests/test_reproduce_analyses.py`, `docs/REMEDIATION.md` finding N42). CI checks all
three where it can. The oldest versions `pyproject.toml` declares are pinned in
`requirements-floors.txt`; CI runs the fast tests with them on Python 3.10 (job
`dependency-floors`), and `scripts/verify_all.py` does too when `SIT_FLOORS_PYTHON` names such an
interpreter.

To collect new testbed data on your own machine, see `scripts/cpu_testbed/README.md` (about 10
hours on a 2-vCPU VM for v0.1's 28 runs). `scripts/gpu_experiment/` is the GPU study's harness;
it has **not** been run on GPUs (`docs/GPU_EXPERIMENT.md`).

## Repository layout

| Path | Contents |
|---|---|
| `src/sit/` | The library: quantile sketch, windows, labels, features, scores, calibration rules, streaming detector, baselines, Prometheus adapter, CLI |
| `src/sit/ops/` | The platform: gateway, lifecycle events, streaming engine, SLOs and burn rates, alert policy, incidents, action controller, journal and checkpoints, HTTP service, load generator, noise injector, rule and dashboard generators |
| `deploy/` | Kubernetes (Kustomize base; kind, kind-e1 and GKE overlays), Docker Compose, Prometheus rules and their promtool tests, Alertmanager, Grafana, OpenTelemetry Collector, Terraform for GCP (validated, never applied), the platform's configuration |
| `scripts/` | Local cluster, drills, the E1 runner, operations reports, CI checks, cloud deploy, CPU testbed, GPU harness, dataset download |
| `tests/` | Unit, property-based (Hypothesis), stateful, regression and authorization tests |
| `experiments/` | Protocol-exact evaluation, statistics, production-trace adapters, platform benchmarks, table and figure generators |
| `results/` | Raw results and summaries (every table in the papers is built from these), drill and E1 records, benchmark runs, the platform's operating evidence |
| `paper/` | LaTeX sources: v0.1 (`paper/`), v0.2 (`paper/v2/`, unchanged), v0.3 (`paper/v3/`); generated tables and figures |
| `docs/` | Protocols and their deviations, proofs, reviews, the issue registers; `docs/platform/` (semantics, alerts, actions, architecture, benchmarks), `docs/operations/` (owner manual, runbooks, incident response, SLO policy, release, rollback, disaster recovery, capacity, costs, drills, operating record), `docs/security/` (threat model, findings) |
| `data/` | Azure traces (checksummed) and the testbed campaigns (raw per-request logs) |
| `experimental/` | Earlier code kept for the record; not part of any claim |

## Honesty notes

- **Earlier numbers are withdrawn.** An earlier version of this project reported figures such as
  r = 0.995 and zero violations in 90,000 trials. They came from circular or simulation-internal
  evaluations and are quarantined in `docs/V1_AUDIT.md`; none of them appears in a paper.
- **What the guarantee covers.** Only the long-run false-alarm rate on breach-free windows; it
  says nothing about recall or lead time, which are measured, and it is vacuous below 58 normal
  windows.
- **The registered tests had very different power.** The paper reports, for each design, how
  large a gain it could have detected; "no detectable gain" on a small design is not evidence of
  no gain.
- **A baseline was defective.** The registered z-score baseline's rolling standard deviation
  collapses after a few undetermined windows; the paper reports the registered rows, marked,
  beside a corrected baseline (post hoc).
- **The platform has no users.** Its traffic is a load generator's and its incidents are injected
  faults; nothing in the operating record is customer traffic, uptime or adoption. It runs on one
  two-vCPU machine; the cloud configuration has never been applied.
- **E1 is a pilot.** In its eight episodes no trigger acted: SIT's early warning never fired, and
  the conventional alerts fired only in arms they did not trigger. It shows the loop working up
  to the decision and describes what happened; it is not evidence about whether SIT's early
  warning helps.
- **AI did most of the work, and AI reviewed it.** Most of the software, the runs and the drafts
  were produced by an AI system (Claude, Anthropic) from the authors' specification and under
  their direction. The reviews in `docs/reviews/` and earlier audits are internal checks by AI
  instances, not human or peer review; the proofs and statistics still need qualified human
  review (`docs/AUTHOR_CHECKLIST.md`).

## Earlier versions

### v0.2: production traces, a larger testbed campaign, sharper theory

v0.2 (`paper/v2/`, `docs/RESULTS_V2.md`) adds measured production latency and fixes what limited
v0.1. Each source is labelled by its evidence class (`docs/DATASETS.md`), and each study's
analysis was registered before its held-out outcomes were analysed; two earlier data-quality
reads of held-out latency columns are disclosed (`docs/DATA_ACCESS.md`). Results marked post hoc
were added after the registered analyses had run.

| Source | Evidence class | Latency | Main result |
|---|---|---|---|
| FreeInference agentic trace, 1.22M requests (`PROTOCOL_P.md`, registered) | Production-measured | TTFT at the gateway, 300 s windows | No detectable spread gain (107 episodes): 95% bound 9.6 points if episodes are independent, 9.8-12.1 allowing for clustering by day; a plain p95 threshold does as well as learned forecasters; tracking within 0.7 points of every target on the dense stream |
| BurstGPT v2.0 file 3, 5.3M requests (`PROTOCOL_P2.md`, registered) | Production-measured | End to end, whole seconds, 300 s windows | Underpowered (24 episodes), also with requests placed 1-2 s later (post hoc); tracking within 0.7 points on the dense stream while fixed thresholds reached 68% at a 5% target |
| Public coding-agent trace, 9.3M calls (`PROTOCOL_P3.md`, registered) | Production-measured; timestamp read as call end (inferred) | End to end per call, 15 s windows | 294 episodes on two models: a 10-point gain excluded under the registered rule (bound 6.5 points, also with hour clusters), but not with model-day clusters (12.0 by bootstrap); the same at 60 s over nine models and at both alternative SLOs. One model's test day, mostly in breach, favoured the spread-aware forecaster 8 to 0 (Holm p = 0.016) only at the registered SLO and width: a hypothesis, not a finding |
| CPU testbed, Campaign B (`PROTOCOL_B.md`, registered) | Controlled testbed | TTFT, 15 s windows | 23 runs, 45 eligible TEST episodes: 4 against 1 for the spread-aware forecaster (p = 0.38), bound 19.2 points, so a 10-point gain is neither detected nor excluded. After 59 injected disturbances the spread crossed its normal range first 10 times and the p95 16 (mechanism not supported). Chained tracking within 1.6 points of every target (vacuously at 1% for 9 of 10 detectors) |
| GenTD26 diffusion serving | Production-measured, exploratory | End to end, inference, loading, queue | Cold-start latency has a different shape from steady-state inference; telemetry question not answerable from one day |
| GPU study (`docs/GPU_EXPERIMENT.md`, `docs/PROTOCOL_GPU_PILOT.md`) | -- | -- | Implemented and dry-run tested on a stand-in engine; **not executed** |

Two corrections from the remediation change how the baselines read: the registered z-score
baseline is degenerate (its rolling standard deviation collapses after a few undetermined
windows), so SIT-forecast's significant wins over it are artifacts; corrected (post hoc), it is
never significantly behind or ahead of SIT-forecast on any source (`results/remediation/`).

Theory (`docs/PROOFS_V2.md`): the tracking guarantee re-derived from the code, with a tighter
constant, variable delays, a localized version, and exact bounds on adaptation speed and on runs
of false alarms on normal windows (at most 57 at the registered defaults). Along one degradation
path that moves the exact p95, the exact spread is a function of the p95 and adds nothing; it
can add information when the p95 misses the degradation or several latent factors move. In the
simulated mixtures it helped only with about 1,000 requests per window, a number specific to
those mixtures.

Engineering: checkpoint and restore with bit-exact replay and optional HMAC authentication
(`sit.checkpoint`), validated configuration (`sit.config`), monitoring counters, one
request-record format with integrity checks (`sit.records`), a benchmark suite
(`experiments/bench.py`) and fault injection (`experiments/reliability.py`).


### v0.1: the first release (kept unchanged)

v0.1 (`paper/`, `docs/PROTOCOL.md`, with every later change dated in `docs/DEVIATIONS.md`) ran
ten detectors at matched calibration on:

1. **A real LLM-serving testbed** built for this project: llama.cpp serving SmolLM2-360M on a
   2-vCPU VM, open-loop replay of a public LLM inference trace, and a seeded noisy neighbor
   injecting CPU and memory-bandwidth contention (28 runs of 20 minutes: 16 main runs split by
   time into training, calibration and test, 4 transfer runs that serve Qwen2.5-0.5B, and 8
   held-out replication runs).
2. **RCAEval RE2**, a public microservice fault benchmark (Online Boutique, Train Ticket).
3. **Labeled synthetic streams**, only to check the guarantees where their assumptions hold.

#### v0.1 results

The v0.1 results, tables and figures are generated from `results/` by
`experiments/make_tables.py` and `experiments/make_figures.py`; the v0.1 paper (`paper/`) quotes
numbers only through those generated files, and `paper/CLAIMS.md` traces every number to its
source. v0.2's numbers come from `experiments/make_tables_v2.py` (`paper/generated/numbers_v2.tex`).

<!-- BEGIN:readme-results -->
Headline results (all at a 5% false-alarm target; generated by `python -m experiments.fill_docs`
from `results/summary/numbers.csv`):

| | Testbed (TEST) | RCAEval Online Boutique | RCAEval Train Ticket |
|---|---|---|---|
| Eligible breach episodes | 6 | 21 | 35 |
| Normal windows | 434 | 2,322 | 2,208 |
| SIT-forecast early recall, tracked (G3) | 100.0% | 52.4% | 37.1% |
| SIT-level (no spread) early recall | 100.0% | 52.4% | 37.1% |
| Static p95 threshold early recall | 100.0% | 66.7% | 57.1% |
| Realized false alarms, chained tracker, all ten detectors | 5.1-7.6% | 4.9-5.0% | 4.6-5.1% |
| Realized false alarms, default thresholds | 0.0-64.1% | 0.1-9.4% | 0.0-6.4% |

- **H1 (false-alarm control):** carried across test runs, the delayed-feedback tracker kept all
  ten detectors at 5.1-7.6% false alarms for a 5% target on the testbed,
  where split-conformal thresholds fixed after calibration reached 40.1% and tracking
  restarted at every run 29.0%; on RCAEval the chained tracker stayed within
  0.2 and 0.4 points of target at every level.
- **H2 (does the spread help?):** SIT-forecast against its no-spread ablation on the testbed's
  TEST episodes: exact McNemar p = 1.000 (0 episodes
  only SIT-forecast warned for, 0 only SIT-level). The pre-registered
  SLO left only 6 eligible TEST episodes and SIT-level warned for all of them, so the
  test could not have rejected (up to 45.9% discordance remains possible).
  At the milder 80th-percentile and harness-free SLOs (20 and
  14 episodes) the two differed on at most one, and on RCAEval (exploratory,
  per-case tracking) on none of 56.
- **Mechanism (exploratory):** after the injected disturbances of the testbed's TEST and REPLICATION runs the spread became unusual
  first in 17 of 47 cases and the p95 in 10 (sign test
  p = 0.248), but before the breaches that followed an injection the p95 itself became
  unusual 2-3 windows ahead, inside the warning horizon;
  under a change of scale, adding the spread to the p95 raises its effective sample size by at
  most 3.7% in 5 latency models (`results/theory/efficiency.csv`).
- **H3 (classical detectors):** under per-run tracking a threshold on the window p95 was never
  more than 1 episode behind the best testbed detector at any SLO threshold
  (2 behind under chained tracking at the 80th-percentile SLO); on RCAEval
  it was best on Train Ticket, and on Online Boutique the order depends on the tracker variant.

The full tables, the transfer and replication results, and what the evidence does not show are
in the paper (`paper/`).
<!-- END:readme-results -->

## Citing

See `CITATION.cff`. Authors: Ayaan Khan (Arizona State University, askhan21@asu.edu) and Sreenishanth Yeturu (University of Illinois Urbana-Champaign, The Grainger College of Engineering, nyeturu2@illinois.edu).
Most of the software, the experiment runs and the manuscript draft were produced by an AI system
(Claude, Anthropic) working from the authors' study specification and under their direction;
see the paper's statement on the use of AI tools and `docs/DECISIONS.md`.

## License

Apache-2.0 (`LICENSE`). The Azure traces are CC-BY-4.0; RCAEval is MIT (GitHub, Hugging Face)
and CC-BY-4.0 (Zenodo); model weights are fetched from their publishers under Apache-2.0.
