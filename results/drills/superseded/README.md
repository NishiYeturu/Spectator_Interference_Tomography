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
  an incident the restart itself caused; verification failed (the node was still recovering) and
  the controller restored one replica (audit records 2-4). The drill also started with
  availability and error-rate alerts still firing from the restart, so it could not attribute
  detection. Fixes before the next run: drill authorizations last only for the drill; the
  harness resets every fault before a run, waits for the touched streams' fast alerts and pages to
  clear, counts only alerts that start firing after the fault (burn-rate alerts told apart by
  window), restricts incidents to the touched streams, and silences the slow-burn tickets a drill
  leaves behind so they do not open incidents during the next one.
- A third run of drill 1 (05:23-05:28) was stopped by hand when the problems above were found;
  it wrote no record.
