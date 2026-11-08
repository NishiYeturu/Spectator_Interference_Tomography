# Architecture of the SIT operations platform

The research code (`src/sit`, the paper) asks whether a latency distribution widens before an
SLO breach and whether that can be detected early. This platform puts that detector where it
would be used: next to a live LLM-serving system, beside the conventional SRE alerting it would
have to beat, with an incident workflow and bounded, audited mitigations. Everything below runs
and has been tested in this repository; what has not been deployed or measured says so.

Status words follow the project's convention: *implemented and tested*, *implemented, not fully
tested*, *designed, not implemented*, *blocked by environment*, *requires authorization*.

## 1. Components

```mermaid
flowchart LR
  C[clients / load generator] -->|OpenAI-style HTTP, streaming| G[gateway<br/>sit gateway]
  G -->|weighted routing, per-backend bulkheads,<br/>health checks| S[llama.cpp stable]
  G --> K[llama.cpp canary]
  G -->|lifecycle events, NDJSON + bearer token,<br/>durable ack| M[monitor<br/>sit serve]
  G -. OTLP/HTTP spans .-> O[OpenTelemetry Collector]
  P[Prometheus] -->|scrape /metrics| G
  P -->|scrape| M
  P -->|scrape| S
  P -->|kube-state-metrics, cAdvisor| KS[Kubernetes]
  P -->|alerts| A[Alertmanager]
  M -->|its own alerts, v2 API| A
  A -->|webhook| M
  M -->|bounded actions: scale subresource| KS
  M -->|or routing weights, HTTP| G
  GR[Grafana] --> P
  M --- V[(PVC: journal,<br/>checkpoints, audit log,<br/>window outputs)]
```

| Component | Code | What it does | Status |
|---|---|---|---|
| Gateway (measurement point) | `src/sit/ops/gateway.py` | OpenAI-compatible streaming pass-through; weighted routing; per-backend admission limits and queues (bulkheads); active health checks with ejection; emits the request lifecycle (`arrived` ... `completed`/`failed`/`timed_out`/`cancelled`/`rejected`) to the monitor; Prometheus metrics; optional OpenTelemetry spans; bounded fault-injection hooks for drills | implemented and tested |
| Emitter | `src/sit/ops/emitter.py` | per-shard bounded buffers (drop oldest, counted), batching, retries with jittered backoff and `Retry-After`; stream-to-shard by jump consistent hash (`sharding.py`) | implemented and tested |
| Streaming engine | `src/sit/ops/engine.py` and `events.py`, `request.py`, `slo.py`, `rolling.py`, `alerting.py`, `incidents.py` | event-time windows with watermarks; request lifecycle with idempotent, order-checked application; SLO classification; exact rolling burn rates; SRE-Workbook multiwindow alerts; the paper's detector per stream; alert lifecycle, grouping and inhibition; incidents | implemented and tested ([SEMANTICS.md](SEMANTICS.md)) |
| Monitor service | `src/sit/ops/service.py`, `journal.py`, `state.py`, `replay.py`, `config.py` | HTTP ingestion with authentication, backpressure (429) and durable acknowledgement; write-ahead journal; checkpoints (SHA-256 + HMAC); recovery = checkpoint + journal replay; Prometheus exposition; Alertmanager push and webhook; operator API (incidents, kill switch, approvals, audit, configuration reload) | implemented and tested |
| Action controller | `src/sit/ops/actions.py` | bounded mitigations (Kubernetes scale, HTTP JSON, in-memory for tests) with modes `observe`/`dry_run`/`enforce`, authorization with expiry, kill switch, rate limit and cooldown, idempotency keys, verification and rollback, hash-chained audit log ([ACTIONS.md](ACTIONS.md)) | implemented and tested; `enforce` exercised only in drills on the local cluster |
| Rule and dashboard generation | `src/sit/ops/promgen.py` | Prometheus recording and alerting rules, the Alertmanager configuration and ten Grafana dashboards, all generated from `deploy/config/slo.yaml` | implemented and tested (promtool, amtool) |
| Fake engine, load generator, noise | `fakeengine.py`, `loadgen.py`, `noise.py` | a CPU-bound fake model server for tests and the demo; an open-loop Poisson client; the ramped CPU / memory-bandwidth interferer of the paper's testbed | implemented and tested |
| Model servers | `ghcr.io/ggml-org/llama.cpp:server-b12098` (digest-pinned) | SmolLM2-360M-Instruct Q8 on CPU, one per Deployment (stable and canary) | deployed locally |

## 2. Request and telemetry path

1. A client sends a chat completion to the gateway. The gateway picks a backend by weight among
   the healthy ones, records `arrived`, and admits the request into that backend's bulkhead
   (`--max-concurrency` slots, a bounded queue, a queue timeout); a full queue answers 429 and
   records `rejected`.
2. While the response streams, the gateway records `started`, `first_token` (first event that
   carries text) and the terminal event, with output tokens. Each record goes into the emitter's
   buffer for its shard; the request itself never waits for telemetry.
3. The emitter posts batches to the monitor (`POST /v1/events`). With `ack: durable` the monitor
   answers 200 only after the batch is in its journal; a full ingest queue (256 batches or
   200,000 events, whichever comes first) answers 429 with `Retry-After`, and the emitter backs
   off. Records refused individually (malformed, unknown stream, too far in the future) are
   counted by reason, never silently dropped.
4. The monitor's single consumer applies batches to the engine in journal order; a ticker
   advances the processing clock once a second, which closes windows whose end is older than the
   allowed lateness. A tick that finds the queue full is applied right after the consumer's
   current input, so a backlog cannot stop the clock. Each closed window yields SLO counts, burn rates, quantile sketches, the
   detector's score and alarm, and alert evaluations ([SEMANTICS.md](SEMANTICS.md)).
5. Alerts go to Alertmanager next to Prometheus's own (the conventional path is independent of
   the monitor). Alertmanager groups by stream and calls the monitor's webhook; the monitor turns
   notifications into incidents and asks the action controller what may be done.

**Delivery guarantee.** At-least-once delivery with idempotent application: an acknowledged event
affects the state exactly once within the deduplication rules. This is not end-to-end
exactly-once: a full gateway buffer drops its oldest records, and a gateway crash loses its
unsent buffer; both appear as missing telemetry, never as good requests (SEMANTICS.md section 4).

## 3. Deployments

| Environment | Where | What runs | Status |
|---|---|---|---|
| Docker Compose | `deploy/compose/` | gateway, monitor, two llama.cpp servers, Prometheus, Alertmanager, Grafana, Collector (+ Jaeger, load generator profiles) | ran with a real model, 2026-11-07 ([OPERATING_RECORD.md](../operations/OPERATING_RECORD.md), Run 1) |
| kind (local Kubernetes) | `deploy/k8s/base`, `overlays/kind`, `scripts/local/kind-up.sh` | the same, plus HPAs, PDBs, NetworkPolicies (enforced by a firewall-only kube-router add-on on this host), RBAC, kube-state-metrics, metrics-server, the batch tier | deployed and exercised by the drills (Run 2) |
| GKE Autopilot | `deploy/terraform/gcp`, `overlays/gke`, `scripts/cloud/deploy-gke.sh` | the same images from Artifact Registry, Workload Identity, GitHub OIDC | infrastructure code validated; **not deployed** (requires the owner's project, authorization and a budget) |

All containers run as non-root with read-only root filesystems, no privilege escalation, all
capabilities dropped and the `RuntimeDefault` seccomp profile; the namespace enforces the
`restricted` Pod Security Standard. Images are digest-pinned (`deploy/k8s/images.lock`), the
Python dependencies hash-locked (`deploy/docker/requirements-*.lock`).

## 4. Design decisions

Each choice is the smallest that meets a requirement; alternatives were rejected for a stated
reason, not by default.

| Decision | Why | Rejected alternative |
|---|---|---|
| The gateway is the measurement point | it sees every request's lifecycle, including requests the model server never saw (rejected, timed out in the queue); llama.cpp's own metrics cannot | sidecar or eBPF capture: more moving parts for the same events |
| HTTP push with a durable acknowledgement and a write-ahead journal | gives at-least-once delivery and crash recovery with one process and one volume | a message broker (Kafka, NATS): another stateful system to operate, for request rates (under one per second here) far below the rate at which one monitor's memory bounds start refusing (about 1,350 requests/s at a 4:1 split; [../operations/CAPACITY.md](../operations/CAPACITY.md), measured in [BENCHMARKS.md](BENCHMARKS.md)) |
| Partition by stream (designed, not deployed) | the engine's state is per stream, so streams partition cleanly: the gateway routes each stream to a monitor by jump consistent hash (adding a shard moves about 1/(n+1) of the streams) and a monitor refuses streams it does not own (`sharding.py`). The manifests run one monitor; a sharded deployment still needs a per-pod shard index, per-shard monitor URLs in the gateways, a single action controller and a resharding procedure | a distributed stream processor: needed only beyond one monitor's bounds |
| Event-time windows with a watermark and allowed lateness | latency windows must not depend on network delay; closed windows never change, so replays and alerts are deterministic | processing-time windows: simpler but wrong under delay and replay |
| Alertmanager is the single router | Prometheus's alerts and the engine's land in one grouping, inhibition and notification policy, and the conventional alerts are still evaluated and grouped without the monitor, but every receiver is the monitor's webhook, so nothing is delivered while it is down (final review 09; a receiver independent of the monitor is not configured) | the monitor routing its own alerts: two policies to keep consistent |
| Actions are a separate controller with `dry_run` as the committed mode | the detector stays observe-only (the paper's setting); every change is bounded, audited and reversible; enabling changes needs a dated authorization | acting directly from the detector |
| Kubernetes scale subresource with RBAC on named deployments | the smallest permission that can roll back a canary or pause a batch tier | a cluster-wide service account, an operator with CRDs |
| Rules and dashboards generated from the SLO file | one source of truth; promtool tests check the generated rules | hand-written rules that drift from the SLOs |
| Python only | the monitor's limits are its memory bounds and the pauses of work done on one event loop, which grow with streams and with requests per window ([../operations/CAPACITY.md](../operations/CAPACITY.md)); the profile is flat and interpreter-bound, so a compiled language would shrink the constants, not the growth. Known unexploited batching: the close inserts sketch values one at a time (`DDSketch.add_many` exists) | C++/Rust components: no measured need |
| No service mesh, no custom operator, no second cloud | nothing the platform needs depends on them | |

## 5. Failure modes

Each line names what the design does; the drills ([../operations/DRILLS.md](../operations/DRILLS.md)) say which of them held when exercised, and where one did not, the line says so.

| Failure | What happens | Detection |
|---|---|---|
| monitor crashes | gateways buffer telemetry (bounded); on restart the monitor loads its newest valid checkpoint and replays the journal; events older than the lateness are counted late | `MonitorDown`, `MonitorAbsent`, `sit_ingest_records_total{status="late"}` |
| newest checkpoint corrupt | its SHA-256 or HMAC check fails; recovery uses the previous checkpoint and replays more journal | `sit_recovery_*` metrics, log line |
| journal torn mid-write | the torn tail is truncated; damage anywhere else stops recovery with an error rather than skipping inputs | refusal to start |
| Prometheus down | conventional alerts and dashboards stop; the engine keeps evaluating and pushes its own alerts | `Watchdog` stops (an external dead man's switch would page) |
| Alertmanager down | no notifications, so no incidents from either path; the monitor's push fails and is counted | `sit_alertmanager_pushes_total{result="error"}` |
| Collector down | spans are dropped by the batch processor; serving and metrics are unaffected | collector absent from targets |
| Kubernetes API denies the action | the write fails, the audit log records it, the incident stays open for a human | audit `failed`, incident timeline |
| a second actor fights the action | verification fails and the controller rolls back once instead of fighting, if the fight shows within `verify_hold` (15 s); a later revert raises `MitigationReverted`. Drill C5's first run, before the hold existed, showed the gap: verification accepted the target in the 2 s before the second actor's next write, the action recorded `succeeded`, and only the drift detector saw the revert (AUDIT_V3 I55) | audit `rolled_back` with `did not hold`; audit `drift`, `MitigationReverted` |
| clocks disagree | events too far in the future are refused as `future`; events behind the watermark are `late` | `TelemetryFromTheFuture` (since drill C3, I54), ingest counters by status |
| model server down | the gateway's health checks eject it within two intervals; traffic goes to the healthy backend | `BackendEjected` |

## 6. Security boundaries

Ingestion needs a bearer token, operator endpoints a different one, the gateway's admin API a
third; tokens are mounted from a Secret with only the keys each component reads. Checkpoints
carry an HMAC under a separate key and are refused if it does not verify. NetworkPolicies deny
ingress by default and allow only the flows in the diagram. The monitor's service account may
`get` and `patch` the `scale` of exactly two named Deployments. The threat model, scans and
findings are in [../security/THREAT_MODEL.md](../security/THREAT_MODEL.md).

## 7. Not built

Multi-replica monitor high availability (one replica, recovered from its volume: an outage
loses monitoring for the restart, not data the gateway still buffers); a sharded monitor
deployment (the routing exists, the deployment does not: section 4); multi-region;
GPU serving (the GPU study is an executable protocol, not a result: [../GPU_EXPERIMENT.md](../GPU_EXPERIMENT.md));
a live cloud deployment.
