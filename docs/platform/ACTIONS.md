# Bounded actions

The detector and the alert rules only observe. Changes to the system are made by a separate
controller (`src/sit/ops/actions.py`) that the monitor consults when an incident opens or
changes. Its policy is a file (`deploy/config/actions.yaml` on Kubernetes,
`deploy/compose/actions/actions.yaml` for Compose) that `sit validate` checks.

**The committed mode of every action is `dry_run`**: the controller reads the target, computes
what it would do, writes that to the audit log and changes nothing. `enforce` requires an
`authorization` block (who, when, scope, expiry, and optionally the `targets` it covers) that
lasts at most 7 days. In this repository `enforce` has been used only by the drill harness and
experiment E1 on the local kind cluster, with an authorization they write for the one drill or
episode (its targets named) and remove afterwards (`scripts/drills/drill.py`, `set_actions`;
`scripts/experiments/e1.py`, `policy_text`); every change they made is in their records and the
audit log.

## The two actions of the reference policy

| Action | What it changes | Trigger | Bounds |
|---|---|---|---|
| `rollback-canary` | scales the `llm-canary` Deployment to 0 (the gateway's health checks then eject it, so traffic returns to the stable version) | on `chat/canary`: any burn-rate alert, `ServiceUnavailable`, `TailLatencyBreach` or `HighErrorRate`, severity ticket or higher | replicas in [0, 2], at most 2 per step; 2 per hour; cooldown 30 min |
| `pause-batch-tier` | scales the best-effort `batch-cpu` Deployment to 0 (the noisy neighbour) | on `chat/stable`: `TTFTBurnRate`, `LatencyBurnRate` or `TailLatencyBreach`, ticket or higher | replicas in [0, 4]; 2 per hour; cooldown 20 min |

Neither restarts anything because latency is high, and neither is irreversible: scaling back is
one command (and the drill harness does it after each drill). The Compose stack's equivalent of
`rollback-canary` sets the gateway's routing weights through its admin API (`http_json`).

## Decision sequence

For each action whose trigger matches the incident's stream, severity and alert names:

1. **Idempotency.** The execution key is a hash of the incident, the action, its kind, target and
   desired value. A key that has a final record (observed, dry run, no-op, blocked, succeeded,
   failed, rolled back, interrupted) is never executed again. Because the key includes the
   incident, a new incident may act again; a reopened one does not (an operator-resolved incident
   is never reopened, SEMANTICS.md section 9).
2. **Mode and authorization.** `observe` records only that it would consider the action.
   `enforce` with a missing or expired authorization, or one whose `targets` do not include
   the action's target, is downgraded to `dry_run`, and the downgrade is audited.
3. **Read** the target's current state (bounded by `timeout`); a failed read is recorded.
4. **Bound** the desired value: clamp to `[min, max]` and move at most `max_step` from the
   current value. If that equals the current value, record `noop`.
5. In `dry_run`, record `{current, would_set}` and stop.
6. **Kill switch** (a file, mounted from a ConfigMap, or the operator API): if engaged, record
   `blocked`.
7. **Rate.** At most `max_per_hour` changes per action and `cooldown` between changes to the
   same target, counted from the `intent` records of the audit log (every attempted write,
   including one that failed, timed out or was interrupted, and one that the kill switch's
   second check stopped after its intent was recorded), so a restart does not reset them;
   otherwise `blocked`.
8. **Approval** (optional, `requires_approval`): record `awaiting_approval` once and wait for
   `POST /v1/actions/approve` with the key.
9. Record `intent` with the previous value, check the kill switch again, **write** (bounded by
   `timeout`); a failed write is recorded as `failed` with the error and nothing is retried.
10. Record `applied`, then **verify**: read the target back until it reaches the desired state
    or `verify_timeout` expires, then keep reading it about once a second for `verify_hold`
    (15 s by default): if it leaves the desired state in that time, verification fails. A read
    that fails during the hold does not fail it.
11. On success record `succeeded`, with how it was verified (`verified`: what was read and how
    long it held). On failure, if `rollback` is set, write the previous value back (the kill
    switch is checked first) and record `rolled_back` or `rollback_failed`.

A crash between `intent` and a final record leaves an open intent; at start-up the controller
records it as `interrupted` and never retries it automatically.

## The thirteen safety requirements

| Requirement | Where it is enforced | Test |
|---|---|---|
| Preconditions | trigger (stream patterns, alert names, minimum severity); a read of the current state; `noop` if nothing would change | `test_preconditions_alert_name_stream_severity_and_noop`, `test_enforce_respects_bounds_steps_and_verifies` |
| Scope | one named target per action (namespace + Deployment, or one URL); RBAC allows `get`/`patch` on the scale, and `get` on the Deployment, of exactly `llm-canary` and `batch-cpu` (`deploy/k8s/base/monitor/rbac.yaml`) | `test_the_controller_may_change_only_the_two_named_deployments` (the Role grants get and patch on the scale, and get on the Deployment, of exactly the policy's two targets); on the cluster, `kubectl auth can-i` as the monitor's service account (`results/operations/kind-2026-11-07/rbac-can-i.txt`: yes for those two, no for the gateway, the stable server, secrets and pods). Drill C4 removes the binding: it tests failure handling, not scope |
| Authorization | `mode: enforce` only with a valid, unexpired `authorization` with time zones, lasting at most 7 days and, when it lists `targets`, naming this action's target; otherwise downgraded to `dry_run` and audited. Who granted it (`by`) is self-asserted text (THREAT_MODEL R1) | `test_enforce_needs_a_valid_authorization`, `test_authorization_times_need_a_time_zone`, `test_authorization_names_its_targets_and_lasts_at_most_a_week` |
| Affected service | the action's `target`, the incident's `stream` and the trigger's `trigger_streams`, in every record of an execution (since `d454867`: the audit logs saved before it name the target and the incident only, review 12) | `test_every_audit_record_of_an_execution_names_the_affected_service` |
| Maximum action frequency | `max_per_hour`, `cooldown`, recomputed from the audit log after a restart | `test_rate_limit_cooldown_and_idempotency`, state machine invariant `at_most_two_changes_per_hour` |
| Maximum resource change | `bounds: {min, max, max_step}`; HTTP actions may only send their declared body | `test_enforce_respects_bounds_steps_and_verifies`, invariant `stays_within_bounds_and_steps` |
| Idempotency key | hash of the incident (its id and opening time, so ids reused after a state reset do not collide), action and parameters; each key executes at most once; an approval re-arms nothing that has finished | invariant `each_execution_key_runs_once`, `test_incident_ids_reused_after_a_state_reset_still_act`, `test_a_repeated_approval_never_reruns_an_action` |
| Audit record | every decision appended, before the next step, to a hash-chained JSON-lines log; `sit audit verify` detects an edit, deletion or reordering made without recomputing the chain (the chain is not keyed, so someone who can write the volume can rewrite it consistently: THREAT_MODEL T1); an unfinished last record left by a crash is dropped at start-up; a write that fails (a full volume) is truncated away, and if that or an fsync fails the log refuses every append, so no action runs that it cannot record, until the monitor restarts (`StateWriteFailed`) | `test_tampering_with_the_audit_log_is_detected`, `test_an_unfinished_last_audit_record_is_dropped_not_fatal`, `test_a_failed_audit_write_is_removed_and_the_log_stays_verifiable`, `test_a_failed_audit_fsync_stops_the_log_and_the_monitor_can_still_start`, `test_an_action_whose_audit_record_cannot_be_written_does_not_run`, invariant `audit_log_verifies` |
| Outcome check | verification until `verify_timeout` that the stored value **and** the observed state (for a Deployment, the pods that exist and are available, whichever is fewer) reached the target, and then kept it for `verify_hold`; a failed verification's record carries what was last read (`last_read`), a successful one how it was verified (`verified`) | `test_failed_verification_rolls_back`, `test_verification_waits_for_the_observed_state`, `test_kubernetes_scale_to_zero_is_verified`, `test_a_scale_up_verifies_only_once_the_new_pods_are_available`, `test_a_change_that_holds_succeeds_and_says_how_it_was_verified`, `test_a_failed_read_during_the_hold_is_not_a_mismatch` |
| Rollback or compensating action | the previous value is restored when verification fails (`rollback: true`), including when another actor undoes the change during the hold | `test_failed_verification_rolls_back`, `test_a_change_undone_during_the_hold_fails_verification_and_is_rolled_back`. Drill C5's first run failed to show it: verification then accepted the first read that matched, so a change a second actor reverted 2 s later was recorded `succeeded` and caught only by the drift detector (I55; fixed by the hold, see below) |
| Timeout | `timeout` on every read and write, `verify_timeout` on verification | `test_reads_and_writes_that_outlast_the_timeout_fail` (read and write), `test_failed_verification_rolls_back` (verification) |
| Failure handling | failed reads, writes and rollbacks are recorded, never raised into the monitor; interrupted executions are never retried | `test_write_failure_is_recorded_not_raised`, `test_failed_reads_and_failed_rollbacks_are_recorded_not_raised`, `test_interrupted_execution_is_never_retried`, drill C6 |
| Emergency disable | kill switch file and API, checked before every change including rollbacks; the API switch is saved on the monitor's volume and survives restarts (an unreadable state counts as engaged); an engaged ConfigMap switch makes a deploy fail rather than be reset; `KillSwitchEngaged` alert | `test_kill_switch_file_and_api`, `test_api_kill_switch_survives_a_restart`, invariant `never_writes_with_the_kill_switch_engaged` |

The invariants are checked by a Hypothesis state machine (`ControllerMachine` in
`tests/test_ops_actions.py`) that interleaves incidents, kill-switch flips, clock jumps,
restarts and external changes to the target.

**Known gap (AUDIT_V3 I49).** No precondition checks that the receiving server has headroom: `rollback-canary` moves all traffic to the stable server, which on the local cluster runs near its knee (CAPACITY.md, "Inference"); in the error-rate drill the stable stream's 1-minute TTFT p95 reached up to 2.67 s after the rollback. A capacity check before shifting traffic is designed, not built.

**Fixed after drill C5 (AUDIT_V3 I55).** Verification used to be a point check: it accepted the first read in which the stored value and the observed pods matched the target, so in drill C5 a change that a second actor reverted every 2 s was recorded `succeeded` 0.54 s after the write, and only the drift detector noticed (`MitigationReverted`). Since then a change must also hold for `verify_hold` (15 s by default; `0s` restores the point check): undone within it, verification fails and the previous value is restored, once. A slower revert, after the hold (a redeploy, a controller that reconciles every few minutes), is still found only by the drift detector: `MitigationReverted` remains the signal that a mitigation is being fought, and nothing re-applies it.

## Operating it

```bash
sit validate deploy/config/actions.yaml                         # policy problems, all at once
curl -H "Authorization: Bearer $OP" monitor:8080/v1/audit?n=20  # recent decisions
sit audit verify /var/lib/sit/audit/actions.jsonl                  # hash chain
curl -X POST -H "Authorization: Bearer $OP" -d '{"engaged": true, "reason": "..."}' \
     monitor:8080/v1/actions/kill-switch                         # stop all changes now
```

To enable `enforce` for an action: run its drill in `dry_run` and check the audit record says
what you expect; add an `authorization` block with your name, the date, the scope, the
`targets` it covers (`namespace/deployment` or the URL) and an expiry at most 7 days later;
reload (`POST /v1/config/reload`); watch the next drill. Remove the authorization or let it
expire to go back to `dry_run`.
