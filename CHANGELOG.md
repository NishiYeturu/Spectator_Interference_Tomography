# Changelog

No release has been made since 0.1.0: the package version stays 0.1.0, and nothing below is
tagged. The two unreleased sections describe the manuscript versions v0.2 and v0.3 and the
software that came with them.

## Unreleased: v0.3 (November 2026)

The operations platform, and a revision of the manuscript's summaries.

- `sit.ops`: an OpenAI-compatible gateway that records each request's lifecycle (arrival,
  admission, start, first token, completion) with bulkheads, bounded bodies and fault hooks for
  drills; a streaming engine with event-time windows, lateness, deduplication, timeouts and
  per-stream SLOs; multiwindow burn-rate alerts, an alert router and an incident workflow; an
  action controller with dry run by default, authorization with targets and expiry, bounds,
  rate limits, idempotency, verification of the observed state, rollback, a durable kill switch
  and a hash-chained audit log; a write-ahead journal with authenticated checkpoints and
  recovery; generators for the Prometheus rules, the Alertmanager configuration and the Grafana
  dashboards; a load generator and a noise injector.
- Deployment: Kustomize base with kind, kind-e1 and GKE overlays (probes, budgets, autoscalers,
  NetworkPolicies, least-privilege RBAC), Docker Compose, promtool rule tests, Terraform for GCP
  (validated, never applied), CI/CD workflows (checked locally, not yet run on GitHub).
- Operations: owner manual, runbooks for every alert, incident response, SLO policy, release,
  rollback and disaster-recovery procedures, capacity and cost notes, scheduled health checks
  and backups, an operating record, incident drills with machine-generated records, and
  benchmarks of the engine and the service.
- Experiment E1, a closed-loop engineering pilot on the local cluster (`docs/PROTOCOL_E1.md`).
- Manuscript v0.3 (`paper/v3/`): the summaries of the registered results rescoped after an
  internal AI review board (`docs/reviews/`); every change in `paper/v3/REVISION.md`; v0.2 kept
  unchanged. A post hoc missing-TTFT sensitivity option for the one-year trace.
- Measurement after the second review wave: a third benchmark harness that refuses uncommitted
  trees and reports ranges (`experiments/bench_ops_v3.py`; sustained ingest, stalls at the stream
  bound, checkpoint memory, the gateway's timestamp error); the stream bound lowered to 1,000
  after checkpoints stalled the event loop for over a second at 2,000; the inference knee of one
  model server (`scripts/ops/inference_knee.py`); restore drills into a new volume
  (`scripts/drills/restore_drill.py`); the coverage gate passing again with in-process tests of
  every platform command.
- Serving fixes from review 03: deadlines from arrival that cover the wait for response headers,
  broken or erroring streams counted as failures and shown to the client as an error event, a
  client leaving cancels its request, an output-token cap, and an `EmptyCompletions` ticket.
- Found by drill 12: every counter series an alert rule takes a rate of now exists at zero from
  start-up. Before, a labelled series appeared at its first increment, so `increase()` missed the
  first bad reload, failed action or timeout and `ConfigReloadFailed` never fired (I50).
- Also from the drills: the incident flow's Alertmanager group interval is 1 minute (a ticket
  joining a known group waited up to 5, past drill C4's fault: I53); a `TelemetryFromTheFuture`
  ticket for events refused as stamped ahead (drill C3's clock skew raised nothing for ten
  minutes: I54); the drill harness returns a changed Deployment to its exact revision (I51) and
  runs its load as Jobs that pod security admits, stopping when a fault does not apply (I52).
- From review 12 (portfolio claims): tests for every action-controller safety requirement, the
  affected stream in every audit record, a manifest check for llama.cpp's cache bound, and
  portfolio figures written from the drill records.
- Fixes found by running the platform, each with a test: a zero replica count omitted by the
  Kubernetes API that undid every scale-to-zero action, inputs that could make the monitor
  unrecoverable, llama.cpp's prompt cache growing into its memory limit, and others listed in
  `docs/AUDIT_V3.md`.
- After internal reviews 02 and 04 (capacity, low latency): the 40,000 requests/s ingest figure
  withdrawn; a deduplication bound (`engine.max_dedup_total`); `max_streams` 10,000 to 2,000;
  checkpoints read and authenticated with one payload copy; backups streamed from a worker
  thread in bounded memory, and restores staged so that a failure leaves the state untouched;
  rotation of the window outputs; event-loop lag, GC pauses and the state volume's free space as
  metrics, with alerts (`MonitorLoopStalled`, `GatewayLoopLag`, `StateVolumeFillingUp`,
  `MonitorAtCapacity`; `BackupStale` at 75 minutes); 429 before parsing when the ingest queue is
  full, each batch parsed once, and a consumer that yields between inputs; CR-only SSE framing
  and an unbounded upstream pool in the gateway; a third benchmark harness that refuses
  uncommitted trees; a restore drill into a new volume; an inference-knee measurement.
- After the final acceptance review's first round (roles 05 to 08): a failed journal write is
  truncated away or the journal refuses further appends; `fsync: interval` syncs on a timer, not
  only inside a later append; a request whose terminal event arrives late is counted late and
  not also missing; windows behind a clock moved by the start-up grace close in bounded steps;
  every attempted action write counts against the rate limits.
- Found by drill C5 (I55): an action's change must hold for `verify_hold` (15 s by default)
  before verification passes; undone within it, it fails verification and is rolled back once.
- After round 2 of the final review (I58): the action audit log truncates a failed write and
  stops on a failed fsync, so a full volume no longer leaves the monitor unable to start; a
  journal or audit log that refuses appends fails readiness and pages (`StateWriteFailed`,
  `sit_state_write_failed`); a refused journal record is removed, a failed rotation stops the
  journal cleanly and `close()` never raises; the `fsync: interval` timer syncs every record
  within one interval.
- Research, post hoc after final review 07: a labels-only variant of the one-year trace's
  missing-TTFT analysis (the detectors see measured TTFTs, the truth counts a missing TTFT as
  slow) with a check that its decisions equal the registered ones; the guarantee study on the
  one-year trace (`--only chutes`); a table of per-run and chained bounds for every stratum.

## Unreleased: v0.2 (November 2026)

Measured production latency, a larger testbed campaign and sharper theory.

- Registered studies on four public production traces (an agentic trace, BurstGPT, a
  coding-agent trace and a one-year serverless serving trace) and a second, larger testbed
  campaign (Campaign B), each with its protocol, deviations and a re-verification by separate
  code.
- Theory re-derived from the code with a tighter constant, variable delays and bounds on
  adaptation speed and on runs of false alarms; adversarial and exhaustive tests.
- Library: checkpoint and restore with bit-exact replay and optional HMAC authentication,
  validated configuration, monitoring counters, one request-record format with integrity checks,
  benchmark and fault-injection suites; a GPU study harness, dry-run tested, not executed.
- A remediation after an external technical audit (`docs/REMEDIATION.md`).

## 0.1.0 (2026-11-04)

First release: a single contribution, calibrated early warning of p95 latency SLO breaches.

- `sit` library: streaming detector with self-derived delayed labels; bounded quantile-sketch
  windows; split-conformal, PAC and delayed-feedback tracking calibration (guarantees in
  `docs/GUARANTEE.md`); SIT-forecast, SIT-level and SIT-spread scores; seven classical
  baselines; Prometheus histogram adapter; command-line interface.
- CPU LLM-serving testbed (llama.cpp, Azure LLM inference trace replay, seeded noisy neighbor)
  and the 28-run pre-registered campaign with its raw data.
- Pre-registered evaluation harness, RCAEval RE2 benchmark evaluation, synthetic checks,
  efficiency analysis, and a reproduction pipeline with a SHA-256 manifest.
- Paper sources (TMLR, preprint, arXiv bundle, workshop version), claims table, reviews and
  release documentation.

Earlier numbers from the project's first version are withdrawn; see `docs/V1_AUDIT.md`.
