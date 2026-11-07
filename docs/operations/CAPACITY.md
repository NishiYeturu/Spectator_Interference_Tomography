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
the model servers' CPU is higher and has not been measured separately.

What the table says: **the model servers are the only real consumers**, and the node is
overcommitted on CPU by design: each llama.cpp server can use a whole CPU when it generates, two
of them plus a batch replica or two exceed two vCPUs, and that contention is what drill 1 and
experiment E1 inject. A second stable replica would add a third CPU-bound server, which is why
the kind overlay pins its autoscaler at one replica (review 09). Memory was the binding limit
until the prompt cache was bounded (I11).

### Disk

On the monitor's volume after about two and a half hours of operation (06:50 UTC): journal
3.1 MB, checkpoints 1.6 MB (three kept), window outputs 0.6 MB (454 records), audit log 20 KB.
The journal is compacted to what the retained checkpoints need, so it stays small; the outputs
file grows by about 0.25 MB per hour with two streams and is never rotated (open: rotate it or
ship it elsewhere before running for weeks). Prometheus keeps seven days (35.7 MB at this point).

## The monitor

From the benchmarks (one process, two vCPUs, cluster paused):

* Ingest: 0.7-0.9 million lifecycle events per second inside the engine; about 40,000
  requests (120,000 events) per second over HTTP with durable acknowledgements. The reference
  deployment sends about 2.5 events per second.
* State: 64 KB per stream (three SLOs, four burn-rate rules each, three days of 60 s windows).
  10,000 streams: 638 MB of state.
* Requests in flight: about 360 bytes each (record, id and expiry index; `tracemalloc` over
  100,000 started requests in one stream, 2026-11-07). The engine refuses new requests beyond
  `engine.max_inflight_total` (500,000 in the deployed configuration, about 180 MB) as well as
  beyond the per-stream cap. Finished requests are remembered for deduplication for
  `dedup_retention` (600 s): at the reference load that is negligible, at 10,000 requests per
  second it would be 6 million ids, which no cap bounds yet (THREAT_MODEL D2).
* Pauses, the real limit: the engine is single-threaded, so closing a window for every stream
  and writing a checkpoint stop ingestion while they run. At 1,000 streams: 0.21 s per window
  close and 0.39 s per checkpoint. At 10,000 streams: 2.3 s and 4.9 s, every 60 s.

**Guidance:** up to about 2,000 streams per monitor (pauses under a second); beyond that, shard
the streams across monitors (`shard.index` and `shard.count` in `deploy/config/sit.yaml`; each
gateway sends a stream to the shard that owns it) rather than give one process more memory.
The memory limit of 1 GiB on kind fits about 10,000 streams of state but not a pickled copy of
it during a checkpoint; raise it with the stream count (state + checkpoint copy + 100 MB).

## The gateway

Per backend, eight requests are forwarded at once and 32 more wait up to 10 s (bulkheads: a slow
backend cannot take the other's slots). A request body is at most 256 KiB and all bodies held at
once at most 32 MiB, so a gateway's memory is bounded by roughly 100 MiB of its own plus the
open streams' buffers. Its own CPU per request is small (under 0.012 cores at 0.5 requests/s);
the overhead it adds to time to first token is in BENCHMARKS.md once measured.

## Inference

One CPU per model server serves SmolLM2-360M at a few requests per second at most; this is a
stand-in for a real model, chosen so the whole platform fits on one sandbox. For real traffic
the model servers move to GPUs (the GPU study's harness in `scripts/gpu_experiment/` is written
but has not run), and capacity is then set by the serving engine's batch size and KV-cache
memory, which the platform observes but does not manage.

## On GKE (designed, not deployed)

The GKE overlay requests 2.51 vCPU and 5.06 GiB in total (model servers at one CPU and 2 GiB
each). COSTS.md prices that at about $100 per month on Autopilot ($30 on Spot), with the
management fee covered by the free tier credit. Nothing on GKE has been measured.
