# Internal AI review, reviewer 03 (LLM inference serving), dated 2026-11-07

Read-only: nothing was run except one-line parsers of JSON and CSV records. Times are UTC.

## 1. Scope and what I examined

Code: `src/sit/ops/{gateway,loadgen,request,engine,slo,fakeengine}.py`, `scripts/ops/inference_knee.py`, `scripts/drills/drill.py`, `scripts/gpu_experiment/`, `experiments/bench_ops_v3.py`. Configuration under `deploy/` (Kubernetes, monitor config, Prometheus rules, compose). Documents: SEMANTICS, CAPACITY, BENCHMARKS, PROTOCOL_E1, GPU_EXPERIMENT, AUDIT_V3 I33-I42, REVIEW_BOARD, RUNBOOKS. Records: the knee's `steps.json` and six CSVs (realized rates recomputed); E1's `outputs-eval.ndjson` (217 `chat/stable` windows re-tabulated) and `episodes.jsonl`; `results/bench-ops/v3/`; drill records `results/drills/error-rate/` (rerun 14:50-14:58, pass) and `superseded/`. `cpu-saturation/` was still running; the other serving drills had no record when I read.

## 2. Major defects

**M1. Failed generations are delivered and counted as successes.** After response headers, every ending is a clean HTTP 200: a timeout breaks the loop and calls `write_eof` (gateway.py:354-359, 403-405); an upstream error returns the prepared response, which aiohttp completes normally (420-429). A stream ending without `finish_reason` or `[DONE]`, or carrying an SSE `error` object, is `ok` (388-395; `_sse_info` reads only `usage` and `choices`, 632-655). A zero-token completion is good for availability and e2e, excluded from TTFT (request.py:105-113) and counted as goodput (engine.py:599-601); no rule in sit-rules.yaml or `_signals` (engine.py:702-756) watches output tokens or TTFT sample share. The ground-truth loadgen marks any 200 that ends as `ok` (loadgen.py:107-116). Before E1's amendment 6 a third of completions had no token (PROTOCOL_E1.md:112-119); drill 3's burst and the compose load still omit `--ignore-eos` (drill.py:315-317; `deploy/compose/` file, lines 137-138). Why: these silent failures raise availability, shorten e2e and starve windows of TTFT samples, so `TailLatencyBreach` and the detector go undetermined. The GPU load generator in `scripts/gpu_experiment/` already records `truncated` (its lines 253-254).

**M2. The deadlines are not the documented ones.** SEMANTICS.md:21 promises a first-token deadline 30 s from arrival, queueing included. It is applied only inside the read loop, after response headers (gateway.py:342-351); before headers only aiohttp's timers run, started at hand-off after up to 10 s of admission wait (325-327). The project's own stand-in sends headers only after its slot and prefill (fakeengine.py:110-139); the deadline test uses a backend that sends headers at once (test_ops_service.py:662-663, 706-713). When the backend's headers arrive after the deadline, the gateway still sends 200 (gateway.py:335-338) and the loop then times out with zero remaining time: the client gets an empty 200. Under aiohttp's sock_read semantics (not tested here), a non-streaming request times out 30 s after hand-off, not at the documented 120 s. Why: the TTFT censoring point and the client contract differ from SEMANTICS.

**M3. Admission does not protect TTFT and does not know backend capacity.** Bulkheads are per gateway replica: 4 per backend times 2-4 replicas (deployment.yaml:45; hpa.yaml:7-11; CAPACITY.md:162-165) against llama.cpp's 2 slots (`-np 2 -t 1`, llm.yaml:80-85). The excess waits inside llama.cpp after `started`, so it is inside TTFT and invisible to `queue`, `QueueBuildup` and `AdmissionSaturated`. E1 is consistent with this: 3-5 `chat/stable` requests in flight at 13 of 217 window ends while `queued` was 0 at all 217 (`results/experiments/e1/outputs-eval.ndjson`). Scaling gateways out raises backend concurrency. A request may wait 10 s (cli.py:409), five times the 2 s objective, FIFO, then is forwarded anyway; `max_tokens` passes uncapped and the server sets no `-n` (gateway.py:258-271; llm.yaml:73-89); a client that leaves while queued is not cancelled (`run_app` without handler cancellation, gateway.py:684-685). Drill 3 passes on alerts alone (drill.py:647-649). Why: "load shedding protects the requests already admitted" (gateway.py:15-17) does not hold for TTFT.

**M4. The inference knee is overstated.** steps.json records `knee_rate_req_per_s: 1.0`, but the 0.75 step failed (p95 2.096 s) and the realized rates were 0.833 (125 requests in 150 s) and 0.893 (134): the failing and passing steps differ by 7% in load. The rule takes the maximum passing rate over a non-monotone sweep (inference_knee.py:109-110); a first-failure rule, as the repository's GPU probe uses (capacity.py:11-21), gives 0.5. CAPACITY.md:146 ("up to about 1 request/s", "five to eight such servers"; line 179 is more careful) and REVIEW_BOARD.md:164 repeat 1.0. The knee ran with the canary idle; the platform runs 0.64 + 0.16 requests/s on the same two vCPUs. In E1's quiet periods (no fault) 4 of 77 `chat/stable` windows had p95 TTFT above 2 s, against 9 of 120 in fault horizons (1.06% against 1.63% of requests bad; `outputs-eval.ndjson` split by `episodes.jsonl`). Why: capacity guidance is up to 2x high, and E1 and the drills run at the capacity edge, where the fault barely moves the SLI.

**M5. The SLIs ignore request size and decode speed.** No event carries input tokens (the gateway never sets `input_tokens`, which events.py:237 accepts); `tpot` is refused as an SLI metric (slo.py:333-335); e2e has one 10 s threshold whatever `max_tokens` (slo.yaml:35); TPOT is an unalerted histogram (gateway.py:168-171). Timeouts are excluded from the window p95 (engine.py:586-594) and cancellations from every SLI (slo.yaml:13; slo.py:204-205), still open (REVIEW_BOARD.md:94). Why: longer prompts look like degradation, decode slowdowns are invisible, and the slowest requests leave the statistic the detector learns from.

**M6. E1's TTFT contains unrecorded pre-backend delay.** In E1's worst window (10:03, B1-A1, p95 TTFT 3.29 s) the arrival-to-`started` p95 was 0.951 s; 10 of 217 windows had its p99 above 20 ms against a sub-millisecond norm (`outputs-eval.ndjson`). Whether admission wait or loop lag: not recorded. The gateway benchmark cannot bound it: `--max-concurrency 256` (bench_ops_v3.py:809) never queued, and its noise was one CPU hog at load average at most 0.82 (`results/bench-ops/v3/` metadata, `parts.gateway`) against E1's 6.7-9.1 (PROTOCOL_E1.md:168). Review 04 made this a precondition for interpreting E1's TTFT (04-low-latency.md:115).

## 3. Minor defects

- slo.yaml:21-23 calls a completion without a first token "missing telemetry, never fast"; SEMANTICS.md:72-77 and the code exclude it.
- Four p95 rules: exact and sketch ranks (SEMANTICS.md:81-88), knee `int(p(n-1)+0.5)` (inference_knee.py:41-45), loadgen ceiling (loadgen.py:190-191).
- Instrument and ground truth disagree: the gateway's first token includes reasoning and tool calls (gateway.py:650-652); the loadgen's is text only, split on LF only (loadgen.py:109-111, 123-132).
- Token counts come from events (a 23-token response with 24 asked under `ignore_eos`, step-2.csv line 38; 23.91 per ok request in E1); the gateway never requests usage, so TPOT is biased.
- Prometheus counts non-streaming timeouts as bad TTFT (sit-rules.yaml:85-89); the monitor excludes them (slo.py:200-201).
- I42 was fixed in the harness only: the gateway still reuses keep-alive connections without a retry for a stale connection (1 in 4,550 in E1, AUDIT_V3.md:160).
- `network-latency` delays before `started` (gateway.py:314-321), so it shows as queue time; `error-rate` is answered by the gateway itself. No drill makes the backend fail.
- RUNBOOKS.md:24 defines "Verified by" as a record; lines 55, 101, 119 and 259 cite drills 9, 10, 3 and 7, which had none.

## 4. Missing technical evidence

- Whether llama.cpp b12098 sends headers before its first token and reports usage (decides M2's reach).
- Admitted-request TTFT during shedding at deployed settings (no drill 3 record).
- Gateway loop lag under E1's fault (drill 1 rerun unfinished); any TPOT result for the platform path.
- Transfer to accelerator serving: none. With `-t 1 -np 2`, TTFT under load is slot-queueing delay (knee steps.json: p50 0.16-0.25 s below saturation, 6.8 s at 1.5 requests/s), not prefill, batching or KV-cache pressure. The GPU harness bypasses gateway and monitor and never ran (GPU_EXPERIMENT.md:1-8, 129-140).

## 5. Reproducibility concerns

- The knee ran on a dirty tree (`uncommitted_changes: true` in steps.json), once per rate, with realized rates 11% off nominal in both directions.
- Different instruments: E1's gateway image `b9fe6003` (episodes.jsonl), the knee's and drill rerun's `679023c2`, and the benchmark's source at `205b4e3`.

## 6. Security or operational risks

- `rollback-canary` moves all traffic to one stable server with no capacity check (actions.yaml:10-28). In the error-rate rerun (`results/drills/error-rate/`, summary and samples) the canary was removed at 105.9 s; stable's 1-minute p95 TTFT then reached 2.63 s and 2.50 s (+242 s, +272 s) and about 4 `chat/stable` requests were TTFT-bad, yet the verdict is pass: untouched streams are checked for alerts only (drill.py:719-720, 1058-1059). E1's baseline (about 1% bad) blurs attribution, but the record shows no headroom.
- Only `/health` ejects a backend (gateway.py:536-556): a server answering health with empty or slow generations keeps its weight.
- Uncapped `max_tokens` and uncancelled abandoned requests let two clients hold both of a backend's slots for most of the 120 s budget (M3).

## 7. Concrete remediation requirements

- R1. A stream that ends without finish or `[DONE]`, carries an `error` event or breaks after headers is `failed`; the client's stream ends with an error event or an aborted connection.
- R2. Zero-token completions get their own outcome, bad for availability unless the finish reason is by design; alerts on output tokens per request and TTFT sample share; slo.yaml reconciled with SEMANTICS.
- R3. The first-token deadline covers the header wait from arrival; non-streaming requests get the total deadline; 504 when a deadline passes before any byte reached the client.
- R4. Concurrency per backend bounded across replicas by the server's slots (or admission on the backend's queue); queue timeout at most the TTFT objective; departed clients cancelled; `max_tokens` capped.
- R5. Knee rerun on a clean tree, three repetitions per rate, realized rates, first-failure rule, plus a run through the gateway with the canary loaded; steps.json, CAPACITY.md and REVIEW_BOARD.md corrected.
- R6. Input tokens recorded; a TPOT SLI; e2e conditioned on output length.
- R7. Backend-only TTFT (first token minus `started`) and gateway loop lag reported for every E1-like run.
- R8. Drill verdicts fail on SLO-bad events on untouched streams and, for drill 3, on admitted-request TTFT.

## 8. Verification tests I would require

- V1. Scripted backends: three content events then close; an `error` event; only `[DONE]`. Pass: non-ok terminal event, availability bad, error visible to the client.
- V2. Headers withheld 0.5 s, first-token timeout 0.3 s, 0.2 s admission wait. Pass: `timed_out` at arrival + 0.3 s plus at most 50 ms, HTTP 504; a 40 s non-streaming request completes.
- V3. Deployed settings, 2 then 4 gateway replicas, a 2-slot backend at 3x the knee. Pass: backend in-flight never above 2; admitted p95 TTFT at most 2 s.
- V4. Client disconnects while queued. Pass: the backend never receives it; the slot frees within 100 ms.
- V5. Knee rerun. Pass: every rate below the reported knee passes in all three repetitions.
- V6. Drill 1 at E1's strength. Pass: gateway loop lag and arrival-to-start p99 under 50 ms, or both reported per window beside backend-only TTFT.

## 9. Residual uncertainty

- llama.cpp b12098's header timing, usage reporting, default `n_predict` and keep-alive timeout: unverified; a fetch of the upstream server source was blocked.
- aiohttp 3.14.5's sock_read and handler-cancellation behaviour: from its documentation, not tested.
- The cause of E1's 0.95 s arrival-to-start p95.
- The drill reruns other than error-rate.

## 10. Verdict: accept with required changes

The measurement core is careful and tested (monotonic intervals, CR/LF/CRLF parsing, a post-header first-token deadline, bounded bodies), and SEMANTICS and GPU_EXPERIMENT state their limits candidly. But the platform does not yet measure or protect what matters most in serving: failures reach users as clean 200s and improve the SLIs (M1), deadlines differ from the contract (M2), admission neither protects TTFT nor knows backend capacity (M3), and capacity is overstated (M4). R1-R5 are mechanical and testable; until they land, no document may claim that the gateway protects admitted requests or that one server sustains 1 request/s.
