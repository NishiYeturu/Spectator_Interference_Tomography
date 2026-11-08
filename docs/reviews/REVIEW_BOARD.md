# Internal review board

Part 2 of the production directive asks for twelve reviewers with different objectives, a lead
integrator, recorded disagreements and a final review matrix. Every reviewer here is an **AI
reviewer** (a separate agent with a fixed brief, read-only access to the repository and no
CPU-heavy commands while experiments ran); none is a human, an independent referee or a
representative of any organization, and nothing below is peer review. The integrator is the AI
system that did the work, which is a conflict of interest the reader should keep in mind: the
reports themselves are kept unedited in this folder so that the integration can be checked
against them.

Each report has the same sections: scope, major defects, minor defects, missing evidence,
reproducibility, security or operational risks, testable remediation requirements, the tests
the reviewer would require, residual uncertainty and a verdict.

## Roles and status

| # | Role | Wave | Report | Verdict |
|---|---|---|---|---|
| 01 | Site reliability engineer (operations, SLOs, incidents) | 2 | pending (after the drills) | - |
| 02 | Infrastructure and capacity | 2 | [02](02-infrastructure.md) | accept with required changes |
| 03 | LLM inference serving | 2 | [03](03-inference-serving.md) | accept with required changes |
| 04 | Low-latency systems | 2 | [04](04-low-latency.md) | accept with required changes |
| 05 | Correctness and simplicity | 1 | [05](05-correctness-simplicity.md) | accept with required changes |
| 06 | Streaming algorithms | 1 | [06](06-streaming-algorithms.md) | accept with required changes |
| 07 | Probability and statistics | 1 | [07](07-probability-statistics.md) | accept with required changes |
| 08 | Systems research (the paper) | 1 | [08](08-systems-research.md) | accept with required changes |
| 09 | Kubernetes architecture and cloud infrastructure | 1 | [09](09-kubernetes-architecture.md) | **reject** |
| 10 | Security and platform | 1 | [10](10-security-platform.md) | accept with required changes |
| 11 | Incident commander | 2 | pending (after the drills) | - |
| 12 | Hiring committee (portfolio claims) | 3 | [12](12-hiring-committee.md) | accept with required changes |

The second wave reviews what the first wave could not: drill records, the experiment, the
ownership record and the portfolio claims, which did not exist yet. A final adversarial
acceptance review (Part 30) follows the remediation.

## Where the first wave agreed

Several defects were found independently by two or three reviewers, which is the strongest
signal the board produced:

* **A bad input could make the monitor unrecoverable** (05 M2, 06 R1-R2, 10 R4): inputs were
  journaled before validation and replay had no error handling; a first event with a wrong
  timestamp set the window grid. Fixed in `c7ec2a9`.
* **The kill switch did not survive a restart** (05 M5, 09 defect 3, 10 R5). Fixed for the API
  switch in `c7ec2a9`; the ConfigMap switch now blocks a deploy instead of being reset
  (`def2401`).
* **The actions could not hold a change** (09 defects 1-2, found first by drill 4 as I25):
  verification read back only the value written, and every deploy reset replica counts.
  Fixed in `c7ec2a9` and `def2401`; the first held mitigation on the cluster is audit record
  24 (06:21:55).
* **The platform's window breach is not exactly a window burn above 1** (06 R8, 07 item 2):
  documented in `192c2b4`; the label itself is unchanged (below).
* **Documents cited files that did not exist** (05, 06, 08, 09): BENCHMARKS.md now exists with
  its data (`6b54ca3`); DRILLS.md, CAPACITY.md and OWNERSHIP_REPORT.md follow their records;
  AUDIT_V3 I1 was reopened.

## Remediation matrix (first wave)

Status: **fixed** (commit, with a test where one is possible), **partial**, **documented** (the
behaviour stays, its limits are stated where users meet them), **open** (not done yet, and
said so), **disagree** (the integrator's reason is given; the reviewer's view stands in the
report).

### 05 Correctness and simplicity

| Requirement | Status |
|---|---|
| R1 reload and start-up reconciliation through the consumer and the journal | open |
| R2 validate before journaling; replay never raises | **fixed** `c7ec2a9` (`test_inputs_that_would_fail_never_reach_the_journal`, `test_a_record_that_fails_on_replay_is_skipped_not_fatal`) |
| R2 the error message names a `sit journal repair` that does not exist | **fixed**: the message now points to the restore procedure |
| R3 refuse a sequence gap unless overridden | **fixed** `c7ec2a9` (`test_recovery_refuses_a_journal_gap_unless_allowed`) |
| R4 approvals only for awaiting keys; ids unique across resets; done before the audit append | **fixed** `c7ec2a9` (three tests) |
| R5 persist the kill switch and approvals | **fixed** `c7ec2a9` |
| R6 export ingest statuses, alert on drops, clock before the first batch | **fixed** `c7ec2a9`, `c041b34` |
| R7 re-attach detectors on reload or restart; clear `detector_error` | **fixed** `33fbf70` (E1 itself still resets the state, as its protocol says): same bundle keeps its state, a missing, failed or changed one gets a fresh copy, and the runbook says so |
| R8 expiry independent of delivery order; independent reference model | **fixed** / partial `192c2b4` (the reference model states the rule itself but keeps the engine's structure) |
| R9 exact burn-rate comparison | **fixed** `192c2b4` (`test_burn_rate_rules_compare_exactly`) |
| Minor: torn audit tail blocks start-up; naive authorization times | **fixed** `c7ec2a9` |
| Minor: dead streams look healthy, retention relation unvalidated, action reports dropped on a full queue, failed checkpoint shipped in a backup, unflushed outputs file, journal append not fail-stop, unbounded incident and controller state | partial: incident state bounded (`de44471`); journal append fail-stop (`6d6476d`, final review 05) and the audit log's (I58, round 2); the rest open |

| Final review 05 (2026-11-07): C5's result contradicted where operators read; journal append not fail-stop; I50 not on reload; rate limits counted only applied writes; SEMANTICS overstatements | **fixed**: `dbe31cb` (ARCHITECTURE, ROLLBACK, ACTIONS state C5's failure and I55), `6d6476d` (a failed write is truncated away or the journal refuses appends; `test_a_failed_append_is_undone_and_the_journal_stays_readable`; I50 on reload), `4fcf705` (every attempted write counts against the rate limits), `b6a1c10` (SEMANTICS: early refusals, recovery's exception) |
| Review 05's fsync finding (first wave, never given a row): `fsync: interval` synced only inside a later append | **fixed** `6d6476d`: a timer at half the interval; `test_interval_sync_happens_without_a_further_append`. [corrected 2026-11-07, final review round 2: this row first said "the documents state the real bound"; they did not, because a record could wait 1.5 intervals. Fixed in I58: a record is synced within one interval of its append, plus any event-loop delay, which the documents now say; `test_an_interval_journal_on_its_timer_syncs_every_record_within_one_interval`, `test_the_service_syncs_an_interval_journal_on_its_own_timer`] |
| Final review 05, round 2: the audit log not fail-stop (the monitor could not start after a full volume); a failed journal stays ready; a failed rotation; a refused record replayed; ACTIONS' rate-limit wording and the kill switch's second check; I57's "deployed"; this row's neighbour | **fixed** I58 (code, tests, `StateWriteFailed`, runbook); ACTIONS steps 7 and the audit row; AUDIT_V3 I57 says what ran where; DRILLS.md's results and C5's false positive come with the drill results |
| Final review 06, round 2: the 1.5-interval wait; no test of the service's timer; late terminals of unseen requests hold deduplication ids; the grace tick refused after an outage beyond `max_close_per_advance` | **fixed** (I58: one interval, two tests); **documented** (engine.py's capacity note and SEMANTICS section 3: both remain, the second remote at the default) |

### 06 Streaming algorithms

| Requirement | Status |
|---|---|
| R1 clock from wall time before ingesting | **fixed** `c7ec2a9` (`test_a_new_state_starts_its_clock_from_wall_time`) |
| R2 `advance` never fails the service; gap record and alert | partial: the service catches up in accepted steps and replay skips failures (`c7ec2a9`); no gap record or alert yet |
| R3 export every status; alerts on drops and a stale watermark | **fixed**: exported and `TelemetryDropped` (`c041b34`); `WatermarkStalled` pages when the event-time clock falls 5 minutes behind (promtool scenario 10) |
| R4 hold the watermark after recovery for buffered telemetry | **fixed** `c7ec2a9` (`server.startup_grace`; `test_startup_grace_keeps_outage_windows_open_for_buffered_telemetry`) |
| R5 in-flight cap only for open records; global record budget | **documented**: a global budget exists (`de44471`); both caps count records held (open, or finished and waiting up to 90 s for their window), because what they bound is memory, not concurrency; CAPACITY.md now states the request rates at which each refuses (review 02 found the global cap counts finished records too, which this row used to omit) |
| R6 bound the queue in events and bytes; ticks never dropped | **fixed** `346656e`: `server.queue_events` (200,000) bounds queued events besides batches (each batch is bounded in records and bytes); a tick that finds the queue full is applied right after the current input; `WatermarkStalled` pages if the clock still stalls |
| R7 indexed inhibition, incremental window close, pickling outside the event loop | open; the deployed configuration now caps a monitor at 2,000 streams, the event loop's lag and GC pauses are exported (review 04, R4), and the consumer yields between inputs |
| R8 exact breach count, or document the lower-rank rule | **documented** `192c2b4`; the label stays the paper's sketch-based p95 (disagreement below) |
| R9 censoring of timeouts and cancellations in the TTFT statistics | documented as a limitation (same section); open |
| R10 gateway: monotonic intervals, first-token deadline, CR/LF SSE parsing, `usage` token counts | **fixed** `a348b12` (`test_gateway_parses_crlf_reasoning_usage_and_enforces_the_first_token_deadline`): times are the arrival's wall time plus monotonic elapsed time; keep-alive chunks no longer extend the first-token deadline; CRLF, CR and LF framing parsed linearly; reasoning and tool-call deltas count as output; `usage.completion_tokens` used when reported. SEMANTICS now says the first token is timed on receipt from the model server |
| R11 BENCHMARKS.md with results, commit and a request-rate sweep | partial `6b54ca3`; reviews 02 and 04 found the commit missing too (the runs measured an uncommitted tree): see their rows below |
| Minor: emitter eviction discarding unsent records, unpruned and uncapped per-stream service state, sketch re-sorting, unvalidated `sketch_eps`, per-replica bulkheads | partial: the emitter takes a batch out while it is in flight and puts a failed one back, dropping its oldest records if the buffer filled (`a348b12`, `test_emitter_never_mistakes_newer_records_for_the_batch_in_flight`); service state pruned and capped (`de44471`); the rest open |

| Final review 06 (2026-11-07): the fsync bound; catch-up refused after a start-up grace; a late terminal event also reported missing; the grace described as waiting for buffered telemetry | **fixed**: `6d6476d` (timer sync), `ab0cf05` (`test_windows_behind_a_grace_moved_clock_close_in_steps`), `cfee91a` (`test_a_late_terminal_event_is_late_and_not_also_missing`; the reference model follows), `b6a1c10` (SEMANTICS: a fixed 60 s grace) |

### 07 Probability and statistics

| Requirement | Status |
|---|---|
| 1 per-run bounds in the abstract and Section 7; the 5%-matched FreeInference result | **fixed in Section 7, not in the abstract** (after final review 07): Table `tab:perrun` gives the per-run and chained bounds of Theorem 1' with the realized rates for all 14 strata of every source; the one-year trace's come from a post hoc run of the guarantee study (`results/production/guarantee-chutes/`, its refit reproducing the registered TEST decisions exactly); per-run bounds 20 to 220 points there. The matched FreeInference result is in the abstract (`9b7c7a2`). [corrected 2026-11-07: this row first said "fixed", then "partly fixed"] |
| 2 platform breach semantics | **documented** `192c2b4` |
| 3 one-year trace with missing TTFT imputed as slow | **done, two readings** (post hoc, 2026-11-07): missing as a 120 s TTFT, which changes the features as well as the labels (`results/production/chutes/test-missing-deadline/`; 23 episodes only by SIT-forecast against 46 only by SIT-level of 1,129, p = 0.008), and, after final review 07, the labels-only variant it asked for (`test-missing-labels/`: the registered detectors scored against the same truth, decisions and episodes checked in `consistency.json`; 12 against 15, p = 0.70). The +infinity reading was not run; Section 7 says which readings were |
| 4 Figure 1's bootstrap intervals | **fixed** in v0.3: caption and discussion flag the under-coverage |
| 5 start condition stated with NaN and infinite scores; tests | open |
| 6 GUARANTEE.md and the `tracking_bound` docstring at v2 | open |
| 7 the young-series model in `burn_detection_times.py` | open |
| 8 TailLatencyBreach false-positive table | **fixed**: ALERTS.md, from `experiments/tail_breach_false_positives.py` (exact binomial; `results/alerts/`) |

### 08 Systems research

| Requirement | Status |
|---|---|
| R1-R5 rescope the abstract, introduction and conclusion; dependence; missing-data sensitivity; tracking against a re-fit baseline; below-chance recall | partial in v0.3 (`9b7c7a2`): R1 and R5 (the exclusion no longer leads; chance level stated), R2's claim corrected (the one-year trace is outside the coverage simulation), no recommendation over re-fitting; the missing-data analysis (R3) **done** on 2026-11-07 (post hoc; see 07 item 3); the re-fit comparison (R4) is open; after final review 08: the abstract and conclusion now state that the calibration hypothesis failed in 8 of 17 strata, and R3 is **done** (two missing-TTFT readings, the second the labels-only variant asked for in final review 07; the busiest stream's spread-only against static comparison under both, in Section 7 since final review 08's round 2, which found it computed but unreported; the restriction to stream-days with at most 10% missing was not repeated under them) |
| R6 claims tracing extended to v2 and P4 | open |
| R7 reopen I1; stop citing absent files | **fixed** (I1 reopened in AUDIT_V3; BENCHMARKS.md written) / partial (DRILLS.md follows the drills) |
| R8 what the paper may claim from the platform | accepted as the rule for the revision |
| R9 what E1 must have to count as evidence | partial **disagree** (below). V7 was right and was not acted on before the pilot: E1's SIT tracker started at the top of its range (23 calibration windows) and could not alarm in any episode; found in final review 08 and now stated in PROTOCOL_E1, appendix F and AUDIT_V3 I56 |

### 09 Kubernetes architecture

| Requirement | Status |
|---|---|
| R1 verify observed state and record it | **fixed** `c7ec2a9`, `b778323`: the observed state is the fewer of the pods that exist and the available ones, read from the Deployment (the Role gains `get` on the two Deployments), and recorded |
| R2 no pinned replicas, no forced conflicts, alert on drift | **fixed** `def2401` and `70c77f9`: every 30 s the monitor reads each target a verified mitigation changed for a still-open incident; a different value is audited once and pages as `MitigationReverted` (promtool scenario 9, `test_a_mitigation_undone_while_its_incident_is_open_is_detected`) |
| R3 durable kill switch; ConfigMap switch created once | **fixed** / partial: API switch saved (`c7ec2a9`); an engaged ConfigMap switch now makes a deploy fail instead of being reset (`def2401`) |
| R4 cloud path: limits, NAT or mirrored images, deploy identity, control-plane access, rollback on failure or cancel | **fixed** in code, never applied: limits (`def2401`); Cloud NAT, a deploy identity with its environment-bound federation, owner-only bootstrap of cluster-scoped objects, and rollback of every workload on failure or cancellation (`56e2ecc`; `terraform validate`, actionlint). Control-plane access stays the `master_authorized_cidrs` the owner sets |
| R5 termination budgets and probe timeouts | **fixed** `733cf5d` |
| R6 autoscaling on kind; alerts on idle autoscalers and failed actions | **fixed** `def2401`, `c041b34` |
| R7 unique image tags; an alert receiver that does not depend on the monitor | partial: content-tagged images (`def2401`); the only receivers are the monitor and the UIs (documented open) |
| R8 documentation: Run 2, dangling references, unrecorded claims | partial: Run 2 written from captured evidence (`734586a`); CAPACITY.md (`e6e7c3c`) and BENCHMARKS.md exist; DRILLS.md and the ownership report follow the drills |

### 10 Security and platform

| Requirement | Status |
|---|---|
| R1 bodies released before admission waits; in-flight body bytes capped | **fixed** `1fd13e2` (`test_gateway_bounds_request_bodies`) |
| R2 separate ingest and webhook tokens | **fixed** `de44471` (each refused on the other's endpoints; equal tokens refused at start; `test_monitor_endpoints_need_their_role`) |
| R3 global caps (records, incidents, journal bytes, webhook size) with alerts | partial `de44471`: in-flight records over all streams, open incidents (paged as `IncidentsRefused`), timeline entries, webhook size, export priority and `sit_slo_events` bounded, retired streams forgotten; the journal's size and the deduplication map are not bounded |
| R4 validate before journaling or quarantine on replay | **fixed** `c7ec2a9` |
| R5 persist the API kill switch, fail to engaged | **fixed** `c7ec2a9` |
| R6 enforce authorization scope, maximum validity, actor binding | partial `e6a4e1c`: an authorization may list its `targets` and then covers nothing else, and lasts at most 7 days; actor binding is open |
| R7 separate port for metrics and admin; fault token with TTL; token length | open |
| R8 keyed audit chain, signed backup manifests, backups outside the namespace | open |
| R9 hash-locked installs in deploy and release; deploy identity in Terraform | open |
| R10 kubelet scraping through `nodes/metrics`; namespace-scoped discovery; no `--web.enable-lifecycle` | open |
| R11 refuse to start without tokens unless explicitly insecure | **fixed** `e6a4e1c` (`auth.allow_unauthenticated`, set only by the loopback demo) |
| R12 correct THREAT_MODEL D1, D2, S2, T1, E1, E4 and FINDINGS F9 | **fixed** `e6e7c3c` (each now states its residual risk as the review found it; D2 says "not met") |

## Remediation matrix (second wave)

### 02 Infrastructure and capacity

| Requirement | Status |
|---|---|
| R1 benchmarks on a named clean commit, recording commit, tree state, load and filesystem | **fixed** in the harness (`experiments/bench_ops_v3.py` refuses a dirty tree and records all four); the runs: the third harness ran at `205b4e3` (clean tree, 12:54-13:53 UTC) and its 1,000-stream stall run at `ffa7838` (clean); each `meta.json` under `results/bench-ops/v3*/` records the commit, tree state, load average, GC settings and filesystem |
| R2 replace the headline with the highest rate sustained under the deployed configuration at 4:1 | the 40,000 requests/s figure is withdrawn everywhere (BENCHMARKS.md, CAPACITY.md, ARCHITECTURE.md, INTERVIEW_PREP.md); the sustained runs: every event applied at 1,000 and 1,250 requests/s for 13 minutes each; at 1,500 the per-stream bound refused 6.1% of events, as the bounds table predicts (BENCHMARKS.md, "Sustained ingest") |
| R3 open records only, or document the cap as λ x (90 s + duration); bound and export the deduplication map; `max_streams` within the memory ceiling | **documented** (the caps bound memory; CAPACITY.md gives the formula and the rates); deduplication map **bounded** (`engine.max_dedup_total`, 1,000,000; `test_the_deduplication_map_is_bounded_and_counted`) and exported (`sit_dedup_entries`); `max_streams` 10,000 to 2,000 |
| R4 `read_header` reads one line, `load_state` once without copying; memory formula | **fixed** (`test_the_mac_is_unchanged_and_the_header_is_read_as_one_line`: under 1 MB to read a 16 MB checkpoint's header; one payload copy on load; the MAC computed incrementally); backups stream in a worker thread instead of building in memory on the loop; the formula: measured by the `bytes` and `ckpt` parts: an open record 366 B in memory (107 pickled), a finished one 398 (123), a deduplication id 260 (50), a stream 63 KB pickled; at the bounds (1,000 streams after I40) about 714 MiB at a checkpoint, within the 1 GiB limit (CAPACITY.md, "Memory") |
| R5 disk budget, outputs rotation, volume sizing, time-to-full alert, Prometheus size retention | outputs **rotated** by size (`storage.outputs_max_bytes`, `outputs_keep`; `test_outputs_rotate_by_size_and_keep_the_newest`); the monitor exports its volume's free space and `StateVolumeFillingUp` projects it 12 hours ahead (promtool scenario 12); Prometheus retention 7 days **or 3 GB**; the budget: about 108 bytes per journaled event on disk; the per-file budget and the volume formula in CAPACITY.md ("Disk") |
| R6 remove "measured"/"Tested by" claims without records; drills 14, 15, C8 and a restore into a new volume; zone and cluster loss | DISASTER_RECOVERY.md rewritten with an evidence column and zone and cluster loss; drill 14 and 15 now kill the process (a forced pod deletion let the monitor shut down gracefully); `restore_drill.py` restores into a new volume and compares state; runs: drill 14 (17:14 UTC, pass), drill 15 (17:30, pass), C8 (19:10, pass: four failed checkpoints counted, the journal kept appending), the restore drills `fresh` (14:45) and `scheduled` (16:26), each record in `results/drills/` |
| R7 inference knee; first limit at 10x and 100x; gateway and export text; deployable sharding or drop it | export text **fixed** (by name, not traffic); gateway concurrency per replica **fixed**; sharding described as designed, not deployable, in ARCHITECTURE.md, INTERVIEW_PREP.md and RUNBOOKS.md; the knee (`scripts/ops/inference_knee.py`) and the 10x/100x section: measured (`results/operations/inference-knee/20261107T142347Z/`; a first run through the port-forward with keep-alive was set aside, I42): within 2 s up to about 0.5 request/s by the first failing step (realized 0.83), saturated by about 1.5; corrected after review 03 (M4), which found the record's 1.0 overstated; CAPACITY.md "Inference" and "What breaks first" filled from it |
| R8 COSTS.md: replica assumption, maximums, references | **fixed**: minimum and maximum replicas priced ($105 and $152 a month), the monitor and Prometheus requests raised to their limits on Autopilot, `deploy/terraform/gcp/README.md` written |
| Minor: `BackupStale` after 2 h for a 1 h RPO | **fixed**: 75 minutes (promtool scenario 11) |
| Minor: ranges, single-run comparison, missing saved queries, "908 MiB after" on two minutes of data | **fixed** in BENCHMARKS.md and CAPACITY.md |

### 04 Low-latency systems

| Requirement | Status |
|---|---|
| R1 commit, dirty flag and GC settings; refuse a dirty tree | **fixed** in the harness; runs: `205b4e3` and `ffa7838`, both clean; GC enabled with its thresholds recorded in `meta.json` |
| R2 withdraw 40,000 requests/s; open-loop sweep with the gateway's wire format, counting applied records | withdrawn; the sustained runs use the emitter's format and the monitor's own counters: sustained runs at 1,000, 1,250 and 1,500 requests/s, 13 minutes each, the emitter's wire format, counting the monitor's applied records (BENCHMARKS.md) |
| R3 the close against requests per stream, 32-character ids, steady-state deduplication, firing alerts | harness written (`close` part); 100 streams at 20, 200 and 1,000 requests per stream per window, 32-character ids, deduplication at steady state (up to 1,000,000 ids), five streams breaching with 20 alerts firing: 5.5 µs per finished request at 1,000 (BENCHMARKS.md, "Window close against requests per stream") |
| R4 event-loop lag and GC timing in the monitor, the gateway and the benchmarks | **fixed**: `sit_event_loop_lag_seconds`, `sit_gc_pause_seconds` and the gateway's equivalents; alerts `MonitorLoopStalled` and `GatewayLoopLag`; the sustained benchmark records them |
| R5 capacity before parsing, parse once, yield between inputs | **fixed**: a full queue answers 429 before the body is read (`test_ingest_is_refused_before_parsing_when_the_queue_is_full`), each batch is parsed once at intake and the parsed events are applied (replay parses the journal), and the consumer yields after every input (`test_the_consumer_yields_between_queued_inputs`) |
| R6 gateway benchmark with tracing on, a backend that is not CPU-bound, five interleaved repetitions, timestamp error | harness written (`gateway` part); six conditions (1, 16 and 64 concurrent requests, with and without CPU noise), five interleaved repetitions each, tracing on, a sleeping backend: timestamp error 0.1-0.2 ms at the median, at most 1.1 ms at the 99th percentile; the gateway added about 1 ms to the median TTFT at one request at a time (BENCHMARKS.md) |
| R7 CR-only SSE framing and the unparsed tail | **fixed** (`test_cr_only_events_are_timed_on_arrival_and_the_final_usage_counts`, `test_sse_splitter_handles_cr_only_and_split_crlf`) |
| R8 ranges, rotated order, drop the 10,000-stream claim, RSS before pickling, flag cProfile inflation | **fixed** in the harness and in BENCHMARKS.md |
| R9 corrections to DISASTER_RECOVERY, ARCHITECTURE, INTERVIEW_PREP and CAPACITY; benchmark outputs in the manifest | **fixed** (documents); manifest: the benchmark outputs (`results/bench-ops/**`, 45 files) are in `results/MANIFEST.sha256` |
| R10 the checkpoint MAC without concatenating the payload | **fixed** (same MAC, computed incrementally) |
| Minor: the gateway's connection pool (100) below `max_concurrency` (4,096) | **fixed**: no pool limit; the bulkheads are the only queue (`test_the_gateway_pool_does_not_cap_concurrency`) |

### 03 LLM inference serving

| Requirement | Status |
|---|---|
| R1 broken, erroring or timed-out streams are `failed`, and the client's stream ends with an error | **fixed** (`14f1cc8`): gateway and load generator; test V1 (I43) |
| R2 zero-token completions get their own outcome; alerts on output tokens per request and on the share with a first token; slo.yaml reconciled with SEMANTICS | **partly fixed** (`a20c771`): `EmptyCompletions` tickets when over 5% of a backend's completions carry no token (promtool scenario 14); such a completion still counts as `completed`; its own outcome, and slo.yaml's comment, open (I43) |
| R3 the first-token deadline covers the header wait from arrival; non-streaming requests get the total deadline; 504 when a deadline passes before any byte | **fixed** (`14f1cc8`); test V2 (I44) |
| R4 concurrency per backend bounded across replicas by the server's slots; queue timeout at most the TTFT objective; departed clients cancelled; `max_tokens` capped | **partly fixed** (`14f1cc8`, `5cb0300`): queue timeout 2 s, cap 512 in the gateway and llama.cpp, cancellation (test V4); concurrency across replicas open (I45) |
| R5 knee rerun on a clean tree, three repetitions per rate, realized rates, first-failure rule, a run through the gateway with the canary loaded; documents corrected | documents **corrected** (`8bfc5ec`: about 0.5 request/s); harness **fixed** (`8d0503d`); the rerun with repetitions **done** (`results/operations/inference-knee/20261107T193958Z/`, clean tree `c842b0f`, three repetitions per rate, realized rates, first-failure rule): 0.5 request/s nominal (realized 0.43-0.52) passed in all three repetitions, 0.75 (realized 0.75-0.83) failed in two of three (TTFT p95 2.41 and 2.18 s; 0.82 in the third), so the knee is 0.5 request/s; CAPACITY.md updated; the run through the gateway with the canary loaded: not done (I46) |
| R6 input tokens recorded; a TPOT SLI; e2e conditioned on output length | **open**, designed (I47) |
| R7 backend-only TTFT and gateway loop lag reported for every E1-like run | E1's arrival-to-start delay **reported** from its window outputs (I48); a backend-only TTFT column: open |
| R8 drill verdicts fail on SLO-bad events on untouched streams, and drill 3 on admitted-request TTFT | **open**; the error-rate drill's stable-stream TTFT after the rollback is recorded as I49 |
| Minor: slo.yaml's comment on completions without a first token; four p95 rules; first-token definitions of gateway and load generator; usage tokens; Prometheus and monitor disagree on non-streaming timeouts; no retry for a stale keep-alive connection; network-latency shows as queue time; RUNBOOKS "Verified by" before the records existed | **open**, listed in the report; the RUNBOOKS citations become true with the drill reruns |

## Remediation matrix (third wave)

### 12 Hiring committee (portfolio claims)

| Requirement | Status |
|---|---|
| R1 the repository link works or says it is private | **fixed** (`8c19510`): "private; access on request". Making it public is the owner's decision (final report, owner actions) |
| R2 no personal-action verbs for work the AI did; the manuscript bullet says the drafting was AI-assisted | **fixed** (`8c19510`): "directed", "set the requirements", "commissioned"; the AI agent's part stated in the entry's own paragraph; "first author (AI-assisted drafting, disclosed; not peer reviewed)" |
| R3 the contribution record covers the platform phase; "specified" credit traced or reattributed | **fixed** (`505b297`): CONTRIBUTION_RECORD section 4 lists the requirements the owner's directive set (the directive is not in the repository) and credits the review board's recommendations to the reviewers; the résumé claims only the requirements |
| R4 tests for the untested safety requirements; the stream in every audit record; the Role's boundary | **fixed** (`d454867`, `4be958e`): tests for preconditions (alert name, stream, severity, `noop`), read and write timeouts, failed reads and rollbacks, the affected service in every record, and the Role's grants; each fails when its property is removed (checked by mutating `Trigger.matches` and the `wait_for` bound); `kubectl auth can-i` on the cluster saved. The audit logs saved before `d454867` lack the stream |
| R5 a check for `--cache-ram`, or no "each fix has a test" | **fixed** (`3c1ed12`): the manifest check refuses a llama.cpp container without it; `tests/test_ci_manifests.py` |
| R6 the timestamp error's ranges and the stand-in backend | **fixed** (`8c19510`) |
| R7 "guided by profiling" only for the formatting fix | **fixed** (`8c19510`) |
| R8 the sandbox incident not called a production outage; no postmortem claimed | **fixed** (`a61da3c`) |
| R9 the older career files marked superseded and unlinked | **fixed** (`fca7263`) |
| R10 drill figures written from the records by one script, with a test | **fixed** (`8c19510`): `scripts/ops/portfolio_numbers.py`, `tests/test_portfolio_numbers.py`; the paper's drill macros come from `experiments/make_tables_v3.py` |
| R11 verification exercises for each claim, a bullet-to-check map, passes recorded as the candidate's own reviewed commits; week 3 fixed | **fixed** (`f6d4c9e`) |
| R12 the minor items | **fixed** in the same commits: process versus machine crash, first and third harness, E1 pre-specified with three triggers and a no-action arm, the knee's realized rates, the loop lag at 1,250 requests/s, GC metrics without alerts, 1,360 requests/s, the 908 MiB caveat, at most once, 260 bytes, the acknowledgement tails of the sustained runs, I27's cause as likely, I45's limit, the README's badge, operating period and attribution, the data-access caveat and the unchecked proof in the summary; the I51 note in DRILLS.md comes with its results section |
| Git author statistics over-attribute | **kept, disclosed**: the owner's directive required commits under his account with the AI's assistance disclosed; every commit carries the AI co-author trailer and CONTRIBUTION_RECORD says who did what |

## Disagreements

* **The breach label (06 R8, 07 item 2).** Both reviewers would compute the platform's window
  breach from the exact count of the SLO's slow requests, timeouts included. The integrator
  kept the paper's definition (the sketch's window p95 above the SLO) for the detector's
  labels, because the detector deployed in E1 is the paper's detector and its training data are
  exported in the paper's terms; changing the label in the platform alone would make the
  platform's detector differ from the one the paper evaluates. The cost the reviewers name is
  real and now stated in SEMANTICS.md: in overload, windows whose timeouts spend the budget can
  be labelled normal and raise the threshold. The reviewers' position stands as the better
  operational definition.
* **E1 as evidence (08 R9).** The reviewer sets out what a confirmatory closed-loop study would
  need (more arms, randomized blocks with a power calculation, 100 requests per window, 58
  calibration windows). E1 was registered as a small engineering pilot that shows the loop
  working and describes what each policy did; it cannot meet those requirements on one
  two-vCPU machine at under one request per second (0.8 after amendment 7), and it will be reported as a descriptive pilot
  with no claim of benefit, as the reviewer's R8 allows. The integrator agrees with the
  reviewer that E1 is not evidence that SIT helps.
* **What the in-flight bounds count (02 R3, 06 R5).** Both reviewers would count only open
  requests toward the in-flight bounds. The integrator kept counting every record held, open or
  finished and waiting up to 90 s for its window, because the bounds exist to cap the monitor's
  memory, and a finished record costs as much memory as an open one (BENCHMARKS.md, third harness:
  bytes per record); counting open records only would leave the finished ones unbounded at high
  rates. The cost the reviewers name stands: the bounds refuse at a request rate well below what
  "in flight" suggests, so CAPACITY.md now states that rate (about 1,360 requests/s at 4:1) and
  `MonitorAtCapacity` tickets when refusals start. Review 02 allowed this alternative.
* **Severity of 09's reject.** The reviewer's reject rested mainly on defects 1-3 (actions that
  could not hold, redeploys that reset them, a kill switch lost on restart). Those are fixed; the
  cloud path (defect 4) remains unexercised and is reported as validated only, never deployed.
  Whether that moves the verdict is for the final acceptance review, not the integrator.

## Final review matrix

Final acceptance review, 2026-11-07, internal AI review only (`docs/reviews/final/`). Each role
pair was one agent told to try to reject the work against five acceptance conditions. **There is
no unanimous approval:** of the twelve roles, one accepted (06), seven rejected in their latest
round, and four (01, 10, 11, 12) were never given a final acceptance review, because the session's
time ran out after drill batch D; roles 01 and 11 also never had their second-wave role review.

| Roles | Rounds | Latest verdict | Latest strongest objection | Remediated after it |
|---|---|---|---|---|
| 05 correctness | 3 | reject | an audit failure after an action's write abandoned the execution unpaged, and its key could run again | yes (`acd9c20`), not re-reviewed; the image deployed during batch D predates it |
| 06 streaming | 3 | **accept** | the one-interval sync bound rests on two tests and a reproduction, not on a crash on the cluster | - |
| 07 statistics | 2 | reject | decisions counted as windows in Section 7 | yes (`be72d7a`), not re-reviewed |
| 08 systems research | 2 | reject | C5 set aside before its rerun moved appendix F's counts; rerun claims without records | yes (`be72d7a`; C5 rerun passed in batch D; the C7 note corrected), not re-reviewed |
| 02 infrastructure | 1 | reject | the memory formula underestimates; the bounds may not fit 1 GiB | stated as open in CAPACITY.md (`5a1819e`); `BackupNeverSucceeded` added (`acd9c20`); bounds not lowered, no run at them |
| 09 Kubernetes and cloud | 1 | reject | nothing pages while the monitor is down (every receiver is its webhook), and the documents said otherwise | documents corrected (`5a1819e`); no independent receiver configured; the cloud rollback's bare `rollout undo` (I51 again) is not fixed |
| 03 serving | 1 | reject | runbook "Verified by" lines cited drills whose records show no such alert | lines regenerated from the records (`5a1819e`); gateway docstring corrected (`acd9c20`); the CAPACITY queue-wait and I45 wording, Compose settings: open |
| 04 low latency | 1 | reject | the 1 ms instrument error comes from a quiet host; the drills' gateway loop lags (29-1,028 ms, 147 ms in drill 1) are not reported beside it | not remediated (the drill matrix in DRILLS.md now shows each drill's gateway loop lag) |
| 01, 10, 11, 12 | 0 | not reviewed | - | - |

Open items from these reviews that were not fixed, besides those in the table: the engine's
catch-up after a long outage closes every missed window in one step (review 04); the sustained
runs' loop-lag samples over 1 s (review 04); the cloud overlay's memory values and the rollback
script (review 09); the resource table without a saved record (review 02); the Compose gateway's
older defaults (review 03); a hold whose reads all fail now fails, but nothing on the cluster has
exercised it.
