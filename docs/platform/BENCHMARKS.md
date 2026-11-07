# Platform benchmarks

Measured on 2026-11-07 in the development sandbox with the local kind cluster paused (`docker
pause`), so nothing else ran on the two vCPUs. Raw results are in `results/bench-ops/` (one
directory per library version under `versions/`); the tables below are generated from them by
`python3 -m experiments.bench_ops_report`. These are engineering measurements of this
implementation on this machine, not results of the paper.

Reproduce: `python3 -m experiments.bench_ops` (all benchmarks of the current version) and
`experiments/bench_ops_versions.sh 3 1,100,1000 c84fe8a=c84fe8a a883388=a883388 head=WORKTREE`
(the same harness against older versions of the library, interleaved so slow drift of the
machine does not favour one version).

## What is measured

* **Engine**: synthetic requests, five lifecycle events each, 20 requests per stream per 60 s
  window, three SLOs (`deploy/config/slo.yaml`), delivered in batches of 500 events. Ingest time
  per event; the time of the `advance` that closes one window for every stream (SLO
  classification, sketches, burn rates, alert evaluation); the pickled state per stream; the
  process's resident memory added (which also holds the generated events).
* **Checkpoints**: `save_state` and `load_state` of that engine (HMAC-keyed), median of three.
* **HTTP ingestion**: `sit serve` in a subprocess, four clients posting batches of 500 request
  summaries (three events each) for 20 s, acknowledged as durable, per journal fsync mode.
* **Profile**: cProfile of three windows at 1,000 streams.

Hardware: Intel(R) Xeon(R) Processor @ 2.30GHz, 2 vCPUs, Python 3.13.18, kernel 6.18.44-fc-v310; run with the local kind cluster paused (docker pause); run 2026-11-07T06:13:22Z.

### Versions

| Version | Streams | Ingest (µs/event) | Window close (µs/stream) | State (KB/stream) | Checkpoint save (s) | Checkpoint load (s) | Checkpoint size (MB) |
|---|---|---|---|---|---|---|---|
| `c84fe8a` before (exact int64 burn-rate buffers) | 1 | 1.76 | 233 | 249 | 0.002 | 0.001 | 0.2 |
| `c84fe8a` before (exact int64 burn-rate buffers) | 100 | 1.30 | 194 | 244 | 0.096 | 0.067 | 24.4 |
| `c84fe8a` before (exact int64 burn-rate buffers) | 1,000 | 1.35 | 233 | 244 | 1.116 | 1.164 | 243.6 |
| `a883388` narrow integer buffers | 1 | 1.66 | 223 | 69 | 0.002 | 0.000 | 0.1 |
| `a883388` narrow integer buffers | 100 | 1.14 | 203 | 64 | 0.031 | 0.020 | 6.4 |
| `a883388` narrow integer buffers | 1,000 | 1.12 | 232 | 64 | 0.346 | 0.311 | 63.8 |
| `head` and profile-guided changes | 1 | 1.73 | 195 | 69 | 0.001 | 0.000 | 0.1 |
| `head` and profile-guided changes | 100 | 1.08 | 166 | 64 | 0.030 | 0.021 | 6.4 |
| `head` and profile-guided changes | 1,000 | 1.13 | 193 | 64 | 0.323 | 0.303 | 63.8 |

Medians of 3 interleaved repetitions per version.

### Scaling (current version)

| Streams | Events | Ingest (µs/event) | Events/s | Window close, all streams (s) | Close per stream (µs) | State (KB/stream) | Resident memory added (MiB) |
|---|---|---|---|---|---|---|---|
| 1 | 300 | 1.89 | 529,738 | 0.000 | 181 | 69 | 1 |
| 10 | 3,000 | 1.09 | 914,475 | 0.002 | 155 | 65 | 2 |
| 100 | 30,000 | 1.06 | 939,153 | 0.017 | 169 | 64 | 19 |
| 1,000 | 300,000 | 1.15 | 868,305 | 0.209 | 209 | 64 | 216 |
| 10,000 | 3,000,000 | 1.49 | 671,723 | 2.333 | 233 | 64 | 1605 |

| Streams | Checkpoint save (s) | Load (s) | Size (MB) |
|---|---|---|---|
| 1 | 0.002 | 0.000 | 0.1 |
| 10 | 0.003 | 0.002 | 0.6 |
| 100 | 0.028 | 0.018 | 6.4 |
| 1,000 | 0.394 | 0.271 | 63.8 |
| 10,000 | 4.937 | 5.003 | 638.2 |

### HTTP ingestion

| Journal fsync | Requests/s | Events/s | Ack p50 (ms) | p95 | p99 | max | Batches |
|---|---|---|---|---|---|---|---|
| always | 39,291 | 117,872 | 44.7 | 62.9 | 172.6 | 313.0 | 1574 |
| interval | 39,766 | 119,298 | 42.9 | 56.5 | 276.4 | 448.2 | 1593 |
| never | 41,531 | 124,592 | 41.3 | 54.3 | 253.6 | 414.0 | 1664 |


## What changed and why

**Engine state, 244 KB to 64 KB per stream (issue I2).** The exact burn-rate counts kept three
days of per-window good and bad counts in int64 for each of three SLOs and four rules. They now
start as uint16 and widen to uint32 and int64 only when a count needs it
(`sit/ops/rolling.py`), with the same exact results (property tests in
`tests/test_ops_units.py`). Measured: state per stream 244 to 64 KB, checkpoint of 1,000 streams
1.12 s to 0.32 s to save and 1.16 s to 0.30 s to load, with ingest and window-close costs
unchanged within the run-to-run spread.

**Profile-guided changes (commit after `a883388`).** The profile of the window close at 1,000
streams (`results/bench-ops/versions/a883388/scale10000/profile_engine.txt`) showed 7.9% of the
time in `BurnRule.name`, which formatted two durations into a string for every rule of every
SLO of every stream at every window close (192,000 calls for 4,000 stream-windows), and a second
classification of every finished request against the latency SLOs. The name is now computed
once (`functools.cached_property`, which also works for engines restored from older
checkpoints) and each request is classified once. Measured: window close per stream 232 to
193 µs at 1,000 streams and 203 to 166 µs at 100 streams (medians of three interleaved
repetitions); at 10,000 streams 260 to 233 µs (single runs). Ingest per event is unchanged.

## What the numbers mean for operating it

* One monitor process ingests about 0.7 to 0.9 million events per second in the engine and
  about 120,000 events (40,000 requests) per second over HTTP with durable acknowledgements;
  the reference deployment produces about 2.5 events per second. Throughput is not the limit.
* The limits at scale are pauses: the engine is single-threaded, so a window close of 10,000
  streams (2.3 s) and a checkpoint of 10,000 streams (4.9 s, 638 MB) each stop ingestion while
  they run; requests queue in the HTTP layer (and the gateways buffer) meanwhile. At 1,000
  streams both are under 0.4 s. Past a few thousand streams per monitor, shard the streams
  (`shard` in `deploy/config/sit.yaml`) rather than grow one process. See
  [../operations/CAPACITY.md](../operations/CAPACITY.md).
* The fsync mode barely changes HTTP throughput because each batch is one journal append; the
  acknowledgement tail (p99 170 to 280 ms) comes from four clients sharing one event loop.

## Not measured yet

* **Gateway overhead**: the benchmark ran but recorded no streamed response with content
  through either path, so it produced no number (`results/bench-ops/run.log`); it is being
  fixed and rerun with the cluster paused.
* **Profile of the current version** and a **request-rate sweep** of the HTTP path (review
  06, R11).
* The 10,000-stream run of the oldest version (`c84fe8a`) was not attempted: its state would
  have needed about 2.4 GB plus a pickled copy beside the paused cluster on an 8 GB machine.
