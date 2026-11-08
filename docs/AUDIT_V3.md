# Audit at the start of the production-systems work (2026-11-07)

Part 1 of the production directive: reconstruct what exists, check what is genuinely correct,
and rank what is wrong, before building on it. Scope: the research (paper, library, experiments,
data) as left by the v0.2 remediation on `v2/audit` (`7f15f86`), and the operations platform
built on top of it in this phase (branch `engineering/sit-production-platform`). This is an
internal review by the AI system that did the work, with evidence links; it is not independent
human review, and the items marked **[human]** need one.

Severity: **critical** changes or removes a headline conclusion or makes the system unsafe to
run; **major** materially weakens a claim or a guarantee of the system; **moderate** affects
interpretation, a secondary claim or operability; **minor** is presentation.

## 1. What exists (reconstructed)

| Component | Evidence | Checked how |
|---|---|---|
| The research library `src/sit` (detectors, calibration, sketches, windows, checkpoints, baselines) | 530 research tests; `mypy --strict` | full test suite passed on 2026-11-07 (Python 3.13); the platform tests also on 3.10 |
| The paper (45 pages, `paper/v2`) and its claims trace (`paper/CLAIMS.md`) | `docs/RESULTS_V2.md`, `docs/LIMITATIONS_V2.md` | not re-derived in this phase; the v0.2 verification logs (`docs/logs/verify_all.json`, 2026-11-06) are the latest end-to-end check |
| Proofs (delayed-feedback tracking, run bounds, spread propositions) | `docs/PROOFS_V2.md`, `docs/MATH_VERIFICATION.md`, exhaustive and property tests | internal review A; **[human]** verification outstanding |
| Statistics (registered tests, dependence, power) | `docs/STATS_VERIFICATION.md` | internal review B; **[human]** statistician outstanding |
| Data (testbed campaigns, RCAEval, FreeInference, coding-agent traces, the one-year dataset) | `docs/DATASETS.md`, `docs/DATA_ACCESS.md`, `data/*/files.sha256` | provenance table; publisher checksums where they exist |
| Reproduction | `experiments/reproduce_all.py --check`, `results/MANIFEST.sha256`, `scripts/verify_all.py` | byte-for-byte on the authoring environment (2026-11-06) |
| GPU study | `docs/GPU_EXPERIMENT.md`, `scripts/gpu_experiment/` | harness verified on the CPU fake engine; **not executed** (no GPU, no authorization) |
| Streaming monitor in the library (`sit.windows.StreamingWindower`, `Detector`, checkpoints) | `experiments/bench.py`, `results/bench/` | detector benchmarks from v0.2 |
| **New:** operations platform `src/sit/ops` (engine, service, gateway, actions, incidents, backups) | 100 platform tests; [platform/SEMANTICS.md](platform/SEMANTICS.md) | this phase |
| **New:** deployments (Compose, kind, GKE Terraform), drills, CI/CD, security | `deploy/`, `results/drills/`, `docs/operations/`, `docs/security/` | this phase |

## 2. Findings by area

### Architecture
The research library is a set of functions over window series plus a streaming detector, with no
service around it: nothing measured requests, delivered telemetry, alerted, or acted. The
platform adds those (ARCHITECTURE.md). Structural risks found and how they stand: the monitor is a
single replica per shard, so a crash stops engine alerting for the restart (the conventional path
continues; drill 14); per-stream state is dominated by exact burn-rate ring buffers (about
240 KB per stream with three SLOs at 60 s windows; I2, BENCHMARKS.md).

### Algorithms
The detector, tracker and sketch are unchanged and covered by the v0.2 tests. The new engine's
semantics (event time, watermarks, idempotent lifecycle, missing data, burn rates) are specified
in SEMANTICS.md and property-tested against a reference model (agreement, determinism, duplicates,
reordering, prefix closure, checkpoint equivalence). Window p95 breach equals window burn above 1
for the order-statistic quantile (property test). Known algorithmic limits carried over from the
paper: weak finite-window calibration on sparse streams; baselines with documented weaknesses
(`docs/REMEDIATION.md`, C4-C11).

### Mathematical proofs
Re-derived in v0.2 (review A, `docs/MATH_VERIFICATION.md`): run bounds corrected by one window,
the spread proposition narrowed. No new theorems were added in this phase. **[human]**: an
independent probabilist should check Theorem 1 and the appendix proofs.

### Experimental methodology
Pre-registration with dated deviations (D1-D7 and the later protocols), equal tuning budgets,
matched calibration, Holm-corrected exact tests. The main methodological limit stands: the testbed
held 6 eligible breach episodes, too few to separate detectors; the production results depend on
how dependence among episodes is treated (LIMITATIONS_V2.md, item 1).

### Data provenance
Local digests are distinguished from publisher checksums (`docs/DATASETS.md`, F13). The one-year
dataset has severe missing-TTFT periods; the platform's semantics make the same point
operational: a missing TTFT is reported, never counted as fast.

### Scientific claims
Negative and mixed results are preserved: the spread did not consistently improve the ridge
forecaster; the p95 baseline often matched or beat the learned forecasters; calibration is weak
on sparse streams; the GPU study is unexecuted. Nothing in this phase changes a research claim;
new platform results are reported separately and labelled as engineering measurements.

### Statistical assumptions
Bounds are labelled with their independence assumption; cluster-robust analyses were post hoc
(F06, F07). **[human]**: a statistician's review of the dependence analysis.

### Performance measurements
Detector benchmarks exist (`results/bench`). The platform's were missing; they are now measured
([platform/BENCHMARKS.md](platform/BENCHMARKS.md)): engine ingest per event, window-close cost,
memory and checkpoint size per stream up to 10,000 streams, HTTP ingest per fsync mode, gateway
overhead.

### Source-code quality
ruff and `mypy --strict` clean on 46 source files; 630 tests. The platform tests run on Python
3.10 and 3.13. Two classes of defect were invisible to the unit tests and found only by deploying
(I4-I8) and by running drills (I9-I12, I25): the worst of them, I25, made every automatic
mitigation undo itself, and every unit test of the action path passed throughout.

### Reproducibility
Research: byte-for-byte reproduction in the pinned authoring environment. Platform: images built
from hash-locked requirements on a digest-pinned base; manifests rendered and checked in CI; the
local cluster rebuilt from the repository several times. Drills are scripted and their records
machine-generated.

### Security
[security/THREAT_MODEL.md](security/THREAT_MODEL.md), [security/FINDINGS.md](security/FINDINGS.md).
Before this phase the library's checkpoints already had an HMAC and an allowlisting unpickler
(F14). Platform findings fixed in this phase: unauthenticated read endpoints, open gateway admin
reads, URL schemes, pip in the image, an enabled Prometheus admin API, NetworkPolicies not
enforced on the development host.

### Reliability
Drills and chaos experiments ([operations/DRILLS.md](operations/DRILLS.md)) with machine-checked
expectations; failure modes in ARCHITECTURE.md section 5.

### Operational readiness
An owner-operated demonstration environment with SLOs, alerts, runbooks, incident records,
backups with a tested restore, scheduled health checks and an operating record. Not production:
no users, no on-call rotation, a few hours of operating history, one machine.

### Open-source documentation
README, CONTRIBUTING, SECURITY, CHANGELOG exist from v0.2; the platform documentation is new in
this phase (docs/platform, docs/operations, docs/security).

## 3. Ranked issue register

Status: **fixed** (commit), **open**, **owner** (needs the owner's decision or action), **[human]**
(needs an independent expert), **blocked** (environment).

| # | Severity | Area | Issue | Evidence | Status |
|---|---|---|---|---|---|
| I1 | critical | operations | No way to verify that SIT helps in operation: the paper is observe-only, with no service, incidents or mitigation around it | this audit | **open, with a pilot**: the platform exists and the closed-loop pilot E1 ([PROTOCOL_E1.md](PROTOCOL_E1.md)) ran its eight evaluation episodes (2026-11-07, 09:06-12:44 UTC): no trigger acted in any episode at the registered fault strength, so E1 cannot say whether SIT helps in operation (`results/experiments/e1/report.md`). Answering it needs a fault that breaches reliably and more episodes |
| I2 | major | performance | Engine state 244 KB per stream (exact 3-day burn-rate ring buffers in int64 for three SLOs): a projected 2.4 GB at 10,000 streams, and 1.1 s checkpoints at 1,000 | [platform/BENCHMARKS.md](platform/BENCHMARKS.md) | **fixed** (`b1db73e`): 64 KB per stream, 0.32 s checkpoints at 1,000 streams, measured; at 10,000 streams a checkpoint still pauses ingestion for 4.9 s (shard past a few thousand streams) |
| I3 | major | operations | Python 3.10 (supported by `pyproject.toml`) broke the platform: `asyncio.TimeoutError` is not the builtin before 3.11, so the gateway's telemetry emitter died on its first idle wait | `f41f434` | fixed; tests on 3.10 |
| I4 | major | Kubernetes | Overlay Secret created in `default`; pods referenced the unhashed name and never started | `de82524` | fixed; `check_manifests.py` |
| I5 | major | Kubernetes | Gateway pods could not read their secret files (no fsGroup); crash loop | `de82524` | fixed; checked |
| I6 | moderate | Kubernetes | Model image directory created 0444 by `COPY --chmod`; init container failed | `de82524` | fixed |
| I7 | major | security | NetworkPolicies not enforced on the development host (kindnet needs nftables queue; kernel lacks it) | `de82524` | fixed for kind (kube-router add-on), verified 8/8 |
| I8 | moderate | Kubernetes | Requests did not fit a two-vCPU node | `de82524` | fixed |
| I9 | major | actions | A configuration reload did not reload the action policy, so authorizations never took effect | `2be873b` | fixed; test |
| I10 | major | actions | A drill authorization outlived its drill; after a sandbox restart the monitor acted on it | OPERATING_RECORD Run 2, audit records 2-4 | fixed: authorizations expire with the drill; harness resets faults |
| I11 | major | serving | llama.cpp's default 8 GiB host prompt cache vs a 1.5 GiB container limit: memory grew to 96% of the limit in 80 minutes, then the kernel OOM-killed the stable server twice (05:30:48 and 05:51:08) | ContainerMemoryNearLimit; kernel log in `results/operations/kind-2026-11-07/2026-11-07T0540-oom-llm-stable/`; OPERATING_RECORD Run 2 | fixed: `--cache-ram 128` |
| I12 | moderate | alerting | On a 95% latency objective no burn-rate rule fires in under 43 minutes even at 100% slow requests; a low-traffic stream never has a determined window for TailLatencyBreach | ALERTS.md, drill 9 | documented; fast signals and SIT carry fast detection; low-traffic canaries remain a gap |
| I13 | moderate | security | Read endpoints of the monitor and the gateway's admin reads needed no token | `2be873b`, `c84fe8a` | fixed; authorization matrix test |
| I14 | moderate | operations | Zero-token completions were counted as missing TTFT (false TelemetryLoss) | Compose Run 1 | fixed; test |
| I15 | moderate | operations | One shared admission limit let a slow backend starve the other | Compose Run 1 | fixed: bulkheads; test |
| I16 | moderate | operations | `crictl rmi --prune` in the node removed the volume provisioner's helper image; new volumes could not be provisioned | OPERATING_RECORD Run 2 | fixed by reloading the image; documented: never prune the node's images wholesale |
| I17 | moderate | CI | GitHub Actions blocked by the account's billing: no workflow has run on GitHub | `docs/TEST_REPORT.md` | **owner** |
| I18 | moderate | cloud | No GKE deployment: Terraform validated only | COSTS.md | **owner** (authorization and budget) |
| I19 | moderate | research | GPU study unexecuted | GPU_EXPERIMENT.md | **blocked** (hardware) / **owner** |
| I20 | moderate | research | Testbed underpowered (6 eligible episodes); production conclusions depend on dependence assumptions | LIMITATIONS_V2.md | **[human]** statistician; stated in the paper |
| I21 | minor | security | Research environment pins Pillow 12.3.0 (39 advisories) for byte-for-byte figure reproduction | FINDINGS.md F7 | **owner** |
| I22 | minor | operations | No egress NetworkPolicy | FINDINGS.md F27 | open |
| I23 | minor | operations | Monitor is a single replica per shard | ARCHITECTURE.md section 7 | open (designed: shards; not HA) |
| I24 | minor | documentation | A legacy report linked a missing figure | `8b0393a` | fixed |
| I25 | critical | actions | No scale-to-zero action could ever pass verification: the API server omits `spec.replicas` when it is 0 (`omitempty`) and the executor read that as an error, then rolled the change back after 60 s. Both enforce-mode actions scale to zero, so no automatic mitigation could stick on the cluster; the unit tests used an in-memory executor and missed it | audit records 2-4 and 14-16; `results/drills/superseded/README.md` | fixed: missing means 0; test against a server that answers like the API server; a failed verification's audit record now carries the last read |
| I26 | moderate | drills | The drill harness held its samples in memory: a crash at the end of a drill lost its whole record (it happened once, after the operator moved the drill's directory during the run) | `results/drills/superseded/README.md` | fixed: samples appended to `samples.jsonl` as they are taken |
| I27 | moderate | operations | Four scheduled jobs (backup 06:17, health checks 06:20, 06:25, 06:40) failed with "connection refused" to the monitor's Service while it was ready and scraped; each job pod made one attempt, and a failed status read cut the probe's report off (a SystemExit escaped its handler) | job logs; Prometheus (`kube_pod_status_ready`, `up`); OPERATING_RECORD Run 2 | fixed: refused connections retried twice, every check reported (`4c9c390`); cause unconfirmed (most likely network-policy programming for new pods) |
| I28 | moderate | serving | Gateway measurement: wall-clock intervals, an idle-read timeout standing in for the first-token deadline, LF-only SSE parsing (CRLF framing left every request without a TTFT), event counts instead of token counts (review 06) | `docs/reviews/06-streaming-algorithms.md` | fixed `a348b12`; test |
| I29 | moderate | telemetry | The emitter's buffer could evict part of a batch in flight, after which `popleft(n)` discarded newer unsent records and counted them sent (review 06) | review 06 | fixed `a348b12`; test |
| I30 | major | security | One token for gateways and Alertmanager (a gateway could forge alerts); no global bound on in-flight records, open incidents, timelines or webhook size; the monitor started without tokens (review 10) | review 10 M2, M3 | fixed `de44471`, `e6a4e1c`; deduplication map bounded later (I34); the journal between checkpoints is still unbounded |
| I31 | moderate | actions | A scale-up verified when pods were created, not available; a mitigation undone mid-incident went unnoticed (review 09) | review 09 R1, R2 | fixed `b778323`, `70c77f9`; tests |
| I32 | moderate | research | E1's fault as planned (K = 4 at 0.5 requests per second) did not breach the SLO; the pre-set rule raised the load to 0.8 | `results/experiments/e1/check-k4*.json`, PROTOCOL_E1 amendment 7 | handled by the protocol's rule; reported |
| I33 | major | capacity | The headline ingest rate (about 40,000 requests/s) was a 20 s burst with no window close or checkpoint, counting HTTP acknowledgements of an uncommitted tree; the in-flight bounds would refuse records from about 1,360 requests/s at 4:1 (reviews 02 and 04) | reviews 02 M1, 04 M1 | withdrawn from every document; third harness with sustained runs (`experiments/bench_ops_v3.py`) |
| I34 | major | capacity | Memory model omitted checkpoint copies: reading a header read the whole checkpoint, recovery held four payload copies, backups were built in memory on the event loop; the deduplication map was unbounded (review 02) | review 02 defects 1, 3 | fixed: header read as one line, payload read once, MAC incremental, backups streamed from a worker thread, deduplication ids bounded (tests in `tests/test_ops_capacity.py`) |
| I35 | moderate | capacity | No disk model: the outputs file never rotated, nothing projected the volume's free space, Prometheus retention by time only (review 02) | review 02 defect 4 | fixed: outputs rotated by size, `sit_state_volume_free_bytes` and `StateVolumeFillingUp`, Prometheus retention 7 days or 3 GB |
| I36 | moderate | recovery | Recovery claims cited drills and measurements that did not exist; drill 14 force-deleted the pod (a graceful exit); the restore drill restored onto the same volume and compared nothing (review 02) | review 02 defect 5 | documents corrected; drills 14 and 15 kill the process; restore drill rewritten |
| I37 | moderate | serving | CR-only SSE events were recognised one chunk late and an unterminated final event was never parsed; the gateway's connection pool (100) was a hidden queue below the bulkheads (review 04) | review 04 R7, minor | fixed; tests |
| I38 | moderate | latency | One event loop ran closes, checkpoints and backlogs without yielding, refused batches were parsed first, and nothing measured loop stalls (review 04) | review 04 M4 | fixed: yield between inputs, refusal before parsing, loop-lag and GC metrics with alerts |
| I39 | major | testing | The CI test job's coverage gate (90% of the whole `sit` package, the platform included) fails: 81.7% at `61c3241`, because the platform's command line, demo, load generator and rule generator had no in-process tests (0-45%); no earlier run had measured it, since the workflow has never run on GitHub and the local runs called pytest directly. Two docstrings cited test files that never existed: `ops/cli.py` (`tests/test_ops_cli.py`, "runs each one") and `ops/slo.py` (`tests/test_ops_slo.py`, also found by review 07) | first local run of the CI job (`docs/operations/CI_LOCAL_RUN.md`, run 1); a scan of every cited test path | fixed: new tests run the platform's commands in-process against live servers (`tests/test_ops_cli.py`, the demo included), the emitter over HTTP, the HTTP executor against the gateway, the stand-in server's fault hooks and the Alertmanager push; coverage 91.69% in run 2, the gate unchanged at 90%; both docstrings corrected |
| I40 | moderate | latency | At the configured stream bound (2,000 streams, 20 requests per stream per window, 667 requests/s, deployed configuration, 11 minutes) every event was applied, but checkpoints of 154 MB took 1.15 s on average on the monitor's single event loop and the worst health-check answer took 1.36 s: the third harness's own pass mark (no stall over 1 s) failed, and `MonitorLoopStalled` (over 1 s) would ticket at that size. The memory bound held (peak 730 MiB of 1 GiB) | `results/bench-ops/v3/stall.json` | fixed by configuration: `engine.max_streams` lowered to 1,000, where every event was applied, the slowest answer took 667 ms and checkpoints 0.60 s (`results/bench-ops/v3-stall-1000/stall.json`); taking the checkpoint's serialization off the loop (a forked snapshot) is designed, not built |
| I41 | minor | alerting | `sit gen alertmanager --config` ignored the file: the Alertmanager grouping and timing were the defaults whatever the service's alert policy said (they equal the deployed policy today, so the committed file was right by coincidence) | reading `promgen.py` while writing its tests | fixed: the policy comes from the service configuration; `test_the_alertmanager_config_follows_the_services_alert_policy`; the regenerated file is unchanged |
| I42 | minor | measurement | The inference-knee harness measured through `kubectl port-forward` with the load generator's keep-alive connections; reused connections that the server had closed failed with no response (`ServerDisconnectedError`), 15 of 67 requests at 0.5 requests/s, so the sweep stopped on failures that were the tunnel's (in-cluster through the gateway, E1 had 1 in 4,550) | the first knee run, `results/operations/inference-knee/superseded/` | fixed: `sit loadgen --no-keepalive` (one connection per request; `test_loadgen_can_open_a_connection_per_request`), used by the knee |
| I43 | major | serving | After the response headers every ending was a clean HTTP 200 counted `ok`: a timeout, an upstream break, a stream with no finish reason or `[DONE]`, an SSE error event; the load generator, the ground truth, did the same (review 03, M1) | review 03 | fixed: such streams are `failed` and the client's stream ends with an error event; the load generator counts them as errors; tests V1 (`test_streams_that_break_off_or_report_an_error_are_failed_generations`). A completion with no token is still `completed` and good for availability; `EmptyCompletions` (`a20c771`) tickets when they exceed 5% of a backend's completions (R2: their own outcome is open) |
| I44 | major | serving | The first-token deadline did not cover the admission wait or the wait for the server's response headers, and non-streaming requests timed out at the read timeout (30 s), not the 120 s budget (review 03, M2) | review 03 | fixed: both deadlines run from arrival and cover the header wait (504 with nothing sent); a non-streaming answer is buffered and sent complete, or a 504 or 502; test V2 |
| I45 | major | serving | Admission did not protect TTFT: 4 requests per backend per gateway replica against llama.cpp's 2 slots, so the excess waited inside TTFT, unseen; a request could wait 10 s against a 2 s objective; `max_tokens` was uncapped; a client leaving kept its place (review 03, M3) | review 03; E1's outputs (3-5 requests in flight at 13 of 217 window ends while none was queued) | partly fixed: admission wait at most 2 s, at most 512 output tokens (gateway and llama.cpp), a departed client cancelled (test V4); applied after the drills. Open: concurrency across gateway replicas is not bounded by the server's slots (admission on the backend's own queue is designed, not built) |
| I46 | major | capacity | The inference knee was reported as 1 request/s, the highest passing step of a sweep that was not monotone; the step at a realized 0.83 requests/s had failed (review 03, M4) | review 03 | fixed: documents restated by the first failing step (about 0.5 request/s); the harness now repeats each rate three times, records realized rates and stops at the first failure |
| I47 | moderate | serving | The SLIs ignore request size and decode speed: no input tokens, no TPOT objective, one e2e threshold for any output length; timeouts leave the window p95 and cancellations every SLI (review 03, M5) | review 03 | open (designed, not built): input tokens in the lifecycle events, a TPOT SLI, e2e conditioned on output length |
| I48 | moderate | research | Part of E1's TTFT was spent before the request reached the model server: in the worst window (10:03, B1-A1, p95 TTFT 3.29 s) the arrival-to-start p95 was 0.95 s, and 10 of 217 stable windows had its p99 above 20 ms, with no request queued for admission (review 03, M6) | `results/experiments/e1/outputs-eval.ndjson` (the windows' `queue` latency) | reported in PROTOCOL_E1 and appendix F; whether it was the gateway's event loop or its host's CPU is not recorded |
| I49 | moderate | actions | `rollback-canary` moves all traffic to the stable server without checking its capacity: in the error-rate drill, after the canary was removed at 106 s the stable stream's 1-minute p95 TTFT reached 2.63 and 2.50 s, and the drill passed because untouched streams are checked for alerts only (review 03) | `results/drills/error-rate/` | open: the action's precondition and the drill's verdict do not yet look at the receiving server's headroom; documented in ACTIONS.md |
| I50 | major | alerting | Labelled counters were created at their first increment, and Prometheus sees no increase for a series that first appears with the value 1: the first bad configuration reload left `sit_config_reloads_total{result="invalid"}` at 1 and ConfigReloadFailed never fired. The same held for the first failed action, the first timeout or error per backend, and the first empty completion; promtool's unit tests start every series at 0 and could not show it | drill 12 (`results/drills/superseded/bad-slo-config-1620/`) | fixed: the monitor and the gateway create every label set the rules read at start-up, at 0 (actions per configured action, again on reload); a test derives the list from the generated rules and fails if a rated series is missing at start-up. Verified on the cluster: drill 12 rerun at 17:02 on the image built from `f06a3f1`, ConfigReloadFailed fired 36 s after the bad reload (`results/drills/bad-slo-config/`) |
| I51 | moderate | drills | A drill's recovery undid a rollout it had not made: at 15:18 the API server refused drill 2's injection, the recovery's bare `kubectl rollout undo` still went one revision back, and the canary ran its 06:02 template (1 s probe timeouts instead of 3 s, no 20 s pre-stop drain, 30 s instead of 135 s to terminate) from 15:19 to 16:53. Drills 2, 3, 5, 7, 8, 9, 10 and 12 of batch A ran on it. Found when the redeploy's server-side apply reported conflicts on exactly those fields | the canary's ReplicaSets (revision history 2, 4, 6, 8, 10 on the 06:02 template); the canary pod names in `results/drills/*/samples.jsonl` | fixed: drills that change a Deployment record its revision before the fault and return to that revision only if it changed (`Rollout` in `scripts/drills/drill.py`); the committed template re-applied at 16:53 after checking the conflicting fields. The batch A records stay as they were run, with this noted in DRILLS.md |
| I52 | major | drills | Drills 3 (queue overload) and 16 (autoscaling) created their load with `kubectl create job`, whose pod has no security context, and the namespace's restricted Pod Security admission refused every pod: drill 3's burst never started in its runs at 15:28 and 16:55, the harness did not check, and both records read as "no alert fired". The 15:28 failure was first attributed to the burst's requests ending at end-of-sequence tokens, which was wrong: the request rate never rose above the load generator's 0.8 per second | the Job's `FailedCreate` events at 16:55; `sum(rate(sit_gateway_requests_total[1m]))` at 15:27-15:33 and 16:54-17:01 | fixed: drill load runs as a Job with the load generator's restricted pod spec (checked by a server-side dry run), and the drill stops with "fault not applied" if its pod is not running within 90 s; both records superseded with corrected notes; drill 3 rerun pending |
| I53 | major | alerting | An incident, and so a mitigation, could open minutes after its alert. In drill C4 the canary's first alert (a 3d-6h availability burn ticket) was silenced by a silence an earlier drill had set for its own lingering slow-burn tickets (label silences cover new alerts with the same labels for their whole duration); it still created the stream's Alertmanager group, so the next alert (HighErrorRate, 17:23:53) waited for the group's next 5-minute `group_interval` flush: the incident opened at 17:27:43, two minutes after the fault ended and the drill's authorization was withdrawn, and the controller recorded a dry run instead of the failure the drill tests. At 0.16 requests/s the canary's 1h-5m page needs more than five minutes of 50% errors after an hour of normal traffic | `results/drills/superseded/api-unavailable-1720/` (timeline); `alertmanager_notifications_total` at 17:21:30, 17:26:30, 17:28:00; Alertmanager's groups and silences at 17:31 | partly fixed: `group_interval` 1 minute (the receiver is the incident flow, which deduplicates; regenerated Alertmanager configuration); drill C4 rerun after it. Open: the harness's silences still hide a later drill's slow-burn tickets on the same stream for three hours, and a silence that hides a new incident's alert is the same hazard for an operator (ALERTS.md) |
| I54 | moderate | alerting | A sender's clock running ahead was not detected for at least ten minutes: in drill C3 the canary's gateway stamped its events 300 s ahead, the monitor refused 180 of them as future over three minutes (those requests vanished from every SLO of the stream), and no alert fired: `TelemetryDropped` needs 10 minutes above 1% of applied events, `StreamSilent` ten silent windows | `results/drills/superseded/clock-skew-1750/` (ingest counts per sample) | fixed: `TelemetryFromTheFuture` tickets once any event is refused as future for a minute (no future-stamped event appears in any other drill record); promtool scenario 15; drill C3 rerun after the rule was deployed |
| I55 | moderate | actions | Verification accepts the target state the first time it reads it: in drill C5, with a second actor setting the canary back to one replica every 2 s, `rollback-canary` was verified 0.54 s after its write, before the second actor's next write, so it recorded `succeeded`, not a failed verification and a rollback; the drift detector saw the revert 16 s later and raised `MitigationReverted`, and nothing re-applied or escalated beyond that ticket | `results/drills/superseded/fighting-controller-1811/` (audit records 41-44) | fixed in code (2026-11-07, after the drill): verification also requires the state to hold for `verify_hold` (15 s by default, read about once a second); a change undone within it fails verification and is rolled back once (`test_a_change_undone_during_the_hold_fails_verification_and_is_rolled_back`, `test_a_change_that_holds_succeeds_and_says_how_it_was_verified`). A revert after the hold is still only `MitigationReverted`. Drill C5 is to be rerun on an image with the fix |
| I56 | major | research | E1's SIT arm could not alarm: the detector's tracker was calibrated on 23 windows, too few normal ones for its 5% target, so its conformal start was clipped to the top of its range, where a clipped score never exceeds the threshold; over 217 evaluation windows the threshold fell 16% of its range and stayed at least 0.059 above every score. Appendix F and PROTOCOL_E1 had blamed the fault's strength for both triggers. Review 08 (V7) predicted it before the analysis | `results/experiments/e1/detector.bundle`, `outputs-eval.ndjson`; final review 08 | documented: PROTOCOL_E1's outcome, appendix F and the review board now say the SIT arms ran as no-action and conventional-only arms (macros `EOne*`); a rerun with enough normal calibration windows (review 08 asked for 58) is not done |
| I57 | major | durability | Three engine and journal defects found by final reviews 05 and 06: under `fsync: interval` nothing synced until the next append, so the documented 200 ms bound did not hold when traffic paused; a failed journal write (a full volume) left its record buffered, to be written later under a reused sequence number, and the journal could not be reopened; a request whose terminal event arrived late was counted late and again as missing; and windows lagging a clock moved by a start-up grace were refused for good | final reviews 05 and 06 | fixed (`6d6476d`, `cfee91a`, `ab0cf05`), each with a test; the cluster ran an older image until the redeploy recorded in OPERATING_RECORD.md (the batch C drills ran on `cb77455`, without these fixes); the timer's bound was corrected in round 2 (I58) |
| I58 | major | durability | Round 2 of final reviews 05 and 06: the action audit log, on the same volume as the journal, kept the journal's old defect (a half-written record, or a record whose fsync failed followed by the next append under the same sequence number, broke the hash chain, and the monitor then refused to start with the deployed action policy); a journal that refused appends stayed ready and green, a failed segment rotation left a closed file and made shutdown raise, and a refused input whose fsync failed was replayed after a restart; the interval timer synced only once a record was an interval past the last sync, so a record could wait 1.5 intervals (300 ms, documented as 200 ms) | final review round 2 (`docs/reviews/final/05-06-correctness-streaming-round2.md`), each reproduced in-process | fixed: the audit log truncates a failed write and stops on a failed fsync or truncation (`AuditLogFailed`), the journal removes a refused record and stops cleanly on a failed rotation, `close()` never raises, readiness fails and `sit_state_write_failed` with the `StateWriteFailed` page report either file; the timer syncs a record within one interval; each with a test (`test_a_failed_audit_fsync_stops_the_log_and_the_monitor_can_still_start`, `test_a_failed_fsync_in_an_append_removes_the_refused_record`, `test_a_journal_that_cannot_create_a_segment_refuses_appends_and_closes`, `test_readiness_and_a_gauge_report_a_state_file_that_refuses_appends`, `test_the_service_syncs_an_interval_journal_on_its_own_timer`) and promtool scenario 16 |
| I59 | major | drills | The drill harness pushed the repository's action policy, not the one the running image accepts: once `verify_hold` was committed (`93b75e3`, for the next image), drill C6 pushed a policy the running monitor (`cb77455`) refused with 422, the drill stopped before its fault, and the ConfigMap kept the drill's enforce policy with its authorization, which a restart or a later reload would have loaded. Batch C ended there; drills C6, 3, C4 and C3 did not run on that image | `/tmp` batch log; `results/drills/superseded/controller-restart-1918/`; OPERATING_RECORD 19:18-19:25 | fixed: the committed dry-run policy as at `cb77455` was put back by hand and reloaded at 19:25 (both actions `dry_run`); the harness now puts the previous policy back when the monitor refuses a new one and then stops the drill. Configuration for a newer image is committed only with that image, or before a batch, not during one |
| I60 | major | drills | Drill C7's NetworkPolicy did not partition anything that mattered: a policy is checked only for new connections, and the gateways' established connection to the monitor carried telemetry through the whole fault (the monitor applied about 4 records/s throughout; the gateways' pending telemetry stayed at 0 to 4). The policy also cut the scheduled backup and health check, and its 3 minutes were shorter than `MonitorNotIngesting`'s and `StreamSilent`'s designed detection times (about 10 minutes each), so the drill tested neither the partition nor its alerts | `results/drills/superseded/network-partition-1903/` (`partition-metrics.json`) | fixed in the harness: the committed policy minus the gateways, the node's connection-tracking entries to the monitor's port deleted, a 20 s check that ingest stopped (else the drill stops), and a 12-minute fault; rerun on the final image |
| I61 | major | alerting | While the monitor is down nothing pages anyone: every Alertmanager receiver is the monitor's own webhook, and three operator documents said the conventional path still paged | final review 09 | documents corrected; open: a receiver independent of the monitor |
| I62 | major | capacity | CAPACITY.md's memory formula underestimates (no process baseline, too little per stream, one checkpoint payload where saves peak at 1.3-2.1); the deployed bounds may need 0.85-1.02 GiB or more against the 1 GiB limit | final review 02 | stated in CAPACITY.md; open: lower the bounds or raise the limit, and measure at them |
| I63 | major | drills | In batch D, drills C6 and C4 raised `HighErrorRate` on the canary but the monitor opened no page incident, so neither drill's action ran and neither tested what it was for; the records do not show why | `results/drills/controller-restart/`, `api-unavailable/` | open: not diagnosed |
| I64 | major | delivery | The cloud release rollback runs a bare `kubectl rollout undo` on every workload (I51's mistake) and does not delete a monitor pod stuck on a bad template | final review 09 | open (the cloud path has never run) |
