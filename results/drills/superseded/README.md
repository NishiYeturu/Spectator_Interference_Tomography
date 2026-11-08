# Superseded drill records

Kept because they show what the drills found; not counted in the chaos matrix.

- `error-rate-run1/` (2026-11-07 04:48-04:59 UTC): the first run of drill 4. The harness wrote a
  drill authorization into the monitor's ConfigMap and asked for a reload, but the reload did not
  reload the action policy, so `rollback-canary` ran in `dry_run` (one `dry_run` record) instead of
  `enforce`. It also joined an incident that was already open (a `StreamSilent` incident left by a
  ten-minute monitor outage earlier), so no new incident is recorded. Both were fixed before the
  rerun: the reload now replaces the action policy (or refuses the whole reload) and records the
  change in the audit log (`tests/test_ops_service.py::test_reload_also_reloads_the_action_policy_or_nothing`);
  the harness checks the policy is active before injecting, and resolves open incidents before and
  after each drill.
- Drill 1 (CPU saturation) was interrupted at 05:02 UTC by a restart of the sandbox container
  that hosts the cluster, before it wrote a record; its fault (two `batch-cpu` replicas) and its
  drill authorization were removed by hand after the restart (OPERATING_RECORD.md, Run 2).
- `error-rate-run2/` (05:11-05:22 UTC): drill 4 again, after the reload fix. The action was
  `blocked` by its 30-minute cooldown, because the controller had made a real change at 05:06: the
  interrupted CPU-saturation drill had left its three-hour drill authorization in the ConfigMap,
  the monitor loaded it when the sandbox restarted, and it rolled the canary back (scale to 0) for
  an incident the restart itself caused; verification failed and the controller restored one
  replica (audit records 2-4). [Correction, 06:10 UTC: this record first gave the cause as "the
  node was still recovering", a guess. The cause was a defect in the scale executor: the API
  server omits `spec.replicas` when it is 0, the executor read that as an error, and so no
  scale-to-zero action could ever pass verification. Found from the fourth run below; fixed
  with a test against a server that answers like the API server.] The drill also started with
  availability and error-rate alerts still firing from the restart, so it could not attribute
  detection. Fixes before the next run: drill authorizations last only for the drill; the
  harness resets every fault before a run, waits for the touched streams' fast alerts and pages to
  clear, counts only alerts that start firing after the fault (burn-rate alerts told apart by
  window), restricts incidents to the touched streams, and silences the slow-burn tickets a drill
  leaves behind so they do not open incidents during the next one.
- A third run of drill 1 (05:23-05:28) was stopped by hand when the problems above were found;
  it wrote no record.
- A fourth run of drill 4 (05:33-05:59 UTC, fault about 05:48-05:55) ran to the end of its
  observation but wrote no record: while it was running, the operator moved the previous run's
  directory, which had the same name (`results/drills/error-rate`, now `error-rate-run2/`), into
  this folder, and the harness crashed when it wrote its timeline into the missing directory. Its
  samples were held in memory and are lost. The harness now appends every sample to
  `samples.jsonl` as it is taken and re-creates the directory before writing; the drill was run
  again.
  Its action, `rollback-canary` in `enforce`, was applied at 05:51:02 (about 150 s after the fault
  started) and rolled back at 05:52:05 with "verification failed" (audit records 14-16): the scale
  executor defect above. The stable model server was also OOM-killed at 05:51:08 (I11; kernel
  log in `results/operations/kind-2026-11-07/2026-11-07T0540-oom-llm-stable/`).
- `cpu-saturation-0617/` (06:17-06:25 UTC): drill 1 again, stopped by the operator during its
  steady-state wait, before any fault (its samples, written as they were taken, are kept). Two
  problems were found while it waited. First, the drill authorization put **every** action in
  `enforce`, so at 06:21:55 `rollback-canary` acted on a canary incident left from the
  benchmark pause and scaled the canary to 0 (audit records 22-24: `succeeded`, the first real
  mitigation that held after the scale-executor fix); the stable server then took all the
  traffic, which would have biased the run used to calibrate experiment E1. Drills now
  authorize only the actions they test. Second, a 6h/30m availability page from the pause was
  still firing on `chat/stable`, so the drill could not reach a steady state.
- `cpu-saturation-0635/` (06:35-06:47 UTC): drill 1, second attempt after the fixes above,
  stopped by the operator during its steady-state wait, before any fault, for the load change of
  experiment E1's amendment 6 (every request asked for its tokens with `--ignore-eos`); only its
  samples exist.
- `cpu-saturation-0652-k2/` (06:52:48-07:02:51 UTC): drill 1 run to the end with two `batch-cpu`
  pods at 0.5 requests/s, on commit `acc12382`. The fault was too weak to breach the SLO: the
  stable stream's window p95 TTFT stayed at or below 1.77 s, about four requests took over 2 s,
  no alert fired, no incident opened and no change was applied, so its machine verdict is
  "fail". E1's checks then found the strength that breaches (four pods at 0.8 requests/s,
  PROTOCOL_E1 amendment 7), and drill 1 now runs at that strength (`results/drills/cpu-saturation/`
  holds its record once it has run after E1). This record is the finding that two pods at 0.5 requests/s are not enough, and stays as it was written. It was E1's pilot: `results/experiments/e1/pilot.json` and PROTOCOL_E1 cite it at the path it had then, `results/drills/cpu-saturation/`.
- `restore-scheduled-1443/` (14:43:53-14:44:24 UTC): the restore drill in `scheduled` mode, on the image
  built from `2e95580`. The newest hourly backup (14:17) was restored into a new volume and the
  monitor was ready 17.2 s after the loss, with 27 minutes (1,890 journal records) of input lost
  as designed for an hourly backup, and its audit chain verified; but the harness read the
  monitor's status 3 s after readiness, before its port-forward to the new pod worked, so the
  check of the journal sequence had no data and failed. The harness now retries that read; the
  drill was run again after a later hourly backup.
- `memory-exhaustion-1518/` (15:18 UTC): drill 2 stopped at its injection: `kubectl set resources`
  lowered only the canary's memory limit, to 200Mi, below the 768Mi it requests since the OOM fix,
  and the API server refused the change, so no fault was applied and only the steady-state
  samples exist. The drill now lowers the request too; batch A was restarted from drill 2.
- `queue-overload-1528/` (15:28:37-15:31:41 UTC): drill 3 on the image built from `2e95580`
  (harness at `66f94ad`). No expected alert fired and the machine verdict is "fail". [Correction,
  17:05 UTC: this note first said the burst's requests ended at end-of-sequence tokens and so
  never queued. That was a guess and it was wrong. The burst never ran: the harness started it
  with `kubectl create job`, whose pod has no security context, and the namespace's restricted
  Pod Security admission refused it; the gateway's request rate stayed at the load
  generator's 0.8 per second throughout (AUDIT_V3 I52).] This record shows a drill that did not
  inject its fault, not the platform's behaviour under overload.
- `queue-overload-1655/` (16:55:32-16:58:37 UTC, fault window): drill 3 again, on the image
  built from `f06a3f1`, with `--ignore-eos` added to the burst. The burst Job's pods were
  refused in the same way (`FailedCreate` events: `violates PodSecurity "restricted:v1.33"`),
  which is how I52 was found. The record's one degradation (a 1-minute TTFT p95 above 2 s,
  first at 69 s) came without the fault: the same level recurred after the fault window (2.59 s
  at 16:59:28), which is consistent with the stable server running near its knee on the load
  generator's own traffic (it takes four fifths of 0.8 requests/s; CAPACITY.md puts the knee at
  about 0.5), not with the burst. The harness now runs
  drill load as a Job with the load generator's restricted pod spec and stops with "fault not
  applied" if its pod does not run; drill 3 was run again after that.
- `bad-slo-config-1620/` (16:20:48-16:21:54 UTC): drill 12 on the image built from `2e95580`
  (harness at `cf79091`). The monitor refused the invalid SLO file as designed (the reload
  answered 422 and the running configuration stayed), but `ConfigReloadFailed` never fired:
  `sit_config_reloads_total{result="invalid"}` was created at that first refusal with the value
  1, and Prometheus's `increase()` sees no increase in a series that first appears at 1. The
  same defect hid the first failed action, timeout, error and empty completion per backend from
  their rules. Fixed in `adfa57b` (every rated series exists at zero from start-up, with a test
  derived from the generated rules; AUDIT_V3 I50); the drill was run again on the image built
  with the fix.
- `api-unavailable-1720/` (17:20:29-17:25:31 UTC, fault window): drill C4 on the image built from
  `f06a3f1`. The canary's error alert fired (HighErrorRate at 17:23:53) but the incident opened only
  at 17:27:43, after the fault had ended and the drill's authorization had been withdrawn, so the
  controller recorded a dry run, never tried the API the drill had denied it, and the drill failed
  ("no incident opened", "no failed action recorded"). Why the incident was late (AUDIT_V3 I53): the
  stream's first alert was silenced by a silence an earlier drill set for its lingering slow-burn
  tickets, and the next one waited for Alertmanager's 5-minute group interval. The group interval is
  now 1 minute and the drill was run again.
- `clock-skew-1750/` (17:50:31-17:53:36 UTC, fault window): drill C3 on the image built from
  `f06a3f1`. The fault worked as designed (the monitor refused 180 of the canary's events as
  stamped in its future), but no alert fired within the drill: the rules that could see it needed
  ten minutes (AUDIT_V3 I54). A `TelemetryFromTheFuture` ticket was added, and the drill was run
  again after it was deployed.
- `failed-deployment-1803/` (18:03:20-18:07:21 UTC, fault window): drill 11 on the image built from
  `cb77455`. The gateway's new pod could not start and the old pods kept serving, as designed,
  but `DeploymentRolloutStuck` could not fire in time: it needs the Deployment's 120 s progress
  deadline, then its own 2 minutes, then a scrape and an evaluation, and the fault lasted 240 s.
  The drill's timing was wrong, not the alert: the fault is now six minutes and the drill was run
  again. The `TailLatencyBreach` on the stable stream at 13 s, and the ticket it opened, did not
  come from this fault, which touches no stream; the record does not show the cause (the stable
  server runs near its knee, and the platform had been redeployed two minutes earlier).
- `network-partition-1903/` (19:03:15-19:06:21 UTC, fault window): drill C7 on the image built
  from `cb77455`. The NetworkPolicy it applied is checked only for new connections, so the
  gateways kept delivering telemetry on their established connection to the monitor through the
  whole fault: the monitor applied about 4 records/s throughout and the gateways' pending
  telemetry stayed at 0 to 4 (`partition-metrics.json`, from Prometheus). Only new connections
  were refused, among them the 19:05 backup job's. No expected alert fired; the 3-minute fault
  was also shorter than `MonitorNotIngesting`'s and `StreamSilent`'s designed detection times
  (about 10 minutes each), and the drill started after its full 15-minute steady-state wait
  without the platform settling after drill 16. Its record shows uncommitted changes in the tree
  at its start (paper, documents and table generators, committed 90 s later as `6dd2753`).
  AUDIT_V3 I60: the harness now cuts only the gateways, deletes the node's connection-tracking
  entries to the monitor's port, checks that ingest stopped, and holds the fault for 12 minutes.
  [corrected 2026-11-08 00:35 UTC: this note first said the drill was run again on the final
  image; it was not. Batch D was stopped by the session's two-hour limit before C7 started, so
  C7 has no counted run.]
- `controller-restart-1918/` (19:18:24 UTC, no fault): drill C6 on the image built from
  `cb77455` stopped at its set-up, before any sample: the monitor refused the action policy the
  harness pushed, which carried `verify_hold`, a key committed for the next image (`93b75e3`).
  AUDIT_V3 I59; the drill was run on the final image (batch D, 20:29; it failed: no incident
  opened, so the kill never happened).
- `fighting-controller-1811/` (18:11:50-18:16:53 UTC, fault window): drill C5 on the image built
  from `cb77455`. A second actor set the canary back to one replica every 2 s while
  `rollback-canary` ran. Verification accepted the target 0.54 s after the write, a single
  matching read, so the action recorded `succeeded`; the drift detector saw the revert 16 s
  later and raised `MitigationReverted`; nothing rolled back (fail: "no rollback recorded"). The
  SIT early warning also fired on the stable stream, which the drill did not touch, and counts
  as a false positive. AUDIT_V3 I55: verification now requires the change to hold for
  `verify_hold` (15 s); the drill was run again on the final image.
