# Résumé entries

> **Draft (2026-11-07 13:15 UTC).** Figures written `{{LIKE_THIS}}` are not yet measured; they
> are filled from the drill, knee and benchmark records when those runs finish, and this
> note is removed then. Do not use the draft.

Three entries for the same project, each aimed at a kind of role. Use one per résumé; they
overlap on purpose. Every number has its source in the table under its entry, and every source
is a committed file you can open and explain. Role categories only: nothing here names or
implies an employer.

**Project line (all three).** **SIT: early warning of LLM latency-SLO breaches, and an
operations platform around it.** Open source ([github.com/ayaan-kk/SIT-2](https://github.com/ayaan-kk/SIT-2)),
2026. Python (asyncio, aiohttp), Kubernetes (kind), Prometheus, Alertmanager, Grafana,
OpenTelemetry, llama.cpp; Terraform written and validated, not applied.

**How it was built (keep it with the entry).** The research question is mine, from an earlier
project; I directed this one and set its requirements (registered analyses, matched false-alarm
rates, no fabricated results, dry-run-first automation). An AI coding agent wrote most of the
code and drafts under that direction (`docs/CONTRIBUTION_RECORD.md`). The verbs below say
"directed" and "specified" for that reason; replace one with "built" or "implemented" only for a
part you have since rebuilt or changed yourself and can show (`VERIFICATION_PLAN.md`).

## A. Site reliability and infrastructure roles

- Directed the design and build of a streaming SLO monitor for LLM serving: per-request lifecycle
  telemetry from an OpenAI-compatible gateway, event-time windows with a lateness bound and
  deduplication, multiwindow burn-rate alerting (86 generated Prometheus rules checked by
  14 promtool scenarios, a runbook for every alert), and a write-ahead journal with
  authenticated checkpoints, so a crash loses no acknowledged event.
- Operated it on a local Kubernetes cluster with CPU-served llama.cpp model servers and
  synthetic traffic, and ran {{DRILLS_RUN}} scripted failure drills with machine-generated
  timelines ({{DRILLS_PASSED}} met every expectation set before they ran; the record keeps the
  failures). Operating it found defects the unit tests had missed: the Kubernetes API omits a
  zero replica count, which undid every scale-to-zero mitigation after 60 s; a model-server cache
  grew into its memory limit and was OOM-killed twice. Each fix has a regression test.
- Specified automatic mitigation as a bounded, audited controller: dry run by default,
  time-limited authorizations naming their targets, rate limits, idempotency, verification
  against the pods actually available with rollback, a durable kill switch and a hash-chained
  audit log (13 safety requirements; 11 with unit or property tests, the others
  checked by a drill or the audit record).

| Claim | Source |
|---|---|
| 86 rules, 14 scenarios | `deploy/prometheus/rules/sit-rules.yaml`, `deploy/prometheus/tests/sit-rules.test.yaml` (`scripts/ci/check-prometheus.sh`) |
| drills | `docs/operations/DRILLS.md` (matrix generated from `results/drills/*/summary.json`) |
| replica-count defect; OOM kills | `docs/AUDIT_V3.md` I25 and I11; `docs/operations/OPERATING_RECORD.md` Run 2 |
| safety requirements | `docs/platform/ACTIONS.md`, "The thirteen safety requirements" |

## B. ML infrastructure and model-serving roles

- Directed the build of an OpenAI-compatible streaming gateway in front of llama.cpp model
  servers that records each request's lifecycle (arrival, admission, first token, completion):
  per-backend bulkheads, a first-token deadline, SSE parsing in CR, LF and CRLF framing, the
  server's own token counts, and a measured timestamp error (0.1-0.2 ms at the median and at most 1.1 ms at the 99th percentile, from one to 64 concurrent requests, with and without CPU noise).
- Measured the serving knee of one CPU-served model server (its TTFT p95 within the 2 s objective up to about 0.5 request/s by the first failing step, saturated by about 1.5) and ran a closed-loop pilot
  registered before its first episode: four alerting policies against a memory-bandwidth fault
  next to the stable server, eight evaluation episodes, reported as a descriptive pilot (no
  trigger acted at that fault strength, and the write-up says so).
- Author of a research manuscript on whether latency spread forecasts SLO breaches, tested with
  registered protocols on four public production traces and a CPU testbed; the negative results
  are reported as found.

| Claim | Source |
|---|---|
| gateway behaviour | `src/sit/ops/gateway.py`; `tests/test_ops_service.py` (CRLF parsing, first-token deadline, bulkheads) |
| timestamp error | `docs/platform/BENCHMARKS.md`, third harness, gateway part (`results/bench-ops/v3/gateway.json`) |
| serving knee | `results/operations/inference-knee/` and `docs/operations/CAPACITY.md` |
| pilot | `docs/PROTOCOL_E1.md` (committed before the first episode; amendments dated), `results/experiments/e1/report.md` |
| manuscript | `paper/v3/` (not peer reviewed) |

## C. Low-latency and performance-engineering roles

- Directed a performance pass on the monitor's engine guided by profiling: state per stream cut
  from 244 KB to 64 KB (narrow integer buffers that widen on overflow, identical results
  under property tests), a per-close formatting hot spot removed, and memory copies cut from
  checkpoints and backups (one payload copy per load instead of four; backups built and streamed
  in a worker thread instead of in memory on the event loop).
- Specified a benchmark harness that refuses uncommitted trees, rotates run order and reports
  ranges, after an internal review withdrew an earlier burst-based throughput figure; under the
  deployed configuration the monitor applied every event at 1,250 requests/s for 13 minutes (at 1,500 its memory bounds refused 6% of events, as designed), and a
  stall test at the stream bound found checkpoints holding the event loop for over a second at
  2,000 streams, so the bound was set to 1,000, where the worst stall was 0.67 s.
- Specified the measurements that make latency claims checkable: event-loop lag and GC-pause metrics
  with alerts, back-pressure before parsing, and bounded deduplication.

| Claim | Source |
|---|---|
| state per stream, before and after | `docs/platform/BENCHMARKS.md` (second and third harness) |
| sustained rate, stall | `docs/platform/BENCHMARKS.md` and `docs/operations/CAPACITY.md`, from `results/bench-ops/v3/` |
| withdrawn figure | `docs/AUDIT_V3.md` I33 |
| loop-lag and GC metrics | `src/sit/ops/runtime.py`, alerts `MonitorLoopStalled`, `GatewayLoopLag` |

## What not to claim

- No users, no production traffic: synthetic load and injected faults on one machine.
- The cloud deployment was validated (`terraform validate`), never applied; the GPU study was
  specified, never run; GitHub Actions never ran on the repository.
- The reviews in `docs/reviews/` are internal AI reviews, not human peer review.
- Nothing here is trading or market-infrastructure experience.
