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
