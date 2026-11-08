# On-call handoff

The service has one owner; this is the checklist for handing it to someone else for a shift, and
the note the outgoing person leaves. Fill it in a copy under `docs/operations/handoffs/`, or in
the channel the team uses.

## Before the handoff (outgoing)

```bash
alias k='kubectl --context kind-sit -n sit'; OPTOK=deploy/k8s/overlays/kind/.secrets/operator-token
M=http://127.0.0.1:18080        # scripts/local/kind-forward.sh
sit incidents list --url $M --token-file $OPTOK      # open incidents and their state
sit status --url $M --token-file $OPTOK              # firing alerts, kill switch, action modes
k get pods; k get hpa; k get cronjobs                # workloads, scaling, scheduled jobs
```

- Grafana "1. Service health overview" and "2. SLOs and error budgets": current budget consumed per
  SLO and stream, anything trending.
- Action policy: which actions are in `dry_run`, which (if any) in `enforce`, and when each
  authorization expires (`/v1/status`, `actions`); is the kill switch engaged, and why.
- Recent changes: `k rollout history` of anything deployed in the last day; configuration
  revisions (`/v1/status`: `config_revision`, `slo_revision`).
- Scheduled jobs: the last `health-check` and `monitor-backup` runs succeeded
  (`k get jobs --sort-by=.status.startTime | tail`).
- Drills: none running (`FaultInjectionActive` not firing, `batch-cpu` at 0, no burst jobs), or
  say which one is and when it ends.

## Handoff note

| | |
|---|---|
| From / to | |
| Time (UTC) | |
| Open incidents | ID, severity, state, what is being done, next check |
| Error budget | consumed per SLO; any freeze in force |
| Actions | modes, authorizations and expiries; kill switch |
| Changes in flight | deploys, configuration changes, canaries and their gate |
| Known risks | anything that may page during the shift and what to do about it |
| Scheduled | drills, maintenance, expected load |

## After the handoff (incoming)

Acknowledge the open incidents you now own (`sit incidents ack INC-xxxxx --actor <you>`), confirm
you can reach the cluster, the monitor's API and Grafana, and that pages reach you (the
`Watchdog` alert is firing and routed).
