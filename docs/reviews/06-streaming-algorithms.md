# Review 06: streaming algorithms and real-time monitoring (internal AI review)

## 1. Scope and what I examined

Code (`src/sit/sketch.py`, `windows.py`, `src/sit/ops/{rolling,engine,request,gateway,emitter,service,slo,alerting,state,replay,events}.py`), `docs/platform/SEMANTICS.md` and `ARCHITECTURE.md`, `deploy/config/*.yaml`, the monitor and gateway manifests, `deploy/prometheus/rules/sit-rules.yaml`, tests (`tests/test_sketch.py`, `test_ops_{units,engine,service}.py`), and `experiments/{bench,bench_ops,sketch_validation}.py` with `results/bench/*` and `results/sketch_validation/*`. `results/bench-ops/*` appeared during this review (23:09–23:10 local) from an uncommitted, still-running job; I treat it as provisional. I executed nothing beyond JSON/CSV reads and one arithmetic one-liner.

## 2. Major defects

1. **One timestamp can permanently blind or wedge the monitor.**
   - On a fresh engine, the first event sets the window origin unbounded (`engine.py:296-298,308-309`); the `future` check is skipped while the clock is −∞ (`engine.py:311`).
   - A first event at t=0, or older than 69 days (100,000 windows × 60 s), makes every later tick raise `EngineError` (`engine.py:374-380`). Ticks are journaled before they are applied (`service.py:398-400`), and recovery replays them without exception handling (`state.py:171-172`). A restart after a crash therefore fails recovery every time; after a graceful stop (which writes a final checkpoint) the engine simply stays wedged.
   - A first event in milliseconds makes all later events `late`, forever. A trace replayer backfilling old data into a fresh monitor (a supported producer, `events.py:3-4`) is enough to trigger this.
   - The only test checks that a refused advance changes nothing (`test_ops_engine.py:209-215`). No alert watches watermark progress, and `MonitorNotIngesting` counts HTTP-accepted records (`sit-rules.yaml:529-532`).

2. **The monitor's own drops are invisible.**
   - `late`, `future`, `unknown_stream`, `stream_limit` and `inflight_full` live only in `Engine.counts` (`engine.py:320-322`). `apply_record` discards ingest results (`replay.py:58`), and `sit_ingest_records_total` only gets `accepted`, `invalid_*` and `wrong_shard` (`service.py:580,585,606`).
   - `SEMANTICS.md:96` and `RUNBOOKS.md:130` cite a `{status="late"}` series that is never emitted. `ARCHITECTURE.md:57` promises "counted by reason, never silently dropped".

3. **Telemetry buffered during a monitor outage is discarded.**
   - After recovery, the first tick (`service.py:451-457`, 1 s after start, before Kubernetes routes traffic to the pod) closes every window up to now−30 s.
   - The gateways' backlog (up to 100,000 records per shard, `emitter.py:43`) then arrives mostly as `late` terminal events (`engine.py:333-334`), and the outage windows are emitted empty (compare the StreamSilent incident after a ten-minute outage, `results/drills/superseded/README.md`).
   - SLO accounting therefore omits the outage, contrary to `SEMANTICS.md:120-128`. (Code analysis; no committed drill counts late events across a restart.)

4. **The "in-flight" cap counts finished requests.**
   - `len(st.records) >= max_inflight_per_stream` (`engine.py:341-342`) includes completed records, which are kept until their window closes (`engine.py:427-433`): about λ×60–90 s worth.
   - With the default of 100,000, new requests are refused above roughly 1,100 req/s per stream. The refusals follow a sawtooth aligned with window closes, so they drop a phase-biased sample, silently (defect 2).
   - There is no global record budget.

5. **Overload controls bound neither memory nor alert starvation.**
   - The queue is bounded in batches (`service.py:236-238`), not events or bytes: 256 × 10,000 records, summaries expand up to 5×, and each durable-ack handler keeps its ≤4 MiB body alive (`service.py:558,601`).
   - Parsing and validation precede the capacity check (`service.py:557-597`).
   - Ticks share the queue and are dropped when it is full (`service.py:456-457`), so under ingest overload windows stop closing and alerts stop evaluating.

6. **Unbounded stalls in the single event loop.**
   - Window closes, JSON output and checkpoint pickling all run inline. The provisional run measures 2.46 s per close at 10,000 healthy streams (`results/bench-ops/engine_scaling.json`).
   - `_inhibit` compares every pair of firing alerts across all streams, with a regex match per pair (`alerting.py:324-333`). That is O(F²·R), so the stall grows quadratically in a correlated incident.
   - Catch-up closes up to 100,000 windows × all streams in one call and buffers every output (`engine.py:381-386`).
   - The liveness probe tolerates about 30 s (`statefulset.yaml:50-53`).

7. **The engine's p95 is not the quantity the docs equate with burn rate.**
   - The sketch estimates zero-based rank ⌊0.95(n−1)⌋ (`sketch.py:13-14,172`). `SEMANTICS.md:74-80` states the breach/burn identity for rank ⌈0.95n⌉, and `sit.yaml:17` calls the engine alert "the paper's breach" (the paper uses type-7 interpolation, `windows.py:126-127`).
   - The two ranks differ for 162 of 181 window sizes in [20, 200]. At n=25 the engine needs 3 slow requests, the identity 2.
   - The identity test covers a helper no production path calls (`slo.py:419-435`; `test_ops_units.py:184-187`).
   - The project's own post-hoc data: the lower-rank p95 is below exact by a median of 1.6% (5th percentile: −15.3%), and early recall falls from 25/45 to 20/45 even when retrained and calibrated on the engine's definition (McNemar p = 0.06; every variant setup loses more early warnings than it gains) (`results/sketch_validation/summary.json`).

8. **TTFT statistics are censored with a bias.**
   - Timeouts count as bad for TTFT before the measured TTFT is consulted (`slo.py:191-192`; Prometheus does the same, `sit-rules.yaml:84-89`). A 0.3 s first token that later hits the 120 s deadline therefore spends TTFT budget.
   - Cancellations are excluded (`slo.py:193-194`) even after the client waited past the threshold with no token, which hides slowness when users abandon requests.
   - Window sketches take only OK requests (`engine.py:451-459`), so the slowest requests vanish from the p95 that feeds TailLatencyBreach and the detector. Inserting censored requests at their elapsed time, a valid lower bound, makes the p95 exact whenever the censoring time exceeds it, as the 30 s first-token timeout does.

## 3. Minor defects

- The first-token time is taken on receipt from the backend, before `resp.write` (`gateway.py:305,314-320`), while `SEMANTICS.md:18` says "sent to the client".
- Intervals use `time.time()` (`gateway.py:230,305`), so clock steps distort TTFT or cause `order` refusals.
- `sock_read` (`gateway.py:291`) is an idle-read timeout, not the first-token deadline of `SEMANTICS.md:21`. Keep-alive or role-only chunks defeat it.
- `output_tokens` counts SSE events that carry text, not tokens (`gateway.py:314-315`).
- Only `\n\n` framing is parsed (`gateway.py:312`). With CRLF framing every request silently leaves the TTFT SLI and `buf` grows with quadratic copying. Tool-call and reasoning deltas are ignored (`gateway.py:538-541`).
- With the emitter buffer full mid-send, eviction removes the batch in flight and `popleft(n)` then discards unsent newer records (`emitter.py:55-56,103-104`). This is not "drop oldest".
- `quantiles()` re-sorts the buckets per level despite claiming "one pass" (`sketch.py:148,179-181`).
- `is_exact_for` is never consulted, yet `sketch_eps` may approach 0 (`engine.py:140-141`). At eps=0.001, the 2,048 buckets span only about 60×.
- `rolling.py:8` says the ring buffers dominate stream memory. That is true only below roughly 0.5 req/s; above that, the dedup map dominates (my estimate: λ×~660 s×~200 B). The 64 KB figure is the pickled size at 0.33 req/s (`bench_ops.py:388` as of 23:10).
- `cum_slo`, `last_windows` and `cum_requests` are never pruned. `cum_slo` is exported without the `metrics_max_streams` cap (`service.py:197-201`).
- Bulkheads are per gateway replica (`gateway/deployment.yaml:46`; the HPA runs 2–4 replicas), so the per-backend limit grows from 8 to 16 with gateway CPU.

## 4. Missing technical evidence

- `docs/platform/BENCHMARKS.md` is cited for memory, throughput, recovery time and design choices (`rolling.py:11`, `ARCHITECTURE.md:92,99`, `OBSERVABILITY.md:75`, `AUDIT_V3.md:37,76,119`, `DISASTER_RECOVERY.md:15`, `COSTS.md:56`). It is absent from the tree and from git history.
- Commit `b1db73e` ("243 KB to 64 KB") added no result files.
- `CAPACITY.md`, `DRILLS.md` and `OWNERSHIP_REPORT.md` are cited and absent.
- Not measured: memory as a function of request rate, queue memory at capacity, close cost with firing alerts, catch-up time, gateway overhead under concurrency (`bench_ops.py:276` sends sequentially), event-loop lag, and GC pauses (`bench.py:89,111` disables GC while timing).
- Untested: first-token timestamp accuracy, `inflight_full`, first-event clock initialization, and replay of an input that raised.

## 5. Reproducibility concerns

- `results/bench/` and `results/sketch_validation/` are not in `results/MANIFEST.sha256`.
- `results/bench-ops/` (untracked) comes from a `bench_ops.py` modified at 23:07 and uncommitted (`git status`: `M`). Its RSS is read after `pickle.dumps` (`bench_ops.py:121,129`), so it includes the payload.
- `RESULTS_V2.md:524-527` (max 4.2 ms, 1.2 KiB, 213 ms) disagrees with the committed CSVs (3.07 ms, 0.99 KiB, 227 ms).
- `many_streams.csv` reports 0.016 KiB per detector, which is not a physical size: RSS is sampled before any update (`bench.py:164-166`).
- `results/bench/meta.json` lacks a date and CPU model. Its load average of 1.18–1.50 on 2 CPUs contradicts the "idle machine" rule.

## 6. Security or operational risks

- A misdated first event silently disables engine alerting (defect 1).
- OOM at configured limits: `max_streams: 10000` (`sit.yaml:12`) against a 1 GiB container limit (`statefulset.yaml:41`).
  - The provisional run shows 1,604 MiB RSS added and a 642 MB pickled state at 10,000 streams.
  - Checkpoints build the payload in memory (`state.py:67`), and recovery holds two to three copies of it (`state.py:107,119-120`).
- Liveness kills during long closes can turn a slow recovery into a crash loop.
- Durable acks with a 10 s emitter timeout (`emitter.py:84`) turn stalls into duplicate batches, which are journaled and replayed.
- The outputs file is never rotated (`sit.yaml:48`) and shares a 1 Gi volume with the journal (`statefulset.yaml:83`).

## 7. Concrete remediation requirements

- R1. Initialize the clock from wall time before ingesting, and bound the first event in both directions.
- R2. `advance` never raises on overflow. It jumps forward and emits a gap record plus an alert. Replay skips and counts records that raised live.
- R3. Export every engine ingest status. Alert on `late`, `future`, `inflight_full`, `stream_limit` and a stale watermark.
- R4. After recovery, hold the watermark at the restored clock until producer backlogs drain or a grace period covering the emitter's buffer age elapses.
- R5. Apply the in-flight cap only to records with no terminal event, and add an exported global record budget.
- R6. Bound the queue in events and bytes, check capacity before parsing, and give ticks a path that is never dropped.
- R7. Index inhibition by its `equal` labels, close windows incrementally, and pickle outside the loop.
- R8. Compute the breach from an exact per-window count of slow requests (or document and test the lower-rank rule), and retrain and calibrate deployed detectors on engine windows.
- R9. Classify timeouts and cancellations by known TTFT or elapsed time, and add censored requests to the TTFT sketch at their elapsed time.
- R10. Gateway: monotonic intervals, a real first-token deadline, CR/LF/CRLF SSE parsing, and token counts from `usage`.
- R11. Commit `BENCHMARKS.md` with its result files, the commit hash and a request-rate sweep, and add all bench outputs to the manifest.

## 8. Verification tests I would require

- V1. Fresh engine, first event at t=0, then `advance(now)`. Pass: no exception and the event is counted `late`. With t=now×1000 instead, pass: counted `future`.
- V2. A journal containing a tick that raised. Pass: `recover()` completes and reports the skip.
- V3. Ingest one `late`, one `future` and one `inflight_full` event. Pass: `/metrics` shows each at 1.
- V4. Stop the monitor for 5 minutes under load, then restart. Pass: `late` is at most 1% of the outage's requests.
- V5. One stream at 2,000 req/s for 10 simulated minutes. Pass: zero `inflight_full`; RSS within 20% of a documented formula at 1–1,000 req/s.
- V6. 256 maximum-size durable batches queued. Pass: RSS under the limit, 429 before any OOM, windows keep closing.
- V7. 10,000 streams with 5 firing alerts each. Pass: a close takes under 1 s and `/healthz` answers within 1 s during it.
- V8. Hypothesis property over n∈[20,200]. Pass: `WindowRecord.breach` equals `window_breach_is_burn_above_one` on the same requests.
- V9. Fake engine sends a role-only chunk, then content after 500 ms. Pass: TTFT within 5 ms at concurrency 1 and a stated bound at 64; CRLF framing yields `first_token`; 35 s of keep-alives yields `timed_out`.
- V10. Pass: a timeout with a 0.3 s TTFT counts as good for a 2 s TTFT SLO, and a cancellation after 5 s with no token counts as bad.

## 9. Residual uncertainty

- Record and dedup sizes, inhibition cost and catch-up times are my estimates, not measurements.
- The bench-ops service and gateway stages had not finished.
- I did not confirm defect 3 empirically, or whether the deployed backends ever send multi-token or CRLF-framed events.
- I did not review the detector's theory.

## 10. Verdict: accept with required changes

The streaming primitives are sound. The DDSketch meets its relative-error guarantee and correctly handles the lower-rank convention, merging, zero values, the empty and single-sample cases, and rejection of negative values. The rolling sums are exact, and the uint16→uint32→int64 widening reads each old entry before overwriting it and widens before writing: there is no off-by-one and no lost count (`test_ops_units.py:193-223`).

The platform around them is not fit for operation as documented. One misdated event can disable it, its own drops are invisible, outage telemetry is discarded, overload controls bound neither memory nor alert starvation, its p95 and TTFT statistics are biased under stress, and its capacity claims cite a missing document. All of these are fixable and testable. Before any operational use, R1–R9 must pass V1–V8 and V10. R11 is required before any capacity claim.
