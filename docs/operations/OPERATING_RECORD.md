# Operating record

What actually ran, when, and what happened. Every entry comes from the platform's own records
(the monitor's incident timelines and audit log, Prometheus series, service logs, drill
timelines) saved under `results/operations/` and `results/drills/`; times are UTC. The traffic
in every run below is **synthetic** (the platform's load generator), the environments are the
author's own sandboxes on one 2-vCPU machine, and nothing here is customer traffic or a
production outage. Injected faults are labelled as such.

This record is short because the operating history is short. It does not claim uptime it
did not observe.

## Run 1: Docker Compose stack with a real CPU-served model, 2026-11-07 03:40-04:08

Environment: `deploy/compose` (monitor, gateway, two llama.cpp servers running
SmolLM2-360M-Instruct Q8 on one CPU each, Prometheus, Alertmanager, Grafana), image `sit:dev`
built from this repository. Load: `sit loadgen`, Poisson, 0.5 requests/s, 24 output tokens.
Evidence: `results/operations/compose-2026-11-07/` (incident timelines, audit log,
Prometheus series of the run, monitor status, logs); dashboards captured from this run in
`docs/platform/screenshots/compose/`.

| Time | Event | Source |
|---|---|---|
| 03:44 | stack started; first streamed completion through the gateway ("Paris") | shell, gateway |
| 03:45 | load started | loadgen |
| 03:47 | **finding 1:** `TelemetryLoss` fired on `chat/stable` (20.8% of finished requests "without TTFT"). Cause: the load generator's prompt (`"yyy..."`) made the model stop at once; zero-token completions have no first token and were wrongly counted as missing telemetry. Fixed in the engine (no TTFT applies to a zero-token completion) and the load generator (ordinary prompts); regression test added | monitor alerts, `/v1/streams`, Prometheus |
| 03:47 | INC-00001 opened on `chat/stable` (TTFT burn, ticket) from start-up slowness while the alert windows were young | incident timeline |
| 03:51 | monitor and gateway restarted with the fixes; the monitor recovered from its final checkpoint (journal sequence 286, nothing to replay, 6 ms) | monitor log |
| **03:52:48** | **injected fault:** the canary server throttled to 0.05 CPU (`docker update --cpus`) | shell |
| 03:54:30 | INC-00002 opened on `chat/canary`: TTFT and latency burn (tickets), then availability burn (page, 6 h / 30 min rule) | incident timeline |
| 03:54:30 | `rollback-canary` evaluated in **dry_run**: "would set routing weights to canary 0, stable 4" (nothing changed) | audit log record 1 |
| 03:55 | **finding 2:** the stable version degraded too (8 of 17 requests in one window shed with HTTP 429; TTFT p95 over 8 s): the canary's slow requests held every slot of the gateway's single shared admission limit. INC-00001 was raised to a page | `/v1/streams`, incidents |
| 04:03 | INC-00001 escalated (page not acknowledged within 15 minutes; nobody was on call) | incident timeline |
| **04:03:49** | fault removed (canary back to 1 CPU) | shell |
| 04:08 | stack stopped; evidence exported | shell |

Totals at the end: 3,288 lifecycle events applied, none duplicate, late, out of order or
refused; 24 windows closed since the last restart; 2 incidents; 1 audited action (dry run).

What changed because of it: finding 1 above; finding 2 led to per-backend admission limits
(bulkheads) in the gateway, with a test that a slow backend can no longer starve another
(`tests/test_ops_service.py::test_bulkheads_keep_a_slow_backend_from_starving_another`).

What it did not show: the SIT detector (none was configured in this run), automatic
mitigation (dry run only), and anything about multi-day behaviour.

## Run 2: the local kind cluster, 2026-11-07 from 04:18

Environment: one kind node (Kubernetes 1.33) in the sandbox, the kind overlay of `deploy/k8s`
with kube-router enforcing NetworkPolicies, the same llama.cpp servers (SmolLM2-360M Q8, one CPU
each), Prometheus, Alertmanager, Grafana, the OpenTelemetry Collector, scheduled health checks
and hourly backups; synthetic load from `deploy/k8s/testing/loadgen.yaml` (0.5 requests/s, 4:1
stable to canary). Evidence: `results/operations/kind-2026-11-07/2026-11-07T0415-run2/`
(Prometheus alert history, request outcomes per minute, restarts, all 17 incidents, the 27-record
action audit log) and `.../2026-11-07T0540-oom-llm-stable/` (kernel OOM-kill lines, events);
drill records in `results/drills/` and `results/drills/superseded/`. Times UTC; alert times are
Prometheus's first and last firing samples (15 s resolution).

| Time | Event | Source |
|---|---|---|
| 04:18:53 | platform deployed (`scripts/local/kind-up.sh`) | object creation times |
| 04:20:30-04:29:15 | **finding:** `PodCrashLooping` on both gateways: they could not read their mounted secrets (no `fsGroup`); fixed in `de82524` (I5) | Prometheus alerts |
| 04:39:30-04:47:45 | **`MonitorDown` (page):** after a rebuild the monitor pod could not pull its image for ten minutes (the StatefulSet deletes the old pod first; review 09 defect 7); incidents could not open while the monitor was down; Prometheus paged. Content-tagged images since `def2401` | Prometheus alerts |
| 04:48-04:59 | drill 4 (error rate on the canary), run 1: the action ran in `dry_run` because a reload did not reload the action policy (I9); superseded | `results/drills/superseded/error-rate-run1` |
| 05:00:30-05:06:45 | `ContainerMemoryNearLimit` on `llm-stable` (I11) | Prometheus alerts |
| about 05:02 | **the sandbox container restarted** (kernel boot 05:02:39) during drill 1 run 1; the kind node restarted with it and the drill's fault and authorization were left in place | `range.json` (node boot time) |
| 05:06:02-05:07:07 | **unintended real action:** the monitor reloaded the interrupted drill's three-hour authorization and `rollback-canary` scaled the canary to 0 for an incident the restart caused; verification failed and the controller put one replica back (audit 2-4). Cause of the failed verification found later: I25. Authorizations now expire with their drill (I10) | audit log |
| 05:07:30-05:12:15 | `BackendEjected` (both backends), `ServiceUnavailable` and availability pages on `chat/stable`, `PodCrashLooping` on both gateways (1 s liveness timeouts on the recovering node; fixed in `733cf5d`) | Prometheus alerts |
| 05:11-05:28 | drill 4 run 2 (action blocked by the cooldown of the 05:06 change) and drill 1 run 3 (stopped by hand); superseded | audit 5-11 |
| 05:26:30-05:35:15 | `ContainerMemoryNearLimit` on `llm-stable`, then at **05:30:48 the kernel OOM-killed `llama-server`** (anon RSS 1.57 GB at the pod's limit) | kernel log, Prometheus |
| 05:33-05:59 | drill 4 run 4: `rollback-canary` applied at 05:51:02 and undone at 05:52:05 (I25); the record was lost when the harness crashed (I26) | audit 12-17 |
| 05:47:00-05:51:15 | `ContainerMemoryNearLimit` again, then the **second OOM kill at 05:51:08**; the stable stream kept answering (no errors in that minute; the gateway's queue absorbed the restart) | kernel log, requests per minute |
| 06:03, 06:06 | redeployed with `--cache-ram 128` (I11) and the scale-executor fix (I25) | `kind-up` |
| 06:09:24-06:10:34, 06:11:55-06:16:54 | **cluster paused** (`docker pause`) for the benchmarks; nothing was monitored. Afterwards the availability page on `chat/stable` that the restarts and pauses left kept drill 1 from reaching a steady state | benchmark log |
| 06:20, 06:25 | **two scheduled health checks failed** ("connection refused" from a new pod to the monitor's Service) while the monitor was ready and scraped throughout; the 06:30 check passed. Most likely the NetworkPolicy controller had not yet admitted the new pods after the pause (its heartbeat was missed at 06:16:54); not confirmed | job logs, Prometheus |
| 06:21:55 | **the first mitigation that held:** `rollback-canary` (enforce, under drill 1's authorization) scaled the canary to 0 and verified it (audit 22-24), but the authorization should not have covered that action; drill 1 was stopped and drills now authorize only the actions they test | audit log |
| 06:32 | redeployed with the first review wave's fixes (`c7ec2a9` onward); the monitor recovered from its checkpoint (sequence 13836, nothing to replay, 0.19 s) | monitor log |
| 06:35-06:47 | drill 1, second attempt, stopped before its fault for the load change of E1's amendment 6 (`results/drills/superseded/cpu-saturation-0635/`) | samples |
| 06:40 | **a third scheduled health check failed** the same way ("connection refused" to `monitor:8080`), as had the first pod of the 06:17 backup job (the job's retry succeeded). kube-state-metrics reported the monitor ready and Prometheus scraped it throughout (the only gap was the 06:32 redeploy). Each job pod made one attempt; the probe and the backup now retry a refused connection twice (`4c9c390`). Cause still unconfirmed | job logs, Prometheus |
| 06:48:00 | the load generator's container restarted after the operator ran a command in it with `kubectl exec` | restart count |
| 06:51 | redeployed (commit `734586a`, image `sit:eb67c9d8d35b`) with a first token for every request (`--ignore-eos`) | `kind-up` |
| 06:52:48-07:02:51 | drill 1 (CPU saturation, K = 2), the pilot of experiment E1: the stable stream's window p95 TTFT stayed at or below 1.77 s, about four requests took over 2 s, no alert fired and no incident opened, so the drill's machine verdict is "fail" (its expected alerts did not fire); the fault was too weak to breach the SLO | `results/drills/superseded/cpu-saturation-0652-k2/` (at `results/drills/cpu-saturation/` until drill 1 was rerun after E1) |
| 07:07 | kube-state-metrics redeployed to export ReplicaSets (failed rollouts for the ownership report) | `kind-up` |
| 07:07:47-07:17:52 | E1's fault-only check at K = 4: at most 1.67 s, no breach | `results/experiments/e1/check-k4.json` |
| 07:22 | the load generator's rate raised from 0.5 to 0.8 requests per second (E1 amendment 7) | `deploy/k8s/testing/loadgen.yaml` |
| 07:22:44-07:32:49 | E1's check repeated at 0.8 requests per second: two windows above 2 s (3.29 s, 2.08 s), nine bad requests | `check-k4-rate0.8.json` |
| 07:39:32-08:04:47 | E1 training episode T1 (no action; fault at K = 4 for 10 minutes, then a quiet period); host load average up to 8.5 during the fault | `results/experiments/e1/episodes.jsonl` |
| 08:05:07-08:30:22 | E1 training episode T2, the same | same |
| 08:32:55-08:58:09 | E1 training episode T3, the same as T1 and T2 (host load average up to 6.9) | same |
| 08:58-09:05 | the detector, fitted on T1-T3, deployed to a monitor started from an empty state (the state before it was backed up and exported first); the backup step needed a second attempt (PROTOCOL_E1 deviation 1: a new job pod's first connection was refused, I27) | `results/experiments/e1/`, `results/operations/kind-2026-11-07/before-e1-reset/` |
| 09:06:59-09:32:41 | E1 evaluation episode B1-A2 (the SIT early warning alone as the trigger): fault 09:06:59-09:17:02, no mitigation was triggered; host load average up to 8.7 | `episodes.jsonl` |
| 09:33:13-09:58:26 | E1 evaluation episode B1-A0 (no action): fault 09:33:13-09:43:13; host load up to 7.2 | same |
| 10:00:17-10:00:36 | a start of B1-A1 stopped during its steady-state check, before any fault (PROTOCOL_E1 deviation 2) | `e1-eval-2.log`, PROTOCOL_E1.md |
| 10:01:33-10:27:37 | E1 episode B1-A1 (conventional alerts as the trigger): fault 10:01:33-10:11:33, no mitigation; host load up to 7.1 | `episodes.jsonl` |
| 10:28:22-10:53:48 | E1 episode B1-A3 (either trigger): fault 10:28:22-10:38:30, no mitigation; host load up to 7.6 | same |
| 10:57:42-11:22:56 | E1 episode B2-A0 (no action): fault 10:57:42-11:07:44; host load up to 9.1 | same |
| 11:24:31-11:50:34 | E1 episode B2-A3 (either trigger): fault 11:24:31-11:34:39, no mitigation; host load up to 6.7 | same |
| 11:51:25-12:16:42 | E1 episode B2-A2 (SIT only): fault 11:51:25-12:01:30, no mitigation; host load up to 7.2 | same |
| 12:18:01-12:44:04 | E1 episode B2-A1 (conventional alerts), the last: fault 12:18:01-12:28:12, no mitigation; host load up to 7.0 | same |
| 12:44 | E1 analysed (`e1.py analyze`): no trigger acted in any of the eight episodes; the conventional alerts fired three times, each in an arm they do not trigger (PROTOCOL_E1.md, Outcome). The monitor's own work over the whole of E1: tick p99 2.3 ms, checkpoint p99 50 ms, nothing over 1 s | `results/experiments/e1/report.md`, `results/operations/e1-monitor-timings.json` |
| 12:45 | the work done during E1 (worktree branch `wip/during-e1`, reviews 02 and 04 and their remediation) merged into this branch; the deployed images are still the pre-merge build | git history |
| 12:48:37 | the load generator scaled to 0 (no experiment running; the test suite and then the benchmarks need the CPU) | `kubectl scale` |
| 12:54:12 | the whole cluster paused (`docker pause`) for the third benchmark harness, which needs the host's two vCPUs to itself; the platform records nothing while paused | `docker pause sit-control-plane` |
| (during E1) 09:55, 11:20, 11:50 | three scheduled health checks failed ("connection refused" from the new job pod to `monitor:8080`), and at 10:17 the hourly backup failed in both of its pods the same way; the 11:17 and 12:17 backups succeeded. Found after E1, from the jobs' logs. The running image (`sit:eb67c9d8d35b`, built 06:50) predates the jobs' retry of a refused connection (I27, committed 07:44), which E1's rule of no changes during the experiment kept out; each failed pod ran for one second and tried once | `kubectl logs` of the failed pods |
| 13:53-14:04 | the third harness's stall test rerun at 1,000 streams (cluster still paused): every stall under 1 s, so `engine.max_streams` lowered to 1,000 (I40) | `results/bench-ops/v3-stall-1000/` |
| 14:13:41 | cluster unpaused; then the image rebuilt from `2e95580` and redeployed with the kind-e1 overlay (revision 2026-11-07.4-e1) | `docker unpause`, `scripts/local/kind-up.sh` |
| 14:15-14:18 | the inference knee started (`scripts/ops/inference_knee.py`; it scales the load generator to 0 and back); the 14:17 hourly backup ran on the new image (1.3 MB, checkpoint and journal at sequence 39,903); the previous image `sit:eb67c9d8d35b`, used by no pod, removed from the node and from docker to free disk (2.1 GB were left) | job log, `crictl rmi` of that one image |
| 14:22 | the knee stopped after two rates: 2 of 37 requests at 0.25 requests/s and 15 of 67 at 0.5 failed with no response (`ServerDisconnectedError`) while the others' TTFT p95 was under 0.4 s; the load generator had reused keep-alive connections through `kubectl port-forward`. The record is kept as superseded; `sit loadgen` gained `--no-keepalive` (I42) and the knee was started again at 14:28 with one connection per request | `results/operations/inference-knee/superseded/` |
| 14:23-14:43 | the knee measured with one connection per request: TTFT p95 0.28 and 0.27 s at 0.25 and 0.5 requests/s, 2.10 and 1.87 s at 0.75 and 1, 14.1 s at 1.5 and 41.3 s at 2 (stopped after two rates over); no failed request; the load generator restored to one replica | `results/operations/inference-knee/20261107T142347Z/` |
| 14:43:45 | the monitor's records saved, then the restore drill in `scheduled` mode started (the 14:17 hourly backup, traffic running) | `results/operations/kind-2026-11-07/before-restore-scheduled/`, `results/drills/restore-scheduled/` |
| 14:44:02-14:44:19 | scheduled restore: the 14:17 backup restored into a new volume, the monitor ready 17.2 s after the loss, 27 minutes (1,890 journal records) of input lost as an hourly backup allows, audit chain verified; the harness's status read came too early and one check had no data, so the record is set aside and the drill repeated later | `results/drills/superseded/restore-scheduled-1443/` |
| 14:45-14:49 | records saved again, then the restore drill in `fresh` mode: load stopped, a backup bracketed between two window closes, the volume lost and restored; ready 15.1 s after the loss; every compared field of the state equal to the backed-up state (windows closed, counts, incidents, held records, deduplication ids, streams), audit chain verified; the load generator restored | `results/drills/restore-fresh/record.json`, `results/operations/kind-2026-11-07/before-restore-fresh/` |
| 14:49-16:25 | drill batch A on the image built from `2e95580`: error rate, CPU saturation (E1's fault), memory exhaustion (its first attempt at 15:18 stopped at the injection, which the API server refused, and was rerun at 15:19 after the fix), queue overload, slow model load, network latency, crash loop, missing telemetry, partial outage, incorrect SLO configuration | `results/drills/`, DRILLS.md |
| 16:26-16:27 | records saved, then the scheduled restore drill again: the 16:17 hourly backup restored into a new volume, ready 15.5 s after the loss, 9.8 minutes (1,747 journal records) of input lost, every check passed | `results/drills/restore-scheduled/record.json` |
| 16:31-16:49 | drill 12's finding fixed (I50: every rated counter series exists at zero from start-up); the CI jobs run locally (CI_LOCAL_RUN run 3: 645 tests passed after two outdated tests were updated; gitleaks flagged the saved audit logs' idempotency keys, an allowlist gap, fixed); `f06a3f1` pushed | git history, CI_LOCAL_RUN.md |
| 16:50:25-16:50:44 | image rebuilt from `f06a3f1` (`sit:1afef7aab1f9`) and the kind-e1 overlay applied: the gateway, the monitor (restarted from its volume), Prometheus and llm-stable rolled; the gateway now waits at most 2 s for admission and caps output at 512 tokens, the model servers too (`-n 512`). The apply then stopped on five conflicting fields of llm-canary | `scripts/local/kind-up.sh` |
| 16:51-16:53 | the conflicts traced to the drill harness: at 15:18 drill 2's recovery undid a rollout the API server had refused, which put the canary on its 06:02 template (1 s probe timeouts, no pre-stop drain) until now (I51). The harness fixed; the fields checked and taken over (`KIND_FORCE=1`) at 16:53:42; llm-canary on the committed template at 16:53:53. The rated series checked on the live pods: present at zero | ReplicaSet history, AUDIT_V3 I51 |
| 16:55-17:02 | drill 3 run again (the I50 fix deployed): its burst Job's pods were refused by the namespace's restricted Pod Security admission, as at 15:28; found from the Job's events and fixed in the harness (I52); the record superseded | `results/drills/superseded/queue-overload-1655/` |
| 17:02-17:06 | drill 12 run again on the fixed image: `ConfigReloadFailed` fired 36 s after the bad reload (pass) | `results/drills/bad-slo-config/` |
| 17:04:50-17:12:58 | an analysis job (the one-year trace's missing-TTFT sensitivity run, at the lowest CPU priority) ran on the host during drill 12's observation and drill 14. It was not harmless: the monitor's event-loop lag reached 1.43 s, the gateway's 0.47 s (from about 0.1 s before it started) and the 1-minute TTFT p95 5.1 s; drill 12's record carries these lags (`instrument_delay_s`). Drill 14's steady-state check held its fault until 17:14:51, after the job had ended, so its fault ran on a quiet host. Nothing else ran alongside the later drills | the drill samples' `*_loop_lag_max_s` |
| 17:14:51 | drill 14: the monitor's process killed from the node; ready again within one 6 s sample, its recovery replayed 162 journal records in 0.50 s with none failed (pass) | `results/drills/monitor-crash/` (with the recovery gauges read afterwards) |
| 17:20:29-17:25:31 | drill C4 (the controller denied the Kubernetes API): the canary's error alert fired at 17:23:53 but the incident opened at 17:27:43, after the fault, so the controller only recorded a dry run; traced to a silence left by an earlier drill and Alertmanager's 5-minute group interval (I53); the record superseded, the group interval set to 1 minute (revision 2026-11-07.5, applied before the rerun) | `results/drills/superseded/api-unavailable-1720/` |
| 17:30:04 | drill 15: the newest checkpoint corrupted and the process killed; recovery rejected it (MAC check), fell back to the previous checkpoint and replayed 228 journal records in 0.55 s, none failed (pass) | `results/drills/checkpoint-corruption/` (with the monitor's recovery log lines) |
| 17:35:08-17:39:13 | drill C1: Prometheus scaled to 0 for four minutes; serving and the monitor's own evaluation carried on, Prometheus's alerts returned within 13 s of its restart; nothing outside the cluster noticed the silent Watchdog, because no external dead man's switch is configured (pass) | `results/drills/loss-of-prometheus/` |
| 17:43:25-17:46:30 | drill C2: the OpenTelemetry Collector scaled to 0; no effect on serving, metrics or alerts (pass) | `results/drills/loss-of-collector/` |
| 17:50:31-17:53:36 | drill C3: the canary's gateway stamped its events 300 s ahead and the monitor refused 180 of them as future; no alert fired within the drill (I54); the record superseded and a `TelemetryFromTheFuture` ticket added | `results/drills/superseded/clock-skew-1750/` |
| 17:57-17:59 | the one-year trace's missing-TTFT sensitivity analysed (no drill running) | `results/production/chutes/test-missing-deadline/` |
| 18:00:41-18:01:51 | image rebuilt from `cb77455` (`sit:c9797d04e8c4`: the affected stream in every audit record, the clock-skew rule) and the kind-e1 overlay applied with configuration revision 2026-11-07.5-e1 (Alertmanager group interval 1 minute); gateway, monitor, Prometheus, Alertmanager and the load generator rolled; no apply conflicts. Batch C of the drills runs on this | `scripts/local/kind-up.sh` |
| 18:03:20-18:07:21 | drill 11 (gateway image missing): the new pod stayed Pending and the old pods served; `DeploymentRolloutStuck` could not fire within the 240 s fault (120 s deadline plus its 2 minutes); the rollout undone to the recorded revision. Record superseded; the drill lengthened to six minutes and run again later | `results/drills/superseded/failed-deployment-1803/` |
| 18:11:50-18:16:50 | drill C5 (a second actor fights `rollback-canary`): the incident opened 43 s after the alert (group interval 1 minute); the action was verified 0.54 s after its write, before the fight, and the drift detector raised `MitigationReverted` 16 s later (fail; I55) | `results/drills/superseded/fighting-controller-1811/` (set aside at 19:37 for its rerun) |
| 18:22:49-18:27:49 | drill 13 (a 50 ms TTFT threshold on every stream): eight burn-rate alerts across both streams, one new page incident (pass) | `results/drills/alert-storm/` |
| 18:32:30-18:41:33 | drill 16 (oscillating load): the wave Job's pod admitted and running; the stable autoscaler went to 2 replicas within a minute and kept them through the troughs (pass); admission shed 617 requests | `results/drills/autoscaling-instability/` |
| 18:48:08-19:06:21 | drill C7 (a NetworkPolicy between the gateways and the monitor): the platform did not settle for the full 15-minute steady-state wait after drill 16 (the fault started without it); during the 3-minute fault the gateways kept delivering on their established connection, so nothing was partitioned except new connections (the 19:05 backup job failed); no expected alert (fail; I60). The record shows uncommitted changes: the research corrections committed 90 s later as `6dd2753` (paper, documents and table generators; no harness or platform file) | `results/drills/superseded/network-partition-1903/` |
| 19:10:52-19:14:52 | drill C8 (checkpoint directory read-only): 4 checkpoints failed and were counted, the journal kept appending, checkpoints resumed afterwards; no alert, as expected (pass) | `results/drills/storage-interruption/` (`checkpoint-metrics.json`) |
| 19:18:24 | drill C6 stopped at its set-up: the monitor (`cb77455`) refused the action policy the harness pushed, which since `93b75e3` carries `verify_hold`, unknown to that image; the ConfigMap was left holding the drill's enforce policy and the batch ended, so C6, 3, C4 and C3 did not run (I59) | batch log; `results/drills/superseded/controller-restart-1918/` |
| 19:23-19:25 | the committed dry-run action policy as at `cb77455` put back into the ConfigMap by hand; the monitor reloaded it (`rollback-canary`, `pause-batch-tier`: `dry_run`; revision 2026-11-07.5-e1) | `kubectl`, `/v1/status` |
| 19:20-19:38 | the one-year trace's labels-only variant and its guarantee study (CPU only; no drill running) | `results/production/chutes/test-missing-labels/`, `results/production/guarantee-chutes/` |
| 19:37:20-19:38:00 | image rebuilt from `a97f9c8` (`sit:599147685f0a`: the verification hold, I55; the fail-stop audit log, a journal that fails visibly and the one-interval sync, I57 and I58; `StateWriteFailed`) | `docker build` |
| 19:38:11-19:39:12 | the kind-e1 overlay applied with configuration revision 2026-11-07.6-e1 (`verify_hold: 15s`). The first apply stopped at two fields drills had changed: the gateway's image, set back by drill 11's restore to `sit:c9797d04e8c4`, and the `monitor-ingress` policy, re-applied by C7's recovery with the committed content; both checked and taken over (`KIND_FORCE=1`). The monitor recovered from its checkpoint (sequence 91470, nothing to replay, 0.89 s); Prometheus kept its history on its volume | `scripts/local/kind-up.sh`, monitor log |
| 19:39:58-20:08:27 | the inference knee measured again, three repetitions per rate (the in-cluster load generator scaled to 0 and restored to 1; nothing else running except a build-cache prune of a few seconds at about 19:47, during the 0.25 rate's second repetition): 0.5 request/s by the first failing rate | `results/operations/inference-knee/20261107T193958Z/` |
| 20:08:56 | drill batch D started at `54d8391` on the final image (drills 11, C5, C6, C4, 3, C3, C7). Its reset step's reload answered "remote end closed connection" (the harness's port-forward to the restarted monitor); the monitor kept the committed configuration it had loaded at the redeploy (revision 2026-11-07.6-e1, both actions `dry_run`, checked at 20:10) | batch log, `kubectl exec` |
| 20:08:59-22:09 | batch D: drill 11 (pass), C5 (pass: the hold caught the second actor and the action rolled back), C6 and C4 (fail: no page incident opened, I63), 3 (fail: no recovery within the observation), C3 (fail: Prometheus not answering the harness from its start); the batch was stopped by the session's two-hour limit before C7, which never ran | `results/drills/`, DRILLS.md |
| 22:12 | the cluster's records stop: the last Prometheus sample of every series (the gateway's requests, `up`) is at 22:11:57; the sandbox stopped there | Prometheus |
| about 00:23 (2026-11-08) | the sandbox restarted; the kind node came back when the container runtime was started again by hand at 00:26, and its pods restarted by themselves (the load generator with them); no drill, deployment or configuration change after that | `uptime`, `docker ps`, `kubectl get pods` |
| 00:44 (2026-11-08) | ownership report generated from the cluster's records for 04:18-22:11 (read only: Prometheus queries, the monitor's API, Kubernetes objects), and the first reliability review written from it | `docs/operations/OWNERSHIP_REPORT.md`, `results/operations/ownership/2026-11-07T2211Z.json`, `docs/operations/reviews/2026-11-07.md` |

What this run showed, beyond the fixes listed: the alerting caught every injected and
unplanned failure that reached a monitored signal (crash loops, the monitor outage, the
memory growth before both OOM kills), but no automatic mitigation held until 06:21, and every
early drill was confounded by the one before it or by the environment. Those are the reasons
for the harness changes recorded with the drills.
