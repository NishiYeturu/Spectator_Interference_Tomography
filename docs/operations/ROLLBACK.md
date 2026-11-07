# Rollback

Every change to this platform can be undone with one command, and the ones that matter have
been undone in drills. Prefer the narrowest rollback that removes the bad change.

| What changed | Roll back with | Exercised by |
|---|---|---|
| model server canary | `k scale deploy/llm-canary --replicas=0` (the gateway ejects it); the `rollback-canary` action does exactly this | drills 4, 9, C5 |
| a Deployment's spec (image, resources, args) | `k rollout undo deploy/<name>`; `k rollout history deploy/<name>` lists revisions | drills 2, 5, 7, 11 |
| the monitor (StatefulSet) | `k rollout undo statefulset/monitor`; the state volume is kept, recovery replays the journal | drill 14 |
| the batch tier | `k scale deploy/batch-cpu --replicas=0` (the `pause-batch-tier` action) | drill 1 |
| gateway routing | `PUT /admin/routing` with the previous weights (admin token) | Compose run 1 |
| gateway fault hooks | `PUT /admin/faults` with zeros, or restart the gateway pods | every drill's recovery |
| SLOs, thresholds, action policy | restore the file from Git into the ConfigMap, `POST /v1/config/reload` | drills 12, 13 |
| an action the controller took | it rolls itself back when verification fails, including when the change does not hold for `verify_hold` (unit tests); if the change is later undone or must be undone, scale the target back by hand (the audit record has the previous value). Drill C5's first run did not show a self-rollback: verification then passed before a second actor reverted the change, and only `MitigationReverted` followed (I55, fixed since by the hold) | `test_failed_verification_rolls_back`, `test_a_change_undone_during_the_hold_fails_verification_and_is_rolled_back`; drill C5 (first run: fail) |
| NetworkPolicies, RBAC | `k apply -f deploy/k8s/base/networkpolicies.yaml` / `.../monitor/rbac.yaml` | drills C4, C7 |
| a whole release on GKE | the deploy workflow rolls back automatically when the smoke test or SLO gate fails; by hand, run it again with the previous release's digest | not exercised (no GKE environment) |

`alias k='kubectl --context kind-sit -n sit'`.

## How a rollout protects itself

The gateway and model-server Deployments roll with `maxUnavailable: 0, maxSurge: 1` and
readiness probes, so a new version that never becomes ready never takes traffic: the old pods keep
serving and `DeploymentRolloutStuck` fires after the progress deadline. A PodDisruptionBudget
keeps at least one gateway during voluntary disruptions; the monitor's (a singleton) allows one
disruption, since `minAvailable: 1` on a single pod would block node drains forever.

## After a rollback

Write it into the incident (`sit incidents note`), check the SLIs recover
(`sit slo-gate --streams <stream> --minutes 10`), and keep the bad version's revision for the
postmortem (`k rollout history`). Do not delete the monitor's state to "start clean": that loses
the incident and action history; restore from a backup instead ([DISASTER_RECOVERY.md](DISASTER_RECOVERY.md)).
