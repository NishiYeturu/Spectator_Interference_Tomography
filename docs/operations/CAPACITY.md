# Capacity

How much each part of the platform uses, how far it stretches, and what to change when it does
not. Measurements come from the platform's own records (Prometheus in the kind cluster, the
monitor's volume) and from the benchmarks in
[../platform/BENCHMARKS.md](../platform/BENCHMARKS.md); every number names its source. Nothing
here was measured on GKE, which has never been deployed (COSTS.md).

## The development cluster

One kind node inside the sandbox: two vCPUs (Intel Xeon at 2.3 GHz) and 8 GB of memory shared
with the host's other work, no swap. The control plane and kube-system request about 0.9 CPU.

### Requests, limits and measured use (kind overlay)

| Workload | Replicas | CPU request | Memory request / limit | Measured CPU (avg, max) | Measured memory (max) |
|---|---|---|---|---|---|
| llm-stable (llama.cpp, SmolLM2-360M Q8, `-t 1`) | 1 (autoscaler pinned at 1) | 200m | 768Mi / 1536Mi | 0.19 / 0.33 cores | 1367 MiB before `--cache-ram 128` (then OOM-killed twice); 908 MiB after |
| llm-canary | 1 | 200m | 768Mi / 1536Mi | 0.03-0.06 cores | 723-1157 MiB |
| gateway | 2 (autoscaled 2-4) | 50m | 128Mi / 512Mi | under 0.012 cores | 81-101 MiB |
| monitor | 1 | 50m | 256Mi / 1Gi | under 0.011 cores | 92 MiB |
| prometheus | 1 | 50m | 256Mi / 1Gi | 0.005 cores | 110 MiB |
| grafana, alertmanager, collector, kube-state-metrics | 1 each | 20-50m | 64-128Mi / 256-512Mi | under 0.006 cores each | 21-196 MiB |
| batch-cpu (noise for drills and E1) | 0, scaled up by faults | 10m | 160Mi / 256Mi | 0.38-0.39 cores per replica at full duty | 192 MiB |

Measured over 05:25-06:05 UTC on 2026-11-07 (`max_over_time` of container metrics, one-minute
steps), with the load generator at 0.5 requests/s and drills running, before the load
generator asked for every token (`--ignore-eos`); with every request now generating 24 tokens
the model servers' CPU is higher and has not been measured separately. The queries were run by
hand and their output was not saved (review 02); the ownership report
(`scripts/ops/ownership_report.py`) now records its queries and results. The "908 MiB after"
rests on at most two minutes of data after the fix (OPERATING_RECORD.md), so it is a first
reading, not a steady state.

What the table says: **the model servers are the only real consumers**, and the node is
overcommitted on CPU by design: each llama.cpp server can use a whole CPU when it generates, two
of them plus a batch replica or two exceed two vCPUs, and that contention is what drill 1 and
experiment E1 inject. A second stable replica would add a third CPU-bound server, which is why
the kind overlay pins its autoscaler at one replica (review 09). Memory was the binding limit
until the prompt cache was bounded (I11).

### Disk

On the monitor's volume after about two and a half hours of operation (06:50 UTC): journal
3.1 MB, checkpoints 1.6 MB (three kept), window outputs 0.6 MB (454 records), audit log 20 KB.
Prometheus keeps seven days or 3 GB, whichever comes first (35.7 MB at this point). The budget
for larger deployments is below (the monitor's disk budget).

## The monitor

### Bounds, and the request rates at which they refuse

The monitor holds a record for each request from its first event until the window of its
terminal event closes, which with the deployed 60 s windows and 30 s allowed lateness is up to 90
s after the request finished; then it keeps the request's id for deduplication for
`dedup_retention` (600 s, ten windows). Four memory bounds refuse new requests (as
`inflight_full` or `stream_limit`; `MonitorAtCapacity` tickets within two minutes). Ingest is
journal-first, so the gateways were told such a request was accepted: it is missing from every
SLO, not counted as bad. Review 02 found that an earlier version of this page took the in-flight
caps for concurrency limits; they bound records held, open or finished.

| Bound (deployed value) | Counts | Refusals start when | Deployed configuration (d = request duration) |
|---|---|---|---|
| `engine.max_inflight_per_stream` (100,000) | records held by one stream | λ_stream x (d + 90 s) reaches it (just before a window closes) | about 1,090 requests/s on one stream (d = 2 s) |
| `engine.max_inflight_total` (500,000) | records held by all streams | λ x (d + 90 s) reaches it | about 5,400 requests/s |
| `engine.max_dedup_total` (1,000,000) | ids kept for deduplication | λ x 600 s reaches it (ten windows of finished requests) | about 1,670 requests/s |
| `engine.max_streams` (1,000) | streams | a new stream appears | |
| `server.queue_events` (200,000) | events waiting for the engine | the engine falls behind its input | HTTP 429 before parsing; the gateways keep the batch and retry |

With two streams at 4:1 (the reference split) the per-stream bound binds first: the stable stream
reaches it at about 1,360 requests/s in total. These are derived from the configuration with
uniform completions and no bursts. The third harness checked them over HTTP, 13 minutes per rate, with the deployed configuration and two streams at 4:1: every event was applied at 1,000 and 1,250 requests/s, and at 1,500 requests/s the per-stream bound refused 6.1% of the events (`inflight_full`), as the table predicts (BENCHMARKS.md, "Sustained ingest").

### Memory

Measured by the third harness (BENCHMARKS.md; `bytes` and `ckpt`) at commit `205b4e3`: an open
request record takes about 366 bytes of memory (107 pickled), a finished one waiting
for its window 398 (123), a deduplication id 260 (50); a stream's own state
(three SLOs, four burn-rate rules each, three days of windows) 63 KB pickled and about
31 KiB resident. So, with S streams, R held records and D deduplication ids:

* **steady state:** E ≈ S x 31 KiB + R x 398 B + D x 260 B, plus the ingest queue
  (below);
* **checkpoint** (every 60 s): E plus one pickled copy P ≈ S x 63 KB + R x 123 B +
  D x 50 B; the copy is hashed and authenticated in place (review 02 found a second copy,
  made only to compute the MAC, and a whole-file read of the oldest checkpoint after every
  checkpoint; both are gone);
* **recovery:** the checkpoint is read once (P) and unpickled (E), then the journal replays;
  measured peaks are in BENCHMARKS.md (1,000 streams: payload 61 MiB, saving peaks 126 MiB above the engine, loading 164 MiB above the start; 3,000 streams: payload 184 MiB, saving peaks 244 MiB above the engine, loading 489 MiB above the start);
* **backup:** a few MiB in the monitor and in the job, whatever the state's size (the archive is
  written from open files by a worker thread and streamed);
* **ingest queue:** up to `server.queue_events` (200,000) events, each held in its wire form (to
  journal) and parsed (to apply): about 409 bytes each, 78 MiB when full.

At the bounds (1,000 streams, 500,000 held records, 1,000,000 deduplication ids, a full queue)
this formula gives about 547 MiB steady and 714 MiB at a checkpoint. **It underestimates** (final review 02): it leaves out the ~99 MiB a fresh process holds, takes 31 KiB per stream where the 3,000-stream load measured ~89 KiB, and adds one checkpoint payload where measured saves peaked at 1.3-2.1 payloads; corrected for those alone the bounds need 0.85-1.02 GiB, and the three sustained runs' measured peaks exceeded the formula by a further 143-214 MiB. So the deployed bounds may not fit the 1 GiB limit: the monitor could be killed at a checkpoint at the bounds. No run came near them (largest: 857,149 ids, 641 MiB). Open: lower the bounds to a measured point or raise the limit, and measure at the bounds

### The monitor's disk budget

Everything lives on the monitor's 1 Gi volume:

| Item | Size | Bounded by |
|---|---|---|
| journal | the active segment (up to 64 MiB) plus inactive segments the oldest kept checkpoint still needs: input of about three minutes, at about 108 bytes per journaled event (five events per request) | compaction after each checkpoint; only whole inactive segments are deleted |
| checkpoints | (`keep_checkpoints` + 1) x P: three kept, and a fourth while one is written | `keep_checkpoints` |
| window outputs | at most (`outputs_keep` + 1) x `outputs_max_bytes` = 128 MiB (about 0.25 MB an hour per two streams) | rotation (review 02) |
| backup in progress | the compressed checkpoint and journal, while one is served | one at a time |
| audit log | kilobytes per action | none (small) |
| `pre-restore-*` | the state a forced restore moved aside | the operator deletes it after checking the restore |

Total ≈ 4.5 x P + journal + 128 MiB. With the 1 Gi volume that leaves room for P up to about
150 MiB: more than the 1,000-stream bound at low request rates (2,000 streams' state is about
129 MB), fewer streams at high ones (at 1,000 requests per
second the held records and deduplication ids add about 39 MiB to P). Size the volume
from this formula, not from the stream count alone; `StateVolumeFillingUp` warns about 11 hours
ahead and `VolumeNearFull` at 90%. The backups volume (1 Gi) holds 48 archives: about
48 x 0.5 x (P + journal).

### Pauses: one event loop does everything

The monitor runs ingest, window closes, checkpoints, backup snapshots and its probes on one
asyncio event loop; while one of them runs, the others wait (HTTP requests queue, the gateways
buffer). Measured by the third harness at commit `205b4e3`: a window close at 20 requests per
stream per window takes about 227 µs per stream (0.45 s for 2,000
streams), and each finished request adds about 5.6 µs, so a close grows with traffic
as well as with streams (review 04); a checkpoint of 1,000 streams takes 0.33 s. Run as a
whole at the stream bound then configured (2,000 streams at 667 requests/s for 11 minutes, with window closes, 12 checkpoints and one backup), every event was applied, but the monitor's slowest answer to its health check took 1,362 ms: checkpoints of 154 MB took 1.15 s each on the loop, over the 1 s at which `MonitorLoopStalled` tickets (AUDIT_V3 I40). At 1,000 streams and the same per-stream traffic (333 requests/s, run separately at `ffa7838`) the slowest answer took 667 ms and checkpoints 0.60 s, so the deployed `engine.max_streams` is now 1,000. The consumer now yields between inputs, so a backlog no longer runs as one uninterrupted step, and
`sit_event_loop_lag_seconds` measures what the loop really did (`MonitorLoopStalled` at over 1 s,
repeatedly; the readiness probe fails after 8 s).

### Guidance

Up to 1,000 streams per monitor (`engine.max_streams`; the largest size measured with every
stall under 1 s; at 2,000 the checkpoints stalled the loop for over a second), and request rates below the bounds above (about 1,360 requests/s at a 4:1 split; at 1,250
requests/s with two streams, checkpoints took 0.71 s and 2 of about 7,700 loop-lag samples
exceeded 1 s). Beyond
either, the plan is to partition streams across monitors, which is **designed, not
deployable**: the gateway can route a stream to a monitor by jump consistent hash and a monitor
refuses streams it does not own (`src/sit/ops/sharding.py`), but the manifests run one monitor
with a static `shard.index`, the gateways are given one monitor URL, every shard would run its
own action controller, and there is no resharding procedure. Until those exist, the answer to
"more streams" is a bigger monitor (memory per the formula above) or fewer streams.

### What breaks first at 10x and 100x

* **10x the request rate** (5-8 requests/s): the model servers saturate first. By the first rate that failed, one stable model server keeps its TTFT p95 within the 2 s objective up to about 0.5 request/s (the step at nominal 0.75, realized 0.83, failed), and it saturates between about 0.9 and 1.5 requests/s (`results/operations/inference-knee/20261107T142347Z/`): 10x is roughly ten to sixteen such servers. The
  monitor and the gateways are far from their limits.
* **100x the request rate** (50-80 requests/s): beyond what the development cluster's model
  servers can serve at all; the monitor would still apply every event (its bounds refuse from
  about 1,360 requests/s at 4:1), and its journal would hold about 8 MB of input across
  the three kept checkpoints.
* **100x the streams** (200): memory and pauses stay small (a 200-stream close is milliseconds);
  the export cap (`metrics.max_streams`, 200) starts dropping per-stream series, by name, after
  the priority streams.
* **1,000x the streams** (2,000): over the stream bound (1,000), so new streams are refused.
  Raising the bound to 2,000 means checkpoints of about 129 MB every minute, four of them on
  the volume, that held the event loop for over a second when measured (AUDIT_V3 I40), and
  closes of 0.45 s; the next step is the sharded deployment that does not exist yet.

## The gateway

Per gateway replica and per backend, four requests are forwarded at once and 32 more wait up to
10 s (`--max-concurrency 4 --max-queue 32` in the deployment; bulkheads: a slow backend cannot
take the other's slots); with the two replicas the autoscaler keeps at its minimum, that is 8
forwarded and 64 waiting per backend in total. The connection pool to the backends has no limit
of its own, so the bulkheads are the only queue (an earlier version capped it at aiohttp's
default of 100 connections, below what `max_concurrency` allows: review 04). A request body is at most 256 KiB and all bodies held at
once at most 32 MiB, so a gateway's memory is bounded by roughly 100 MiB of its own plus the
open streams' buffers. Its own CPU per request is small (under 0.012 cores at 0.5 requests/s).
It timestamps first tokens in its event loop, so its loop lag is an error in every TTFT it
reports; `sit_gateway_event_loop_lag_seconds` measures it (`GatewayLoopLag` above 100 ms), and
the added TTFT and the timestamp error are in BENCHMARKS.md (third harness).

## Inference

Inference is the first limit of this deployment. Each version runs one llama.cpp server
(SmolLM2-360M, Q8, `-t 1 -np 2`: one thread, two parallel slots); the stable version scales to one
replica on kind and two in the cloud, the canary does not scale. Under E1's memory-bandwidth
noise at 0.8 requests/s, windows already exceeded the 2 s p95 TTFT objective. **Rerun with three repetitions per rate** (2026-11-07 19:40-20:08 UTC, clean tree `c842b0f`, the same method; `results/operations/inference-knee/20261107T193958Z/steps.json`): at nominal 0.25 and 0.5 requests/s (realized 0.21-0.25 and 0.43-0.52) every repetition stayed within the objective (TTFT p95 0.29-0.68 s); at nominal 0.75 (realized 0.75-0.83) two of three exceeded it (2.41 and 2.18 s) and one did not (0.82 s), so by the first failing rate the knee is 0.5 request/s, and near 0.8 the outcome depends on the run. The first run, one repetition per rate, measured directly against the stable server (port-forwarded, no gateway, one connection per request, the load generator's requests, the canary idle, nothing else running; `results/operations/inference-knee/20261107T142347Z/steps.json`; one 150 s step per rate), on a tree with uncommitted changes: Rates are realized (requests sent over 150 s), which differ from the nominal ones by up to 11%: the TTFT p95 was 0.28 s at 0.25 requests/s and 0.27 s at 0.45; then 2.10 s at 0.83 (over the objective) and 1.87 s at 0.89, about 130 requests each, so the server sits at the objective there and the difference between the two steps is sampling; and the server saturated by 1.47 (p95 14 s) and 1.95 (41 s). The record's `knee_rate_req_per_s` (1.0) is the highest passing step over a sweep that was not monotone; by the first failing step, as review 03 requires, one server's usable rate within the objective is about 0.5 request/s. E1's 0.8 requests/s at 4:1 put about 0.64 on it, and the canary's 0.16 runs on the same two vCPUs, so E1 and the drills run at the edge of capacity (review 03, M4).
This is a stand-in for a real model, chosen so the whole platform fits on one sandbox. For real traffic
the model servers move to GPUs (the GPU study's harness in `scripts/gpu_experiment/` is written
but has not run), and capacity is then set by the serving engine's batch size and KV-cache
memory, which the platform observes but does not manage.

## On GKE (designed, not deployed)

The GKE overlay requests 2.51 vCPU and 6.56 GiB at the autoscalers' minimums and 3.71 vCPU and
8.81 GiB at their maximums (model servers at one CPU and 2 GiB each; the monitor and Prometheus at
1 GiB, since Autopilot makes limits equal to requests). COSTS.md prices that at about $105 to
$152 per month on Autopilot ($31 to $45 on Spot), with the management fee covered by the free
tier credit. Nothing on GKE has been measured.
