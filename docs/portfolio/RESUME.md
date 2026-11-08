# Résumé entries

Three entries for the same project, each aimed at a kind of role. Use one per résumé; they
overlap on purpose. Every number has its source in the table under its entry, and every source
is a committed file you can open and explain. Role categories only: nothing here names or
implies an employer. The drill figures between the `drills` markers are written by
`scripts/ops/portfolio_numbers.py` from the drill records, and a test fails if they drift.

**Project line (all three).** **SIT: early warning of LLM latency-SLO breaches, and an
operations platform around it.** Repository github.com/ayaan-kk/SIT-2 (private; access on
request), 2026. Python (asyncio, aiohttp), Kubernetes (kind), Prometheus, Alertmanager, Grafana,
OpenTelemetry, llama.cpp; Terraform written and validated, not applied.

**How it was built (keep it with the entry).** The research question is mine, from an earlier
project. For this phase I wrote the requirements the platform was built to (SLOs and burn-rate
alerting, bounded and auditable remediation that is dry run until explicitly authorized, named
failure drills with machine-generated timelines, no fabricated results) and directed the work;
an AI coding agent wrote the code, ran the cluster, the drills and the measurements, and drafted
the documents, and an internal board of AI reviewers checked them (`docs/CONTRIBUTION_RECORD.md`,
section 4). The verbs below say "directed" for that reason; use "built", "ran" or "measured"
only for a part you have since rebuilt or rerun yourself and recorded (`VERIFICATION_PLAN.md`).

## A. Site reliability and infrastructure roles

- Directed the design and build of a streaming SLO monitor for LLM serving: per-request lifecycle
  telemetry from an OpenAI-compatible gateway, event-time windows with a lateness bound and
  deduplication, multiwindow burn-rate alerting (89 generated Prometheus rules checked by
  17 promtool scenarios, a runbook for every alert), and a write-ahead journal with
  authenticated checkpoints, so a process crash loses no acknowledged event (a machine crash
  the last 200 ms, plus any event-loop delay, synced on a timer).
- Directed its operation on a local Kubernetes cluster with CPU-served llama.cpp model servers
  and synthetic traffic, and a campaign of scripted failure drills with machine-generated
  timelines: <!-- BEGIN:drills -->22 of the 23 scripted drills (15 incident drills and 8 failure experiments on the monitoring plane) have a counted record, and 16 of those met every expectation set before they ran; the 6 that did not are drills 1 (sudden CPU saturation), 3 (inference queue overload), 9 (network latency spike), C3 (time synchronisation problem), C4 (kubernetes API unavailable to the controller), C6 (controller restart in the middle of an action); not yet run: C7. A GPU drill needs hardware and was not run, and 16 earlier runs are kept as superseded, each with its reason<!-- END:drills -->. The drills found defects the unit
  tests had missed: the Kubernetes API omits a zero replica count, which undid every
  scale-to-zero mitigation after 60 s; the first failure of each kind was invisible to the alert
  rules because its counter series did not exist yet; a model-server cache grew into its memory
  limit and was OOM-killed twice. Each fix has a regression test or a manifest check.
- Set the requirements for automatic mitigation (bounded, auditable, dry run first, enabled only
  by explicit authorization) and directed the controller built to them: time-limited
  authorizations naming their targets, rate limits, idempotency, verification against the pods
  actually available with rollback, a durable kill switch and a hash-chained audit log; each of
  its 13 safety requirements has a unit, property or manifest test, and its permissions were
  checked on the cluster.

| Claim | Source |
|---|---|
| 89 rules, 17 scenarios | `deploy/prometheus/rules/sit-rules.yaml`, `deploy/prometheus/tests/sit-rules.test.yaml` (`scripts/ci/check-prometheus.sh`) |
| crash and machine-crash loss | `docs/platform/SEMANTICS.md` (recovery), `tests/test_ops_storage.py`; drills 14 and 15 |
| drills | `docs/operations/DRILLS.md` (matrix generated from `results/drills/*/summary.json`; superseded runs in `results/drills/superseded/README.md`) |
| replica-count defect; counters; OOM kills | `docs/AUDIT_V3.md` I25, I50 and I11 (`tests/test_ci_manifests.py` checks the cache bound); `docs/operations/OPERATING_RECORD.md` |
| safety requirements | `docs/platform/ACTIONS.md`, "The thirteen safety requirements"; `results/operations/kind-2026-11-07/rbac-can-i.txt` |

## B. ML infrastructure and model-serving roles

- Directed the build of an OpenAI-compatible streaming gateway in front of llama.cpp model
  servers that records each request's lifecycle (arrival, admission, first token, completion):
  per-backend bulkheads, deadlines that run from arrival, SSE parsing in CR, LF and CRLF framing,
  the server's own token counts, and broken or erroring streams counted as failures. Its
  first-token timestamps were measured against a stand-in backend: 0.14-0.24 ms late at the
  median and 0.25-1.1 ms at the 99th percentile (medians of five repetitions, one to 64
  concurrent requests, with and without CPU noise; single repetitions at 64 concurrent requests
  reached 25 ms at the 99th percentile).
- Directed the measurement of one CPU-served model server's serving knee (its TTFT p95 stayed
  within the 2 s objective up to a realized 0.45 request/s and failed at 0.83, in one sweep) and
  a closed-loop pilot whose protocol was committed before its first episode: three alerting
  triggers and a no-action arm against a memory-bandwidth fault next to the stable server, eight
  evaluation episodes, reported as a descriptive pilot (no trigger acted at that fault strength,
  and the write-up says so).
- First author of a research manuscript (AI-assisted drafting, disclosed in the paper; not peer
  reviewed) on whether latency spread forecasts SLO breaches, tested with registered protocols
  on four public production traces and a CPU testbed; the negative results are reported as found.

| Claim | Source |
|---|---|
| gateway behaviour | `src/sit/ops/gateway.py`; `tests/test_ops_service.py` (CRLF parsing, deadlines, bulkheads, broken streams) |
| timestamp error | `docs/platform/BENCHMARKS.md`, third harness, gateway table (`results/bench-ops/v3/gateway.json`) |
| serving knee | `results/operations/inference-knee/` and `docs/operations/CAPACITY.md` |
| pilot | `docs/PROTOCOL_E1.md` (committed before the first episode; amendments dated), `results/experiments/e1/report.md` |
| manuscript | `paper/v3/` and its AI-use statement; `docs/CONTRIBUTION_RECORD.md` |

## C. Low-latency and performance-engineering roles

- Directed a performance pass on the monitor's engine: state per stream cut from 244 KB to 64 KB
  (narrow integer buffers that widen on overflow, identical results under property tests), a
  per-close formatting hot spot found by profiling and removed, and memory copies cut from
  checkpoints and backups (backups built and streamed in a worker thread instead of in memory on
  the event loop).
- Commissioned an internal review board that withdrew an earlier burst-based throughput figure;
  the benchmark harness that replaced it refuses uncommitted trees, rotates run order and
  reports ranges. Under the deployed configuration the monitor applied every event at 1,250
  requests/s for 13 minutes (event-loop lag up to 0.99 s; at 1,500 its memory bounds refused 6%
  of events, as designed), and a stall test at the stream bound found checkpoints holding the
  event loop for over a second at 2,000 streams, so the bound was set to 1,000, where the worst
  stall was 0.67 s.
- Directed the instrumentation that makes latency claims checkable: event-loop lag metrics with
  alerts, GC-pause metrics, back-pressure before parsing, and bounded deduplication.

| Claim | Source |
|---|---|
| state per stream, before and after | `docs/platform/BENCHMARKS.md` (first and third harness) |
| profiled hot spot | `docs/platform/BENCHMARKS.md`, "What changed and why" |
| sustained rate, loop lag, stall | `docs/platform/BENCHMARKS.md` and `docs/operations/CAPACITY.md`, from `results/bench-ops/v3/` |
| withdrawn figure; review board | `docs/AUDIT_V3.md` I33; `docs/reviews/REVIEW_BOARD.md` (internal AI reviews) |
| loop-lag and GC metrics | `src/sit/ops/runtime.py`, alerts `MonitorLoopStalled`, `GatewayLoopLag` |

## What not to claim

- No users, no production traffic: synthetic load and injected faults on one machine.
- The cloud deployment was validated (`terraform validate`), never applied; the GPU study was
  specified, never run; GitHub Actions never ran on the repository.
- The reviews in `docs/reviews/` are internal AI reviews, not human peer review.
- Nothing here is trading or market-infrastructure experience.
