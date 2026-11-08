# Final acceptance review: 03 LLM inference serving and 04 low-latency systems — internal AI review

2026-11-07. Commit reviewed: `7ad4cf8` (HEAD at the start, branch `engineering/sit-production-platform`). HEAD moved to `f3adedc` while I worked (two OPERATING_RECORD rows: the knee rerun and the start of batch D); files are cited at `7ad4cf8`. Untracked drafts (batch D records, FINAL_REPORT_V3.md) were not reviewed.

**Method.** Read only; no tests, no cluster commands. I read reviews 03 and 04, their board rows, AUDIT_V3 I40 and I43-I49, the gateway, emitter, service, engine, runtime and knee code, the manifests and the documents that cite them. In-process checks (`python3 -I`, each under 0.4 s):
- K1: every knee step's TTFT p95 recomputed from the nine CSVs of `results/operations/inference-knee/20261107T193958Z/` with the harness's rule: all match `steps.json`; every request returned 24 tokens.
- K2: BENCHMARKS.md's third-harness tables against `results/bench-ops/v3/*.json` and `v3-stall-1000/stall.json`: all match.
- K3: `sha256sum -c` on the 45 `results/bench-ops/` lines of `results/MANIFEST.sha256`: all match.
- K4: `instrument_delay_s` tabulated from every drill `summary.json`.
- P1: an `Engine` from `src/` with the deployed `slo.yaml`, 100 streams, one `advance` over 20 empty windows: 150-174 µs per stream per window (host load average 2.3 from the live drills; no detector or outputs file, so a lower bound). Script kept in my scratchpad.

Manifest paths (`deployment.yaml`, `gateway/hpa.yaml`, `llm.yaml`, `monitor/statefulset.yaml`) are under `deploy/k8s/base/`; `sit.yaml` is `deploy/config/sit.yaml`.

## Role 03, LLM inference serving: reject

Rows checked: R1 holds (gateway.py:457-467; `test_streams_that_break_off_or_report_an_error_are_failed_generations`); R3 holds (gateway.py:343-401; `test_deadlines_run_from_arrival_and_cover_the_wait_for_headers`, which does not test that a long non-streaming request completes, though the code allows it); R4's fixed parts hold on Kubernetes (deployment.yaml:48, llm.yaml:90-91, gateway.py:132-134, 798; the V4 test's server also cancels handlers, aiohttp `test_utils.py:129`); R5 holds (K1). R2 and R7 are as stated (promtool scenario 14; PROTOCOL_E1.md:206).

**Conditions that failed**
1. **Conditions 2 and 5.** RUNBOOKS.md:24 defines "Verified by" as a drill whose record shows the procedure working. :55 cites drills 1 and 9 for TTFTBurnRate and :69 drill 1 for TailLatencyBreach; both counted records are failures in which no TTFT alert fired (`results/drills/cpu-saturation/summary.json`, `network-latency/summary.json`: `unmet_expectations`). :133 cites drills 3 and 16 for QueueBuildup: drill 3 has no counted record (I52), and drill 16 shed 617 requests with neither QueueBuildup nor AdmissionSaturated (`autoscaling-instability/summary.json`, `alerts_seen`). These lines come from `8b0393a`, before any counted record; the board's 03 minor row said they would "become true with the drill reruns". The reruns contradict them, and DRILLS.md still has no results (:34-35).
2. **Condition 2.** gateway.py:17 still says "load shedding protects the requests already admitted", which review 03 M3 refuted. I45's open part (8-16 forwarded requests per backend, deployment.yaml:45 and gateway/hpa.yaml:7-8, against two llama.cpp slots, llm.yaml:82-83) appears in no operator document beyond SEMANTICS.md:16's "it may still wait for a slot". CAPACITY.md:162-163 says requests "wait up to 10 s" (2 s since `5cb0300`, deployed at 16:50 per OPERATING_RECORD), and RUNBOOKS.md:49 has operators compare "queue time vs time after admission", which cannot see llama.cpp's queue. Drill 16 ran with the 2 s wait: 617 shed, 386 admitted requests over 2 s, TTFTBurnRate and TailLatencyBreach on `chat/stable` (confounded by a third model server).
3. **Condition 3, in part.** Row R4's "queue timeout 2 s, cap 512 in the gateway and llama.cpp" holds only on Kubernetes. The Compose environment (OWNER_MANUAL.md:17, 42) runs the gateway without `--queue-timeout` or `--max-output-tokens` (the Compose file in `deploy/compose/`, lines 49-54; the default is 10 s, src/sit/ops/cli.py:409) and llama.cpp without `-n` (lines 35-41). Its gateway port is published only on 127.0.0.1, which limits the exposure.
4. **Condition 1, minor.** CAPACITY.md:146 cites only the first, dirty-tree run for the 0.5 figure and the 0.9-1.5 saturation range. The rerun stopped at 0.75.

Condition 4 holds in its listed senses. I49 is stated where operators read it (ACTIONS.md:88), and I47 is labelled designed, not built (AUDIT_V3.md:165).

**Strongest remaining objection.** Neither latency-fault drill fired a TTFT alert (1: CPU saturation at E1's strength; 9: a 2.5 s canary delay), yet the runbook tells operators that both verified TTFTBurnRate and TailLatencyBreach.

**What would change the verdict.** RUNBOOKS.md:55, :69 and :133 corrected to the records, and DRILLS.md's matrix written. gateway.py:17 and CAPACITY.md:162-165 corrected, with I45 stated there and in the TTFT runbook. Row R4 scoped to Kubernetes, or Compose given both settings.

## Role 04, low-latency systems: reject

Rows checked: R1 (bench_ops_v3.py:97-101; both `meta.json` clean), R4 (runtime.py; sit-rules.yaml:772-790), R5 (service.py:826-829, 853-872, 592; test_ops_capacity.py:90, :127), R7 (gateway.py:692-716, 455) and R10 (checkpoint.py:157-164) hold. R9 overstates: the manifest holds 45 of the 58 files under `results/bench-ops/`, not `**`, and omits the profile BENCHMARKS.md:199 cites.

**Conditions that failed**
1. **Condition 2: the instrument's error comes only from a benign condition.** BENCHMARKS.md:20 gives a first-token timestamp error of at most 1.1 ms at the 99th percentile "with and without CPU noise". The noise was one CPU hog with the cluster paused, so the gateway kept a free vCPU (bench_ops_v3.py:825; BENCHMARKS.md:3-4; load average at most 0.82, `meta.json`), and the gateway ran with `--max-concurrency 256` (:809). The drills' records give the deployed gateway's maximum event-loop lag, which bounds the loop's share of that error, as 29-473 ms, and as 147 ms in drill 1 at E1's fault strength (K4). Only OPERATING_RECORD.md:120 mentions any of them (0.47 s, during a host job). CAPACITY.md:170-172 and appendix F (F_platform.tex:98-99: "BENCHMARKS.md measures the gateway's delay under CPU noise") send readers to the 1 ms figure.
2. **Conditions 2 and 3: I40 is "fixed by configuration" (AUDIT_V3.md:158; sit.yaml:14), but the configuration bounds streams only.** At 1,252 requests/s, two loop-lag samples exceeded 1 s, the mark that rejected 2,000 streams. Yet that run is "Pass: yes", and the table shows only its 0.99 s last-two-minute maximum (BENCHMARKS.md:79; the sustained part has no stall mark, bench_ops_v3.py:599-602 against :699). RESUME.md:91 turns this into "event-loop lag up to 0.99 s". CAPACITY.md:95-96 puts the checkpoint at the deployed bounds at 168 MiB, above the 154 MB that stalled 1.15 s (`v3/stall.json`), and record-heavy checkpoints pickle more slowly per byte (0.71 s for 58 MB, `sustained.json`). The combination of 1,000 streams with the documented rates never ran. CAPACITY.md:134-136 does disclose the two samples.
3. **An unstated limit.** After an outage, the first closing tick closes every missed window in one uninterrupted step (engine.py:118, 524-526; service.py:594-613). By P1, at the guidance's 1,000 streams this takes at least 9-10 s per hour of outage. Readiness fails within about 10 s (monitor/statefulset.yaml:47-51), and past about 2-4 hours the step outlasts liveness (:52-56). I did not run this as a service. CAPACITY.md's "Pauses" section and DISASTER_RECOVERY.md:18 ("ready within 60 s") omit it.

Conditions 4 and 5 hold otherwise: the failed stall run, the withdrawn 40,000 requests/s and the first harness's defects stay visible.

**Strongest remaining objection.** For a study of whether TTFT spread widens, the gateway's own delay under the fault being studied (up to 147 ms in drill 1) is recorded but not reported. The documents cite a 1 ms figure from a quiet machine in its place.

**What would change the verdict.** The drills' gateway and monitor loop lags reported beside the gateway table and in appendix F, or a gateway benchmark at the deployed CPU request under E1's noise. The sustained runs held to the stall mark and reported with their whole-run maximum. I40 restated as bounded in streams only, or the checkpoint taken off the loop. Catch-up closes that yield between windows, or the limit stated.
