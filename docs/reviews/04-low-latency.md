# Review 04: Low-latency systems

Internal AI review (reviewer 04). Read-only; nothing was run. Times are UTC, 2026-11-07.

## 1. Scope and what I examined

At `3a53d9f`: the engine, service, journal, state, replay, gateway and emitter code with helpers, `sketch.py`, `checkpoint.py`, `experiments/bench_ops*`, `deploy/`, the platform and operations documents, `F_platform.tex`, reviews 05-10, REVIEW_BOARD, and all 46 files under `results/bench-ops/` (ranges recomputed with JSON one-liners; file times checked against `git log`).

## 2. Major defects

**M1. The HTTP intake figure is not a sustained rate, and the current configuration cannot reach it.**

BENCHMARKS.md:93-95, CAPACITY.md:50-51 and INTERVIEW_PREP.md:82 report about 40,000 requests/s.

- **No window closed and no checkpoint ran.** Each run lasted 20 s with event times fixed at start−10 to start−5.1 s (bench_ops.py:212, 222). Windows close 30 s after their end, so none could close before start+20 s; checkpoints run every 60 s (bench_ops.py:198).
- **Intake counts HTTP 200 responses** (bench_ops.py:231-233), not applied records.
  - Since `de44471`, committed after the run, records beyond `max_inflight_total` = 500,000 are refused (engine.py:409-413; sit.yaml:14), yet the response is still 200 (service.py:763-768).
  - Finished records are held until their window closes, up to about 90 s (engine.py:533-542). Refusals therefore begin near 5,500 requests/s.
  - Rerun today, over a third of the archived run's 790,000-830,000 records per mode would be refused, and the harness would not notice.
- **The harness posts summaries, not what the gateway sends.** It sends one object per three events (bench_ops.py:223-225). The gateway sends one object per event (gateway.py:204-216): 15 `parse_record` calls per request instead of 7 (service.py:729; replay.py:83-85, 122-123).

ARCHITECTURE.md:94 rejects a broker on this number.

**M2. The "current version" figures come from unidentified code that has since changed.**

- **Uncommitted tree.** `head` and the "current version" run measured the uncommitted working tree (`sit_package` in `meta.json`; bench_ops_versions.sh:20-21), with no commit or diff recorded (bench_ops.py:382-389). The credited changes were committed at 06:34 in `c7ec2a9`, after the runs and mixed with about ten unrelated changes.
- **Hot paths changed since.** Per-event expiry tracking (engine.py:416-430), extra burn-rule reads (rolling.py:193-206), a global in-flight count (engine.py:411-414) and a second validation pass (service.py:506) were all committed later.
- **Stale label.** BENCHMARKS.md:44 still says "current version". Review 06 R11 required a commit hash, but REVIEW_BOARD lists only the sweep as missing.

**M3. The close is reported per stream, but much of its cost is per request, and the workload is the cheapest case.**

- **Per-request work.** The close classifies each finished request, adds three sketch values per request and scans every held record (engine.py:554-582). Three per-request functions alone take 25% of profiled close time (profile_engine.txt:9-33).
- **Favourable workload.** Fixed 20 requests per stream per window, events grouped by request and stream (bench_ops.py:88-99, 412), 3-5-character ids where the gateway uses 32 (bench_ops.py:93; gateway.py:240), 2-3 windows of dedup history where steady state holds 10, and no firing alerts.
- **Stream count alone.** CAPACITY.md:65 ("about 2,000 streams ... pauses under a second"), INTERVIEW_PREP.md:168 and 182, BENCHMARKS.md:96-101 and F_platform.tex:23-25 scale the pause by streams alone; the paper's 0.7-0.9 million events/s excludes closes.

**M4. Event-loop stalls are unmeasured, and the published pauses are parts of them.**

- **One loop does everything**, with no `gc` tuning in `src/`. It parses batches before checking capacity (service.py:709-744; REVIEW_BOARD marks review 06 R6 fixed), validates each record twice more, journals and fsyncs (journal.py:150-165), writes every window record as JSON (service.py:543-561), pickles checkpoints with two hash passes and a payload copy (state.py:75-85; checkpoint.py:160), and sorts all `cum_slo` entries per scrape (service.py:214-220).
- **The consumer never yields while its queue is non-empty.** `asyncio.Queue.get` returns at once when an item waits, and neither `_apply_input` nor `_checkpoint` suspends (service.py:462-494, 627-652). A close, a queued checkpoint and queued batches run as one uninterrupted step.
- **Coinciding pauses.** The checkpointer sleeps 60 s after each checkpoint (service.py:619-625), so it drifts into closes. At 10,000 streams that is at least 2.33 + 4.94 = 7.3 s before output serialisation, close to the 8 s at which two consecutive readiness probes fail (statefulset.yaml:47-51).
- **Partial timing.** Only `Engine.advance` and `save_state` are timed, in isolation (bench_ops.py:118-120, 152-157); no metric measures loop lag (`sit_event_lag_seconds` is event-time lag, service.py:595-599).

**M5. The latency added by the measurement point is unmeasured.**

- **Confounded redesign.** The gateway run failed (run.log:14-48). Its redesign (`14cdb13`, not run) puts the client, a CPU-bound four-slot fake engine, the gateway and the monitor on two vCPUs (bench_ops.py:305-307; fakeengine.py:37-43, 88-92). It does not enable tracing (bench_ops.py:312-317), which the deployment does (gateway deployment.yaml:48). It takes p99 from 400 samples in a single run.
- **Gateway delay is mixed into TTFT.** The gateway timestamps first tokens in its event loop (gateway.py:342-366) and requests 100m CPU (deployment.yaml:53). E1 saturates that node (load average up to 8.5, OPERATING_RECORD.md:87), and both gateways once missed 1 s liveness deadlines (OPERATING_RECORD.md:68). Nothing separates backend TTFT from gateway scheduling delay.
- **Unverified fix.** Review 06 V9 (TTFT within 5 ms) was not done; the test cited for R10 checks only ordering (test_ops_service.py:699-701).

## 3. Minor defects

- **Medians only** (bench_ops_report.py:44-51), though INTERVIEW_PREP.md:80 claims the spread is shown.
  - At 1,000 and 100 streams the repetitions do not overlap (225-234 vs 190-199 µs; 194-207 vs 160-166 µs). At 1 stream, `head` spans 168-228 µs.
  - "260 to 233 µs" at 10,000 streams (BENCHMARKS.md:88-89) compares two non-interleaved single runs. The same pair shows ingest rising from 1.28 to 1.49 µs/event, though the text says it is unchanged.
  - The same tree gave 193 and 209 µs at 1,000 streams minutes apart. The run order never rotates (bench_ops_versions.sh:29-36).
- **Untested ack-tail explanations.** The tail is put down to "four clients sharing one event loop" (BENCHMARKS.md:103) or to "batching" (INTERVIEW_PREP.md:82). Neither was tested: the load is closed-loop, one run per mode in a fixed order (bench_ops.py:248), and GC was not recorded.
- **RSS includes the payload.** RSS is read after pickling (bench_ops.py:121, 129), so 612 of 1,605 MiB is payload. BENCHMARKS.md:20 omits this (raised in review 06).
- **Profile distortion.** cProfile inflated ingest 4.4× and the close 3.5×. "7.9%" (BENCHMARKS.md:82-84) is a share of ingest plus close; for the close alone it is 12.7%. The archived profile was written after the changed code was measured.
- **CR-only SSE.** Every event is recognised one chunk late (gateway.py:577-584), and the residual buffer is never parsed (gateway.py:368-375).
- **Hidden queue.** The upstream pool holds 100 connections (gateway.py:539) but `max_concurrency` allows 4,096 (gateway.py:457); pool waits would count as backend TTFT.
- **Missing recovery measurement.** DISASTER_RECOVERY.md:15 cites BENCHMARKS.md and "drills 14 and 15" for recovery time. Neither measures replay.
- **Misread profile.** ARCHITECTURE.md:101 sees no hot spot in a flat, interpreter-bound profile, while the close ignores `DDSketch.add_many` (sketch.py:79-97; engine.py:565-568). CAPACITY.md:55-57's 360 B per record has no recorded source.

## 4. Missing technical evidence

Unmeasured: loop lag (p99, maximum); GC pauses; close cost against request rate and firing alerts; sustained intake (M1); gateway overhead and timestamp error at concurrency 1-64 under noise; E1's `sit_engine_apply_seconds` and `sit_checkpoint_seconds`; recovery time against journal length; peak checkpoint memory.

## 5. Reproducibility concerns

- The reproduce command measures whatever is in the working tree (BENCHMARKS.md:10, `head=WORKTREE`).
- The harness changed after the run (`1fd13e2`, `de44471`, `14cdb13`).
- `results/MANIFEST.sha256` lists no benchmark file although review 06 R11 required them; REVIEW_BOARD does not track this.
- fsync costs come from the sandbox's virtual disk, which may not honour flushes.

## 6. Security or operational risks

- **Overload amplification:** refused batches are parsed first, in the loop that drains the queue.
- **Silent loss:** above about 5,500 requests/s, records are refused behind HTTP 200; the only signal is a ticket after 10 minutes (sit-rules.yaml:677-687).
- **Readiness at its limit (M4):** `max_streams` is 10,000 (sit.yaml:12) against guidance of 2,000.
- **Polluted measurements:** gateway CPU starvation inflates TTFT in drills and E1 (M5).
- **Checkpoint memory:** state plus two payload-sized buffers; CAPACITY.md:68-69 budgets one.

## 7. Concrete remediation requirements

- **R1.** Results record commit, dirty flag and GC settings, and the harness refuses a dirty tree. Regenerate the tables from a named commit at or after `3a53d9f`.
- **R2.** Withdraw 40,000 requests/s and "throughput is not the limit". Replace them with an open-loop rate sweep of at least 5 minutes, using the gateway's wire format and the deployed `sit.yaml`, and counting `sit_ingest_records_total`.
- **R3.** Measure the close at 20, 200 and 2,000 requests per stream per window. Use interleaved delivery, 32-character ids, steady-state dedup and 0 or 5 firing alerts. Publish per-stream and per-request costs with their spread, and restate CAPACITY.md accordingly.
- **R4.** Add an event-loop lag probe and `gc.callbacks` timing to the monitor, the gateway and the benchmarks.
- **R5.** Check capacity before parsing, parse each record once, and yield between queued inputs.
- **R6.** Benchmark the gateway with tracing on, a backend that is not CPU-bound, and five or more interleaved repetitions. Report the first-token timestamp error against the backend's send time.
- **R7.** Fix CR-only SSE framing and the unparsed tail.
- **R8.** Report ranges, rotate the run order, drop the 10,000-stream claim, read RSS before pickling, and flag cProfile inflation.
- **R9.** Correct DISASTER_RECOVERY.md:15, ARCHITECTURE.md:101, INTERVIEW_PREP.md:80-82, 168 and 182, and CAPACITY.md:55-57 and 65. Add the benchmark outputs to the manifest.
- **R10.** Compute the checkpoint MAC without concatenating the payload.

## 8. Verification tests I would require

- **V1.** Pass if every published table's `meta.json` names a commit with `dirty: false`.
- **V2.** Offer 1,000, 5,000 and 10,000 requests/s for 5 minutes each. Pass if each run includes at least 4 closes and 3 checkpoints, and the published rate is the highest one with zero non-applied records.
- **V3.** Run the service benchmark with `max_inflight_total: 1000`. Pass if the harness reports the refusals and exits non-zero.
- **V4.** Pass if, in the R3 sweep, a close plus a checkpoint takes under 3 s at the recommended stream limit.
- **V5.** Force a close and a checkpoint together at 10,000 streams. Pass if the maximum loop lag is reported and `/readyz` answers within 3 s at the recommended count.
- **V6.** Fill `queue_events`, then post 10,000 records. Pass if the response is 429 with zero `parse_record` calls.
- **V7.** Pass if the gateway timestamp error has p99 ≤ 5 ms at concurrency 1 when idle, with stated bounds at concurrency 64 and under noise.
- **V8.** Send CR-only events 100 ms apart. Pass if `first_token` is recorded within 5 ms of the first content chunk and the final `usage` is counted.
- **V9.** Pass if `sha256sum -c results/MANIFEST.sha256` covers `results/bench-ops`.

## 9. Residual uncertainty

- Inferred from code and cProfile, not measured: the close's per-request share, serialisation cost, GC's share of the tail, the gateway's timestamp error.
- Unknown: what the tree held at 06:12-06:16, whether the sandbox disk honours flushes, and the paused cluster's memory pressure.
- The 5,500 requests/s bound assumes uniform completions and no bursts.

## 10. Verdict: accept with required changes

The engine micro-measurements match their raw files; the 100- and 1,000-stream close improvements and 244 to 64 KB hold within their sessions, and BENCHMARKS.md names several gaps candidly. The HTTP rate does not hold: no close or checkpoint, unidentifiable code, the wrong wire format, HTTP 200s counted, and an in-flight budget now about seven times lower. Capacity guidance extrapolates one favourable workload, and, for a study of latency spread, neither loop lag nor the gateway's instrument error is measured. R1-R2 must land before any throughput or capacity figure is cited, R3 before the stream guidance stands, and R4 and R6 before E1's TTFT data are interpreted.
