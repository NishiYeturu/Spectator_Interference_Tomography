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
| 02 | Infrastructure and capacity | 2 | pending | - |
| 03 | LLM inference serving | 2 | pending | - |
| 04 | Low-latency systems | 2 | pending | - |
| 05 | Correctness and simplicity | 1 | [05](05-correctness-simplicity.md) | accept with required changes |
| 06 | Streaming algorithms | 1 | [06](06-streaming-algorithms.md) | accept with required changes |
| 07 | Probability and statistics | 1 | [07](07-probability-statistics.md) | accept with required changes |
| 08 | Systems research (the paper) | 1 | [08](08-systems-research.md) | accept with required changes |
| 09 | Kubernetes architecture and cloud infrastructure | 1 | [09](09-kubernetes-architecture.md) | **reject** |
| 10 | Security and platform | 1 | [10](10-security-platform.md) | accept with required changes |
| 11 | Incident commander | 2 | pending (after the drills) | - |
| 12 | Hiring committee (portfolio claims) | 2 | pending (after the final report) | - |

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
| Minor: dead streams look healthy, retention relation unvalidated, action reports dropped on a full queue, failed checkpoint shipped in a backup, unflushed outputs file, journal append not fail-stop, unbounded incident and controller state | partial: incident state bounded (`de44471`); the rest open |

### 06 Streaming algorithms

| Requirement | Status |
|---|---|
| R1 clock from wall time before ingesting | **fixed** `c7ec2a9` (`test_a_new_state_starts_its_clock_from_wall_time`) |
| R2 `advance` never fails the service; gap record and alert | partial: the service catches up in accepted steps and replay skips failures (`c7ec2a9`); no gap record or alert yet |
| R3 export every status; alerts on drops and a stale watermark | **fixed**: exported and `TelemetryDropped` (`c041b34`); `WatermarkStalled` pages when the event-time clock falls 5 minutes behind (promtool scenario 10) |
| R4 hold the watermark after recovery for buffered telemetry | **fixed** `c7ec2a9` (`server.startup_grace`; `test_startup_grace_keeps_outage_windows_open_for_buffered_telemetry`) |
| R5 in-flight cap only for open records; global record budget | partial `de44471`: a global budget of in-flight records over all streams; the per-stream cap still counts finished records until their window closes |
| R6 bound the queue in events and bytes; ticks never dropped | **fixed** `346656e`: `server.queue_events` (200,000) bounds queued events besides batches (each batch is bounded in records and bytes); a tick that finds the queue full is applied right after the current input; `WatermarkStalled` pages if the clock still stalls |
| R7 indexed inhibition, incremental window close, pickling outside the event loop | open (the pauses are measured in BENCHMARKS.md: 2.3 s and 4.9 s at 10,000 streams) |
| R8 exact breach count, or document the lower-rank rule | **documented** `192c2b4`; the label stays the paper's sketch-based p95 (disagreement below) |
| R9 censoring of timeouts and cancellations in the TTFT statistics | documented as a limitation (same section); open |
| R10 gateway: monotonic intervals, first-token deadline, CR/LF SSE parsing, `usage` token counts | **fixed** `a348b12` (`test_gateway_parses_crlf_reasoning_usage_and_enforces_the_first_token_deadline`): times are the arrival's wall time plus monotonic elapsed time; keep-alive chunks no longer extend the first-token deadline; CRLF, CR and LF framing parsed linearly; reasoning and tool-call deltas count as output; `usage.completion_tokens` used when reported. SEMANTICS now says the first token is timed on receipt from the model server |
| R11 BENCHMARKS.md with results, commit and a request-rate sweep | partial `6b54ca3` (no request-rate sweep) |
| Minor: emitter eviction discarding unsent records, unpruned and uncapped per-stream service state, sketch re-sorting, unvalidated `sketch_eps`, per-replica bulkheads | partial: the emitter takes a batch out while it is in flight and puts a failed one back, dropping its oldest records if the buffer filled (`a348b12`, `test_emitter_never_mistakes_newer_records_for_the_batch_in_flight`); service state pruned and capped (`de44471`); the rest open |

### 07 Probability and statistics

| Requirement | Status |
|---|---|
| 1 per-run bounds in the abstract and Section 7; the 5%-matched FreeInference result | **fixed** in v0.3 (`9b7c7a2`, `paper/v3/REVISION.md`); v0.2 unchanged |
| 2 platform breach semantics | **documented** `192c2b4` |
| 3 one-year trace with missing TTFT imputed as slow | open: post hoc sensitivity analysis |
| 4 Figure 1's bootstrap intervals | **fixed** in v0.3: caption and discussion flag the under-coverage |
| 5 start condition stated with NaN and infinite scores; tests | open |
| 6 GUARANTEE.md and the `tracking_bound` docstring at v2 | open |
| 7 the young-series model in `burn_detection_times.py` | open |
| 8 TailLatencyBreach false-positive table | **fixed**: ALERTS.md, from `experiments/tail_breach_false_positives.py` (exact binomial; `results/alerts/`) |

### 08 Systems research

| Requirement | Status |
|---|---|
| R1-R5 rescope the abstract, introduction and conclusion; dependence; missing-data sensitivity; tracking against a re-fit baseline; below-chance recall | partial in v0.3 (`9b7c7a2`): R1 and R5 (the exclusion no longer leads; chance level stated), R2's claim corrected (the one-year trace is outside the coverage simulation), no recommendation over re-fitting; the missing-data analysis (R3) and the re-fit comparison (R4) are open |
| R6 claims tracing extended to v2 and P4 | open |
| R7 reopen I1; stop citing absent files | **fixed** (I1 reopened in AUDIT_V3; BENCHMARKS.md written) / partial (DRILLS.md follows the drills) |
| R8 what the paper may claim from the platform | accepted as the rule for the revision |
| R9 what E1 must have to count as evidence | partial **disagree** (below) |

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
* **Severity of 09's reject.** The reviewer's reject rested mainly on defects 1-3 (actions that
  could not hold, redeploys that reset them, a kill switch lost on restart). Those are fixed; the
  cloud path (defect 4) remains unexercised and is reported as validated only, never deployed.
  Whether that moves the verdict is for the final acceptance review, not the integrator.

## Final review matrix

Completed after the second wave and the final acceptance review.
