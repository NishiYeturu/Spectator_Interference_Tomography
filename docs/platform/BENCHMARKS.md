# Platform benchmarks

Engineering measurements of this implementation in the development sandbox (two vCPUs, the local
kind cluster paused with `docker pause`), not results of the paper. There are two harnesses:

* the **third harness** (`experiments/bench_ops_v3.py`, results in `results/bench-ops/v3/`,
  tables by `python3 -m experiments.bench_ops_v3_report`), written after two internal AI reviews
  (02 and 04) found the first one's results unidentifiable and its HTTP figure a burst. It
  refuses to run on a tree with uncommitted changes, records the commit, and reports ranges;
* the **first harness** (`experiments/bench_ops.py`, results in `results/bench-ops/`), run at
  06:12-06:16 UTC on 2026-11-07. Its tables stay below as they were measured, with the
  reviewers' corrections.

## Third harness

**What it found** (details in the tables below):

* **Sustained ingest.** With the deployed configuration and two streams at 4:1, every event was applied at 1,000 and 1,250 requests/s for 13 minutes each; at 1,500 requests/s the per-stream bound refused 6.1% of the events, as CAPACITY.md predicts (refusals from about 1,360 requests/s).
* **Stalls.** At the then-configured stream bound (2,000 streams, 667 requests/s) every event was applied but checkpoints of 154 MB held the event loop for 1.15 s each and the slowest health check took 1.36 s, failing the harness's own pass mark of 1 s; at 1,000 streams the slowest took 0.67 s. The bound is now 1,000 (AUDIT_V3 I40).
* **The gateway** added about 1 ms to the median TTFT at one request at a time; from 1 to 64 requests at once the median added TTFT was between -1.8 and +1.5 ms in every condition (single repetitions -6.2 to +4.7 ms), and its first-token timestamps were 0.1-0.2 ms late at the median and at most 1.1 ms at the 99th percentile (medians of five repetitions, with and without CPU noise). At 64 concurrent requests single repetitions reached a 58 ms added p99 and a 25 ms timestamp-error p99.

Commit `205b4e317036` (clean tree), 2026-11-07T12:54:17Z, Intel(R) Xeon(R) Processor @ 2.30GHz, 2 vCPUs, Python 3.13.18, temporary files on ext2/ext3; load average at the start 0.22. Medians, with min-max over the repetitions in parentheses.

#### Bytes per request record and per deduplication id

| Item | Memory (B) | Pickled in a checkpoint (B) |
|---|---|---|
| open request record | 366 | 107 |
| finished record waiting for its window | 398 | 123 |
| deduplication id | 260 | 50 |
| journaled lifecycle event (gateway wire format) | 108 on disk | |
| event waiting in the ingest queue (wire and parsed forms) | 409 | |

100,000 requests, 32-character ids, one stream; tracemalloc (Python allocations) and pickle size, differences over n requests in one stream; excludes allocator overhead outside Python.

#### Engine: ingest and window close against streams

| Streams | Repetitions | Ingest (µs/event) | Close, all streams (ms) | Close per stream (µs) | State (KB/stream, pickled) | Resident (KiB/stream, before pickling) |
|---|---|---|---|---|---|---|
| 1 | 3 | 1.61 (1.36-1.79) | 0.2 | 192 (164-197) | 67 | 0 (0-212) |
| 10 | 3 | 1.30 (1.25-1.32) | 1.6 (1.6-1.7) | 161 (158-168) | 63 | 0 |
| 100 | 3 | 1.26 (1.23-1.30) | 17.6 (17.5-18.6) | 176 (175-186) | 63 | 0 |
| 1,000 | 3 | 1.35 (1.28-1.36) | 192.0 (182.1-243.0) | 192 (182-243) | 63 | 18 (7-30) |
| 2,000 | 3 | 1.39 (1.33-1.54) | 453.9 (420.5-476.8) | 227 (210-238) | 63 | 31 (30-36) |

20 requests per stream per 60 s window, five lifecycle events each, three SLOs; repetitions in rotated order.

#### Window close against requests per stream (100 streams)

| Requests per stream per window | Streams breaching their SLOs | Alerts firing | Close (ms) | Per stream (µs) | Per request (µs) | Deduplication ids |
|---|---|---|---|---|---|---|
| 20 | 0 | 0 | 18.5 (17.5-19.1) | 185 (175-191) | 9.25 (8.77-9.54) | 20,000 |
| 20 | 5 | 20 | 19.4 (18.9-19.7) | 194 (189-197) | 9.68 (9.46-9.84) | 20,000 |
| 200 | 0 | 0 | 101.1 (96.9-105.3) | 1011 (969-1053) | 5.06 (4.85-5.27) | 200,000 |
| 200 | 5 | 21 | 104.5 (101.4-105.8) | 1045 (1014-1058) | 5.23 (5.07-5.29) | 200,000 |
| 1,000 | 0 | 0 | 556.6 (528.8-578.0) | 5566 (5288-5780) | 5.57 (5.29-5.78) | 1,000,000 |
| 1,000 | 5 | 20 | 551.4 (520.6-554.6) | 5514 (5206-5546) | 5.51 (5.21-5.55) | 1,000,000 |

32-character ids, events of all requests interleaved by time, 12 windows (deduplication in steady state); ranges over the last three closes.

#### Checkpoint memory (fresh process per measurement)

| Streams | Payload (MiB) | Save: peak above the engine (MiB) | Save (s) | Load: peak above the start (MiB) | Load (s) |
|---|---|---|---|---|---|
| 1,000 | 61 | 126 | 0.33 | 164 | 0.21 |
| 3,000 | 184 | 244 | 1.37 | 489 | 0.89 |

#### Stalls at the stream bound

2,000 streams, 20 requests per stream per window (667 requests/s), deployed configuration, 660 s: `/healthz` every 100 ms answered in p50 0.5 ms, p99 4.4 ms, worst 1362 ms (at 611 s); 12 checkpoints of 154 MB, 1.15 s each; a backup of 25 MB served in 2.6 s; peak RSS 730 MiB; events not applied: 0. Worst stall under 1 s: no.

At 1,000 streams, run separately (commit `ffa783843798`, clean tree, 2026-11-07T13:53:22Z, `results/bench-ops/v3-stall-1000/`, same per-stream traffic, 333 requests/s, 660 s): `/healthz` answered in p50 0.8 ms, p99 3.8 ms, worst 667 ms; 12 checkpoints of 80 MB, 0.60 s each; a backup of 18 MB served in 1.5 s; peak RSS 488 MiB; events not applied: 0. Worst stall under 1 s: yes. The deployed `engine.max_streams` was lowered from 2,000 to 1,000 after these two runs (AUDIT_V3 I40).

#### Sustained ingest, deployed configuration, two streams at 4:1

| Offered (req/s) | Duration (s) | Events applied | Not applied | Windows closed | Checkpoints | Ack p50 / p99 (ms) | Loop lag max, last 2 min (s) | Peak RSS (MiB) | Dedup ids at end | Checkpoint (MB) | Journal (MB) | Pass |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 999 | 790 | 3,897,655 | 0 | 13 | 13 | 5.0 / 49.5 | 0.64 | 468 | 600,162 | 44.1 | 110.8 | yes |
| 1,252 | 790 | 4,881,840 | 0 | 13 | 13 | 6.0 / 69.0 | 0.99 | 595 | 751,243 | 58.3 | 89.1 | yes |
| 1,500 | 790 | 5,492,098 | inflight_full 359,552 | 13 | 13 | 5.8 / 69.3 | 1.21 | 641 | 857,149 | 69.7 | 133.2 | no: zero_not_applied |

#### Gateway: added TTFT and first-token timestamp error

| Condition | Added TTFT p50 (ms) | Added TTFT p99 (ms) | Timestamp error p50 (ms) | Timestamp error p99 (ms) |
|---|---|---|---|---|
| idle concurrency 1 | 0.9 (0.8-1.0) | 1.5 (-0.0-2.2) | 0.2 | 0.4 (0.4-0.5) |
| idle concurrency 16 | -0.1 (-0.8-0.4) | 1.7 (-0.3-4.0) | 0.1 (0.1-0.2) | 0.6 (0.4-4.8) |
| idle concurrency 64 | -1.8 (-6.2--0.9) | 26.8 (3.2-57.7) | 0.1 (0.1-0.5) | 0.7 (0.4-24.6) |
| noise concurrency 1 | 0.6 (0.5-1.0) | 1.0 (-1.4-1.6) | 0.1 (0.1-0.2) | 0.3 (0.2-0.3) |
| noise concurrency 16 | -0.1 (-0.4-0.0) | 3.3 (3.0-4.8) | 0.1 (0.1-0.2) | 0.6 (0.4-1.0) |
| noise concurrency 64 | 1.5 (0.1-4.7) | 12.9 (10.2-19.5) | 0.2 (0.2-0.3) | 1.1 (0.7-9.6) |

Timestamp error: the gateway's `first_token` event time minus the backend's send time of the first content chunk (same host clock). Five interleaved repetitions per condition; the backend sleeps (no CPU work); tracing on.

## First harness, as measured, with corrections

**What reviews 02 and 04 found, and what follows from it:**

* **Unidentified code.** The version labelled "head" and "current version" was the uncommitted
  working tree at 06:12-06:16; the harness recorded no commit or diff. The changes it measured
  were committed at 06:34 (`c7ec2a9`) together with about ten others, and later commits changed
  the measured paths (`192c2b4`, `de44471`, `346656e`). These figures describe that tree, not any
  commit.
* **The HTTP figures are withdrawn as a capacity figure** (about 40,000 requests, 120,000 events,
  per second). Each run lasted 20 s with event times fixed 5-10 s in the past, so no window closed
  and no checkpoint ran; it counted HTTP acknowledgements, while records refused by the engine
  are still acknowledged (ingest is journal-first); it posted request summaries (three events per
  object) where the gateway sends one object per event; and since `de44471` the in-flight bound
  would refuse records from about 5,400 requests/s. The sustained runs of the third harness
  replace it. Nothing in the documentation now cites it as capacity.
* **Medians only.** The ranges below were added from the raw repetition files; at 1 stream the
  close varied from 168 to 228 µs within one version, and the same tree gave 193 and 209 µs at
  1,000 streams minutes apart.
* **Single runs.** The 10,000-stream rows are single runs; "260 to 233 µs at 10,000 streams" compared
  two of them and is withdrawn.
* **Resident memory includes the payload.** It was read after the state was pickled: 612 of the
  1,605 MiB at 10,000 streams is the pickled copy.
* **The profile.** cProfile inflated ingest about 4.4 times and the close 3.5 times, so it gives
  shares, not times; the 7.9% for `BurnRule.name` is a share of ingest plus close (12.7% of the
  close alone); the archived profile (06:16:50) was written after the measurement of the change it
  is cited for (06:12:33), so it documents the hot spot but is not the profile that was read
  before the change.
* **The sandbox's disk** is virtual and may not honour fsync as a physical disk would.
* The outputs were not in `results/MANIFEST.sha256`; they are now.

### What was measured

* **Engine**: synthetic requests, five lifecycle events each, 20 requests per stream per 60 s
  window, three SLOs (`deploy/config/slo.yaml`), delivered in batches of 500 events. Ingest time
  per event; the time of the `advance` that closes one window for every stream (SLO
  classification, sketches, burn rates, alert evaluation); the pickled state per stream; the
  process's resident memory added (which also holds the generated events and, read after
  pickling, the pickled payload).
* **Checkpoints**: `save_state` and `load_state` of that engine (HMAC-keyed), median of three.
* **HTTP ingestion**: `sit serve` in a subprocess, four clients posting batches of 500 request
  summaries (three events each) for 20 s, acknowledged as durable, per journal fsync mode.
* **Profile**: cProfile of three windows at 1,000 streams.

Hardware: Intel(R) Xeon(R) Processor @ 2.30GHz, 2 vCPUs, Python 3.13.18, kernel 6.18.44-fc-v310; run with the local kind cluster paused (docker pause); run 2026-11-07T06:13:22Z.

### Versions (medians, min-max of three interleaved repetitions)

| Version | Streams | Ingest (µs/event) | Window close (µs/stream) | State (KB/stream) | Checkpoint save (s) | Checkpoint load (s) | Checkpoint size (MB) |
|---|---|---|---|---|---|---|---|
| `c84fe8a` before (exact int64 burn-rate buffers) | 1 | 1.76 (1.70-1.94) | 233 (193-234) | 249 | 0.002 | 0.001 | 0.2 |
| `c84fe8a` before (exact int64 burn-rate buffers) | 100 | 1.30 (1.28-1.31) | 194 (194-198) | 244 | 0.096 (0.091-0.098) | 0.067 (0.064-0.075) | 24.4 |
| `c84fe8a` before (exact int64 burn-rate buffers) | 1,000 | 1.35 (1.34-1.39) | 233 (230-239) | 244 | 1.116 (1.033-1.118) | 1.164 (1.146-1.168) | 243.6 |
| `a883388` narrow integer buffers | 1 | 1.66 (1.57-1.66) | 223 (195-229) | 69 | 0.002 | 0.000 | 0.1 |
| `a883388` narrow integer buffers | 100 | 1.14 (1.07-1.35) | 203 (194-207) | 64 | 0.031 (0.029-0.031) | 0.020 | 6.4 |
| `a883388` narrow integer buffers | 1,000 | 1.12 (1.11-1.15) | 232 (225-234) | 64 | 0.346 (0.345-0.360) | 0.311 (0.296-0.319) | 63.8 |
| uncommitted tree ("head") and profile-guided changes | 1 | 1.73 (1.64-1.81) | 195 (168-228) | 69 | 0.001 | 0.000 | 0.1 |
| uncommitted tree ("head") and profile-guided changes | 100 | 1.08 (1.06-1.11) | 166 (160-166) | 64 | 0.030 (0.029-0.031) | 0.021 (0.021-0.022) | 6.4 |
| uncommitted tree ("head") and profile-guided changes | 1,000 | 1.13 (1.09-1.30) | 193 (190-199) | 64 | 0.323 (0.320-0.372) | 0.303 (0.302-0.320) | 63.8 |

The run order never rotated (`bench_ops_versions.sh`); the third harness rotates it.

### Scaling (the uncommitted tree; single runs)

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

### HTTP ingestion (withdrawn as a capacity figure: see above)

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

**Profile-guided changes (committed in `c7ec2a9`).** A cProfile of ingest and window close at
1,000 streams showed `BurnRule.name` formatting two durations into a string for every rule of
every SLO of every stream at every window close (192,000 calls for 4,000 stream-windows; 7.9%
of the profiled ingest and close, 12.7% of the close alone), and a second classification of
every finished request against the latency SLOs. The archived profile
(`results/bench-ops/versions/a883388/scale10000/profile_engine.txt`) was written after the
measurement below. The name is now computed once (`functools.cached_property`, which also works
for engines restored from older checkpoints) and each request is classified once. Measured on
the uncommitted tree: window close per stream 232 to 193 µs at 1,000 streams (ranges 225-234 and
190-199 µs) and 203 to 166 µs at 100 streams (194-207 and 160-166 µs), medians of three
interleaved repetitions in one session; the ranges do not overlap. Ingest per event is
unchanged within the spread.

## What the numbers mean for operating it

Moved to [../operations/CAPACITY.md](../operations/CAPACITY.md), which now derives the limits
from the configuration and cites the third harness. The first harness's conclusions that
"throughput is not the limit" and that the acknowledgement tail "comes from four clients sharing
one event loop" are withdrawn: the first rested on the burst above, the second was never tested.

## Not measured yet

* The 10,000-stream run of the oldest version (`c84fe8a`) was not attempted: its state would
  have needed about 2.4 GB plus a pickled copy beside the paused cluster on an 8 GB machine.
* Anything on a production disk, a larger machine, or Google Cloud.
