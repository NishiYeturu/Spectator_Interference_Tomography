# Runbooks

One entry per alert; every alert's `runbook_url` points here. Commands assume the local cluster
(`kubectl --context kind-sit -n sit`, abbreviated `k`) with the platform's ports forwarded by
`scripts/local/kind-forward.sh` (gateway `:18000`, monitor `:18080`, Prometheus `:19090`,
Alertmanager `:19093`, Grafana `:13000`) and the operator token in `$OPTOK`
(`deploy/k8s/overlays/kind/.secrets/operator-token`). On GKE, replace the context; nothing else
changes.

```bash
alias k='kubectl --context kind-sit -n sit'
OPTOK=deploy/k8s/overlays/kind/.secrets/operator-token
sit status --url http://127.0.0.1:18080 --token-file $OPTOK      # streams, alerts, actions
sit incidents list --url http://127.0.0.1:18080 --token-file $OPTOK
```

General rules: acknowledge a page first (`sit incidents ack INC-xxxxx`), so the escalation timer
stops and the timeline shows who is on it; write what you do into the incident
(`sit incidents note INC-xxxxx "..."`); prefer reversible steps; never restart a model server
only because latency is high (it drops every in-flight request and adds a cold start); resolve the
incident only when the SLIs have been healthy for a few windows, and classify it
(`true_positive`, `false_positive`, `drill`, `unclear`).

"Verified by" names the drill whose record shows the procedure working
([DRILLS.md](DRILLS.md)).

## AvailabilityBurnRate

**Meaning.** Failed requests (server errors, timeouts, admission rejections) are spending the
availability budget faster than the rule's factor (14.4x or 6x for pages, 3x or 1x for tickets).
Client errors and cancellations are excluded.
**Check.** Which stream and backend (labels)? Outcomes in the last 10 minutes:
`sum by (backend, outcome) (increase(sit_gateway_requests_total[10m]))`. Rejections point at
admission (see QueueBuildup); errors at a backend (its logs: `k logs deploy/llm-canary`);
timeouts at a slow or stuck backend.
**Mitigate.** If one backend is responsible and it is the canary: roll it back
(`k scale deploy/llm-canary --replicas=0`; this is what `rollback-canary` does), the gateway
ejects it within two health intervals. If the stable version fails: check recent changes
(`k rollout history deploy/llm-stable`) and undo the last one (`k rollout undo
deploy/llm-stable`). If capacity: see QueueBuildup.
**Verified by:** Fired in drills 4 (elevated error rate on the canary), 3 (inference queue overload), C4 (kubernetes API unavailable to the controller), C5 (partially applied mitigation), 16 (autoscaling under oscillating load), C8 (storage interruption) and C6 (controller restart in the middle of an action); promtool scenarios 1, 2 and 3 ([DRILLS.md](DRILLS.md)).

## TTFTBurnRate

**Meaning.** Requests whose first token took longer than 2 s (timeouts count as slow) are spending
the TTFT budget. On a 95% objective this needs a sustained, large share of slow requests
([../platform/ALERTS.md](../platform/ALERTS.md)), so by the time it fires the problem is old.
**Check.** TTFT p95 per backend: Grafana "3. Latency distributions and tails"; queue time
(`sit_gateway_queue_seconds`) vs time after admission; CPU of the model servers and their
neighbours (`k top pods`); the batch tier (`k get deploy batch-cpu`).
**Mitigate.** Noisy neighbour: pause the batch tier (`k scale deploy/batch-cpu --replicas=0`,
the `pause-batch-tier` action). Canary-only: roll back the canary. Load above capacity: let the
HPA add a replica (`k get hpa`), or reduce admission (`--max-concurrency`) to shed early instead of
queueing.
**Verified by:** Fired in drills 3 (inference queue overload), 13 (alert storm) and 16 (autoscaling under oscillating load); promtool scenario 4. It was one of the alerts drills 1 (sudden CPU saturation) and 9 (network latency spike) accepted and did not fire there ([DRILLS.md](DRILLS.md)).

## LatencyBurnRate

**Meaning.** As TTFTBurnRate for end-to-end latency (10 s threshold). Usually accompanies it;
alone, it points at generation speed (time per output token) rather than queueing.
**Check / mitigate.** As TTFTBurnRate; look at `sit_gateway_tpot_seconds`.
**Verified by:** No drill record shows it firing and no promtool scenario tests it. It was one of the alerts drill 1 (sudden CPU saturation) accepted and did not fire there ([DRILLS.md](DRILLS.md)).

## TailLatencyBreach

**Meaning.** The window's p95 TTFT was above 2 s in two consecutive determined windows (at
least 20 requests each): the paper's breach event. Fast, but only on streams with enough traffic.
**Check / mitigate.** As TTFTBurnRate. It fires minutes after the degradation starts, so it is
the right trigger for cheap reversible mitigations.
**Verified by:** Fired in drills 3 (inference queue overload), 14 (monitor process crash) and 16 (autoscaling under oscillating load). It was one of the alerts drills 1 (sudden CPU saturation) and 9 (network latency spike) accepted and did not fire there ([DRILLS.md](DRILLS.md)).

## SITEarlyWarning

**Meaning.** The paper's detector predicts a breach within its horizon. A ticket, never a page:
its precision is limited ([../../paper](../../paper), section on the held-out evaluation).
**Check.** Grafana "4. SIT scores and adaptive thresholds": is the score rising with the window
quantiles, or is it a lone spike? Is anything else degrading (queue, CPU)?
**Mitigate.** Nothing unless another signal confirms. Record the outcome in the incident
(`classify` true or false positive): that is the data a future recalibration needs.
**Verified by:** Fired in drill 3 (inference queue overload). It fired on a stream drill C4 (kubernetes API unavailable to the controller) did not touch ([DRILLS.md](DRILLS.md)).

## DetectorFailed

**Meaning.** A detector update raised; the engine dropped the detector for the stream (its state
was undefined) and keeps monitoring the stream's SLOs.
**Check.** `k logs monitor-0 | grep -i detector`; `sit status` shows the error.
**Mitigate.** Reload the configuration (`POST /v1/config/reload`, or restart the monitor):
the configured detector is installed again on the stream with a fresh state, and the alert
clears (the reload's answer lists "detector re-attached after a failure"). If the same input
makes it fail again, remove the stream from `detectors` and reload, and keep the window that
failed (`/v1/streams`, the monitor's log) for the bug report.
**Verified by:** No drill record shows it firing and no promtool scenario tests it ([DRILLS.md](DRILLS.md)).

## ServiceUnavailable

**Meaning.** A backend receives traffic but completes nothing (3 minutes in the engine, 1 minute
in Prometheus). A page.
**Check.** `k get pods -l app.kubernetes.io/name=llm`; gateway's view:
`curl -H "Authorization: Bearer $(cat .secrets/gateway-admin-token)" :18000/admin/routing`;
`sit_gateway_backend_healthy`.
**Mitigate.** If the gateway still routes to a dead backend, its health checks are failing to
eject it; set its weight to 0 through the admin API (`PUT /admin/routing`). Then restore the
backend (`k rollout undo`, or fix the node).
**Verified by:** Promtool scenarios 1 and 5 ([DRILLS.md](DRILLS.md)).

## HighErrorRate

**Meaning.** More than 5% of valid requests failed over 5 minutes, with enough traffic. A
ticket that usually precedes an availability page by minutes.
**Check / mitigate.** As AvailabilityBurnRate.
**Verified by:** Fired in drills 4 (elevated error rate on the canary), 3 (inference queue overload), 10 (partial service outage), C4 (kubernetes API unavailable to the controller), C5 (partially applied mitigation), 13 (alert storm), 16 (autoscaling under oscillating load) and C6 (controller restart in the middle of an action); promtool scenarios 2 and 3 ([DRILLS.md](DRILLS.md)).

## EmptyCompletions

**Meaning.** More than 5% of a backend's completed streams over 15 minutes finished properly
(finish reason or `[DONE]`) without one generated token. They count as successes for
availability and have no TTFT, so the latency SLIs lose their samples while availability looks
better (review 03, M1 and R2).
**Check.** `sit_gateway_empty_completions_total` against `sit_gateway_requests_total{outcome="ok"}`;
the requests' prompts and `max_tokens` (a model that stops at once on some prompts, as the load
generator's did before `--ignore-eos`), and the model server's logs (context overflow, a bad
template).
**Mitigate.** Fix the cause on the server or the client; if the backend is broken, take it out of
rotation (`rollback-canary` for the canary).
**Verified by:** Promtool scenario 14 ([DRILLS.md](DRILLS.md)).

## QueueBuildup

**Meaning.** Requests are waiting for admission (more than `alerts.max_queue` in the engine, or
the gateway's waiting gauge above its threshold for 2 minutes). Also `AdmissionSaturated`.
**Check.** Arrival rate vs capacity: `sum(rate(sit_gateway_requests_total[5m]))`,
`sit_gateway_inflight` vs `sit_gateway_admission_limit`, the HPA's replicas.
**Mitigate.** If the HPA can add replicas it will; if not (node full: `k describe pod` shows
Insufficient cpu), shed load earlier: lower `--max-queue` so excess requests get a fast 429
instead of a slow timeout. Pausing the batch tier frees CPU.
**Verified by:** No drill record shows it firing and no promtool scenario tests it. It was one of the alerts drill 3 (inference queue overload) accepted and did not fire there ([DRILLS.md](DRILLS.md)).

## HighConcurrency

**Meaning.** More requests in flight than `alerts.max_inflight`. **Check / mitigate.** As
QueueBuildup.
**Verified by:** No drill record shows it firing and no promtool scenario tests it ([DRILLS.md](DRILLS.md)).

## TelemetryLoss

**Meaning.** Engine: more than 5% of finished requests had no terminal event or no first-token
event, so the latency SLIs are computed from incomplete data (missing requests are reported,
never counted as fast). Prometheus: the gateway is dropping telemetry for the monitor.
**Check.** `sit_gateway_telemetry_records_total{fate="dropped"}`,
`sit_gateway_telemetry_send_failures_total`, `sit_ingest_records_total` by status (late, future,
refused), monitor health. A gateway fault hook may be set (`FaultInjectionActive`).
**Mitigate.** Restore delivery (monitor up, network path, clocks). Nothing to do for the lost
events themselves: they stay missing.
**Verified by:** Fired in drills 8 (missing request-completion events) and 16 (autoscaling under oscillating load). It was one of the alerts drill C3 (time synchronisation problem) accepted and did not fire there ([DRILLS.md](DRILLS.md)).

## TelemetryFromTheFuture

**Meaning.** The monitor refused lifecycle events stamped more than `engine.max_future` (120 s)
ahead of its own clock: a sender's clock runs ahead. Those requests are missing from every SLO
of their stream until the clock is fixed.
**Check.** `sit_ingest_records_total{status="future"}`; which stream stopped advancing; the
gateway's `FaultInjectionActive` (a drill's `clock_offset_s`); the nodes' time synchronisation.
**Mitigate.** Fix the sender's clock (or clear the fault hook). The refused events stay missing.
**Verified by:** Promtool scenario 15 ([DRILLS.md](DRILLS.md)).

## StreamSilent

**Meaning.** A stream that had traffic has had no finished request for `alerts.silent_windows`
windows: either no traffic or no telemetry.
**Check.** Gateway request rate for the backend; monitor ingest counters; whether the monitor
was down (after a restart the windows of the outage are empty).
**Mitigate.** As TelemetryLoss, or confirm the stream is legitimately idle and resolve.
**Verified by:** No drill record shows it firing and no promtool scenario tests it. It was one of the alerts drill C3 (time synchronisation problem) accepted and did not fire there ([DRILLS.md](DRILLS.md)).

## BackendEjected

**Meaning.** The gateway's health checks failed twice in a row for a backend; it gets no traffic
until one check succeeds.
**Check.** `k get pods -l app.kubernetes.io/name=llm`, `k describe pod`, events.
**Mitigate.** Usually nothing: ejection is the mitigation. Fix the backend; it rejoins
automatically.
**Verified by:** Fired in drills 4 (elevated error rate on the canary) and 10 (partial service outage). It was one of the alerts drill 2 (memory exhaustion) accepted and did not fire there ([DRILLS.md](DRILLS.md)).

## MonitorDown

**Meaning.** Prometheus cannot scrape the monitor for 2 minutes (also `MonitorAbsent`: no target
at all). SLO alerting from the engine has stopped; Prometheus's own SLO alerts continue.
Gateways buffer telemetry (bounded) and retry.
**Check.** `k get pod monitor-0`, `k describe pod monitor-0` (image, volume, probe failures),
`k logs monitor-0 --previous`.
**Mitigate.** If it crash-loops on recovery, the log says why (a corrupt checkpoint is skipped
automatically; a corrupt journal record stops recovery on purpose). Do not delete the journal to
get it running: move it aside, start with `fresh` only if you accept losing the state, and
record it in the incident.
**Verified by:** Promtool scenario 6. Drills 14 and 15 killed the monitor's process; it was ready again within one 6 s sample, shorter than this alert's two minutes ([DRILLS.md](DRILLS.md)).

## MonitorBacklog

**Meaning.** The monitor's ingest queue is above 80%: it applies events slower than they arrive.
Ingestion will start answering 429 (the gateway retries).
**Check.** `sit_engine_apply_seconds`, `sit_ingest_batch_seconds`, CPU of `monitor-0`, number
of streams.
**Mitigate.** Give the monitor more CPU, or move streams off it. Splitting streams across
monitors is designed but not deployable as shipped (the gateway's jump-hash routing and the
monitor's `shard` refusal exist; a per-pod shard index, per-shard URLs, one action controller and
a resharding procedure do not: [CAPACITY.md](CAPACITY.md)).
**Verified by:** No drill record shows it firing and no promtool scenario tests it ([DRILLS.md](DRILLS.md)).

## WatermarkStalled

**Meaning.** The monitor's event-time clock (its watermark) is more than 5 minutes behind wall
time, so no window closes and no engine alert (SLO burn, `TailLatencyBreach`, the SIT warning)
can fire, although the process answers. Clock ticks are dropped when the ingest queue is full,
and a stuck engine loop stops them too.
**Check.** `sit_queue_depth / sit_queue_capacity` (a full queue drops ticks),
`sit_heartbeat_age_seconds` (a stuck loop), the monitor's log, and whether `MonitorBacklog` fires.
**Mitigate.** Relieve the backlog (it drains on its own once ingestion slows; if it does not,
see MonitorBacklog), or restart the monitor if the loop is stuck (`k delete pod monitor-0`: it recovers from
its checkpoint and journal). Prometheus's burn-rate alerts on the gateway's counters keep
working meanwhile.
**Verified by:** Promtool scenario 10 ([DRILLS.md](DRILLS.md)).

## CheckpointStale

**Meaning.** No successful checkpoint for 10 minutes; recovery would replay more journal.
**Check.** `sit_checkpoint_failures_total`, the monitor's log, the volume
(`k exec monitor-0 -- df -h /var/lib/sit`).
**Mitigate.** Fix the storage (permissions, space). Inputs keep being journaled, so nothing is
lost while checkpoints fail.
**Verified by:** No drill record shows it firing and no promtool scenario tests it. Drill C8 made checkpoints fail for four minutes, shorter than this alert's fifteen ([DRILLS.md](DRILLS.md)).

## ConfigReloadFailed

**Meaning.** A configuration reload was refused; the previous configuration is still active.
**Check.** The reload response or the monitor's log lists every problem; run
`sit validate <file>` locally.
**Mitigate.** Fix the file and reload again. Nothing is broken.
**Verified by:** Fired in drill 12 (incorrect SLO configuration) ([DRILLS.md](DRILLS.md)).

## IncidentsRefused

**Meaning.** The monitor already holds its maximum of open incidents (1,000) and drops the
notifications that would open more (`sit_incidents_refused_total`). Either something is flooding
the webhook (only Alertmanager holds its token) or an outage is wider than the incident table.
Alerts still fire and route; only the incident records are missing.
**Check.** `GET /v1/incidents` (how many are open, on which streams, since when) and
Alertmanager's UI for what is firing; the monitor's log for the webhook's callers.
**Mitigate.** Resolve the incidents that are over (`POST /v1/incidents/<id>/resolve`); if the
webhook is being abused, rotate the webhook token (`webhook-token` in the Secret, then restart
Alertmanager and the monitor).
**Verified by:** Promtool scenario 8 ([DRILLS.md](DRILLS.md)).

## MitigationReverted

**Meaning.** An action changed a target and verified it for an incident that is still open, and
the target no longer holds that value: a deploy re-applied the manifests (for example the
canary's replicas), someone changed it by hand, or another controller did. The monitor checks
every 30 seconds and records the first sighting in the audit log (`event: drift`).
**Check.** `GET /v1/audit?n=20` (the `drift` record names the action, the incident, the value set
and the value found); `k get deploy <target> -o yaml` and the rollout history; what was deployed
in the last minutes (`docs/operations/RELEASE_PROCESS.md`).
**Mitigate.** If the incident still needs the mitigation, put it back (`kubectl scale` to the
value in the audit record, or let the next alert group re-trigger the action) and stop whatever
undid it (pause the deploy). If the change was deliberate (the operator restored the canary
after a fix), resolve the incident: the drift watch ends with it.
**Verified by:** Fired in drills 4 (elevated error rate on the canary) and 13 (alert storm); promtool scenario 9 ([DRILLS.md](DRILLS.md)).

## KillSwitch

**Meaning.** `KillSwitchEngaged`: automated mitigation is disabled; actions are recorded as
`blocked`.
**Check.** Who engaged it and why: `curl -H "Authorization: Bearer $(cat $OPTOK)"
:18080/v1/audit?n=20`, or `k exec monitor-0 -- sit audit show /var/lib/sit/audit/actions.jsonl`;
the kill-switch file in the ConfigMap `sit-kill-switch`. The API switch is saved on the
monitor's volume (`/var/lib/sit/actions/kill-switch.json`) and survives restarts; if that file
cannot be read, the switch counts as engaged. An engaged ConfigMap switch makes the next
`kind-up` apply fail on the conflicting field instead of being reset; release it first.
**Mitigate.** Release it when the reason is gone (`sit kill-switch off --reason "..."`).
**Verified by:** No drill record shows it firing and no promtool scenario tests it. Unit tests (`test_kill_switch_file_and_api`, `test_api_kill_switch_survives_a_restart`); no drill engages it ([DRILLS.md](DRILLS.md)).

## Watchdog

**Meaning.** Always firing; proves Prometheus, the rules and Alertmanager work end to end. If it
stops, the alerting pipeline is broken. Route it to an external dead man's switch.
**Verified by:** No drill record shows it firing and no promtool scenario tests it. Drill C1 stopped Prometheus, and so the Watchdog: nothing outside the cluster noticed, because no external dead man's switch is configured ([DRILLS.md](DRILLS.md)).

## DeploymentRolloutStuck

**Meaning.** A Deployment's rollout passed its progress deadline (120 s for the gateway).
**Check.** `k rollout status deploy/<name>`, `k describe pod` of the new ReplicaSet (image pull,
crash, unschedulable).
**Mitigate.** `k rollout undo deploy/<name>`. The old pods keep serving meanwhile
(`maxUnavailable: 0`).
**Verified by:** Fired in drill 11 (failed deployment). It was one of the alerts drill 7 (pod crash loop) accepted and did not fire there ([DRILLS.md](DRILLS.md)).

## PodCrashLooping

**Meaning.** A container restarted more than twice in 10 minutes.
**Check.** `k logs <pod> --previous`, `k describe pod <pod>` (OOMKilled, exit code).
**Mitigate.** Undo the change that caused it (`k rollout undo`); for OOMKilled, restore the
memory limit.
**Verified by:** Fired in drills 2 (memory exhaustion) and 7 (pod crash loop) ([DRILLS.md](DRILLS.md)).

## ResourceExhaustion

`ContainerMemoryNearLimit` (working set above 90% of the limit) and `VolumeNearFull` (a PVC above
90%). **Check.** `k top pods`, `k exec monitor-0 -- du -sh /var/lib/sit/*`. **Mitigate.** Raise
the limit or the volume. The monitor's volume holds the journal (only whole inactive 64 MiB
segments are compacted, after each checkpoint), `keep_checkpoints` checkpoints, the window outputs
(`outputs/windows.ndjson` and up to `storage.outputs_keep` rotated files of
`storage.outputs_max_bytes` each) and any `pre-restore-*` directory a forced restore moved aside;
delete a `pre-restore-*` directory only after the restored state has been verified
([CAPACITY.md](CAPACITY.md), disk budget).
**Verified by:** No drill record shows it firing and no promtool scenario tests it ([DRILLS.md](DRILLS.md)).

## StateVolumeFillingUp

**Meaning.** A linear projection of the monitor's free space over the last 6 hours
(`sit_state_volume_free_bytes`, reported by the monitor itself) reaches zero within 12 hours, and
has for an hour. **Check.** What grows: `sit_journal_bytes`, `sit_checkpoint_bytes` (times
`keep_checkpoints`), `sit_outputs_bytes`, `k exec monitor-0 -- du -sh /var/lib/sit/*`; the number of
streams (`sit_streams`), which sets the checkpoint size. **Mitigate.** Remove verified
`pre-restore-*` directories; lower `storage.outputs_max_bytes` or `outputs_keep` (a reload is not
enough: restart the monitor); expand the PVC; if streams grow without bound, find the client
creating them (`engine.streams` patterns limit who can). **If the volume fills.** A journal or
audit-log write that fails is truncated away and refused (the gateways keep a refused batch and
retry; an action whose audit record cannot be written does not run). If a truncation or an fsync
fails, that file refuses every append until the monitor restarts: `StateWriteFailed` pages,
readiness fails, ingest is refused. Nothing acknowledged is lost and both files stay readable, so
the monitor starts again
(`tests/test_ops_storage.py::test_a_failed_append_is_undone_and_the_journal_stays_readable`,
`tests/test_ops_actions.py::test_a_failed_audit_fsync_stops_the_log_and_the_monitor_can_still_start`):
free space, then restart the monitor. Images built before this change (final review 05, round 2,
2026-11-07) lack it: a failed write could leave their audit log unverifiable, and the monitor then
refuses to start until the damaged tail is removed by hand (`sit audit verify` names the line).
On kind the volume is a directory on the host, so its free space is the host disk's.
**Verified by:** Promtool scenario 12 ([DRILLS.md](DRILLS.md)).

## StateWriteFailed

**Meaning.** The monitor's journal or action audit log (`file` label) refused appends after a
write or fsync error it could not undo, typically a full or failing state volume
(`sit_state_write_failed`). Until the monitor restarts it refuses every input (the gateways buffer
and retry, dropping the oldest when full: `TelemetryLoss`) and every action. Readiness fails, so
`kubectl get pod monitor-0` shows it not ready. **Check.** `k logs monitor-0 | grep -i "refusing
further appends"` for the error; `k exec monitor-0 -- df -h /var/lib/sit`; the node's disk.
**Mitigate.** Free space or fix the volume (as for `StateVolumeFillingUp`), then restart the
monitor (`k delete pod monitor-0`): recovery reads both files, and a record that was removed or
never synced was never acknowledged. If the monitor does not become ready, see `MonitorDown` and,
for a damaged audit log, `sit audit verify`.
**Verified by:** Promtool scenario 16. Unit tests too (`tests/test_ops_storage.py`, `tests/test_ops_actions.py`); no drill fills the volume ([DRILLS.md](DRILLS.md)).

## MonitorAtCapacity

**Meaning.** The monitor refuses lifecycle events at a memory bound: `inflight_full` (held request
records per stream or in total, or the deduplication map, `engine.max_dedup_total`) or
`stream_limit` (`engine.max_streams`). Ingest is journal-first, so the gateways got HTTP 200 for
these events; the requests are missing from every SLO and from the detector, not counted as bad.
**Check.** `sit_open_request_records`, `sit_dedup_entries`, `sit_streams` against the configured
bounds; the request rate per stream. The bounds and the rates they allow are in
[CAPACITY.md](CAPACITY.md). **Mitigate.** If a client floods a stream (a retry loop, a load test
pointed at production), stop it. Otherwise raise the bound together with the memory limit (the
CAPACITY.md formula), or move streams to another monitor. Do not raise a bound alone: the bounds
exist so that the monitor is not killed for memory, which loses more.
**Verified by:** Promtool scenario 13 ([DRILLS.md](DRILLS.md)).

## MonitorLoopStalled

**Meaning.** The monitor's event loop ran a 100 ms timer over a second late, repeatedly, for 10
minutes (`sit_event_loop_lag_max_seconds`). One loop runs ingest, window closes, checkpoints,
backups' snapshots and the probes, so while it stalls nothing else runs; at 8 s the readiness probe
fails. **Check.** `sit_engine_apply_seconds{kind="tick"}` (window closes),
`sit_checkpoint_seconds`, `sit_gc_pause_seconds`, `sit_streams`, the batch rate. **Mitigate.**
Fewer streams per monitor (CAPACITY.md), a longer `checkpoint_interval`, or more CPU for the
monitor.
**Verified by:** No drill record shows it firing and no promtool scenario tests it ([DRILLS.md](DRILLS.md)).

## GatewayLoopLag

**Meaning.** A gateway's event loop runs its timers over 100 ms late for 10 minutes
(`sit_gateway_event_loop_lag_max_seconds`). The gateway timestamps arrival, first token and
completion in that loop, so every TTFT and latency it reports may be off by up to the lag: alerts
on TTFT can fire on the gateway's own delay. **Check.** The gateway's CPU use against its request
(`k top pods -l app.kubernetes.io/name=gateway`), CPU throttling, node load (`node_load1`).
**Mitigate.** Give the gateway more CPU or replicas; move noisy work off its node. Treat TTFT
alerts during the lag with suspicion and say so in the incident.
**Verified by:** No drill record shows it firing and no promtool scenario tests it ([DRILLS.md](DRILLS.md)).

## FaultInjectionActive

**Meaning.** A gateway fault hook is set (a drill is running). Informational. If no drill is
running, clear it: `PUT /admin/faults` with the backend and zeros.
**Verified by:** Fired in drills 4 (elevated error rate on the canary), 9 (network latency spike), 8 (missing request-completion events), C4 (kubernetes API unavailable to the controller), C5 (partially applied mitigation) and C6 (controller restart in the middle of an action) ([DRILLS.md](DRILLS.md)).

## ScheduledCheckFailing

**Meaning.** The `health-check` CronJob (`sit probe`, every 5 minutes: one short completion through
the gateway, the monitor's readiness and status) has not succeeded for 15 minutes.
**Check.** The last Jobs and their output: `k get jobs -l app.kubernetes.io/name=health-check`,
`k logs job/<name>` (one JSON line saying which check failed). A failed completion with the
platform otherwise healthy points at the gateway or a backend; a failed readiness at the monitor.
**Mitigate.** Follow the runbook of whatever the probe says failed.
**Verified by:** Promtool scenario 7 ([DRILLS.md](DRILLS.md)).

## BackupStale

**Meaning.** No successful run of the hourly `monitor-backup` CronJob for 75 minutes: one backup
was missed, so the newest backup of the monitor's state is older than the one-hour recovery-point
objective ([DISASTER_RECOVERY.md](DISASTER_RECOVERY.md)).
**Check.** `k get jobs -l app.kubernetes.io/name=monitor-backup`, `k logs job/<name>`; the volume
(`k describe pvc monitor-backups`); the monitor's `sit_backups_total{result}`.
**Mitigate.** Fix the cause (volume full: lower `--keep`; monitor unreachable: see MonitorDown) and
run one by hand: `k create job --from=cronjob/monitor-backup backup-manual-$(date +%s)`.
**Verified by:** Promtool scenario 11 ([DRILLS.md](DRILLS.md)).

## BackupNeverSucceeded

**Meaning.** No successful run of the backup CronJob is recorded at all for 75 minutes: on a new
cluster none has succeeded yet, or kube-state-metrics does not report the CronJob, so
`BackupStale`, which measures the age of the last success, cannot fire (final review 02).
**Check and mitigate.** As for `BackupStale`; also check that kube-state-metrics is up and lists
`monitor-backup` (`kube_cronjob_info`).
**Verified by:** Promtool scenario 17 ([DRILLS.md](DRILLS.md)).

## AutoscalerNotScaling

An autoscaler reports `ScalingActive=false` for 10 minutes: it cannot compute a recommendation,
usually because the resource metrics API has no data (metrics-server not ready, or paused with
the node), so the workload's replica count is frozen.

1. `kubectl -n sit describe hpa <name>`: the condition's message names the cause.
2. `kubectl -n kube-system get pods -l k8s-app=metrics-server` and its logs; `kubectl top pods
   -n sit` must return numbers.
3. Nothing to mitigate while traffic is normal; under load, scale by hand within the
   autoscaler's bounds and note it in the incident.

(On the kind cluster the stable model server's autoscaler is pinned at one replica: two vCPUs.)
**Verified by:** No drill record shows it firing and no promtool scenario tests it ([DRILLS.md](DRILLS.md)).

## ActionFailed

`ActionFailedOrUndone`: an automatic action ended `failed`, `rolled_back` or `rollback_failed`
in the last 30 minutes, so the mitigation did not hold.

1. `sit audit tail` (or `GET /v1/audit`): the final record says what verification last read
   (`last_read`), or the error of the step that failed.
2. Check the target by hand (`kubectl -n sit get deployment <target> -o wide`): after
   `rollback_failed` it may be in neither state.
3. If the cause is the controller, engage the kill switch (`POST /v1/actions/kill-switch`) and
   mitigate by hand; record both in the incident.

Found on the cluster: every scale-to-zero action was undone this way until the scale executor
read a missing `spec.replicas` as 0 (I25).
**Verified by:** No drill record shows it firing and no promtool scenario tests it ([DRILLS.md](DRILLS.md)).

