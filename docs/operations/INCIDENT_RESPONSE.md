# Incident response

How an incident moves from a fault to a closed postmortem on this platform, and which record
each step leaves. Every transition is observable: alerts in Alertmanager and Prometheus
(`ALERTS`), the incident timeline in the monitor (`sit incidents show`), action decisions in the
hash-chained audit log, changes in `kubectl rollout history`.

## Flow

| Step | What happens | Record |
|---|---|---|
| 1. Degradation | the gateway's lifecycle events show errors, slow first tokens, rejections, missing telemetry | gateway metrics; engine windows (`outputs_file`) |
| 2. Evaluation | the engine (SLO burn rates, fast signals, the SIT detector) and Prometheus (the same SLOs from metrics, plus platform health) evaluate every window / rule interval | `sit_alerts_firing`, `ALERTS{}` |
| 3. Alert | both send alerts to Alertmanager, which groups by stream (30 s group wait) | Alertmanager UI and API |
| 4. Incident | Alertmanager's webhook reaches the monitor; one incident per stream group, severity = highest alert | incident `opened`, timeline with event time and decision time |
| 5. Context | the incident lists its alerts (name and labels), each alert carries a summary and a `runbook_url` | `sit incidents show INC-xxxxx` |
| 6. Safe response | the runbook says what to check and what is reversible ([RUNBOOKS.md](RUNBOOKS.md)) | operator notes in the timeline |
| 7. Approval or authorized automation | matching actions are evaluated by the controller: observe, dry run, blocked (kill switch, rate), awaiting approval, or executed under a valid authorization ([../platform/ACTIONS.md](../platform/ACTIONS.md)) | audit log; incident `mitigating` |
| 8. Mitigation | the change is applied and verified, or rolled back | audit `applied`, `succeeded` / `rolled_back` |
| 9. Recovery | SLIs back to normal for several windows | windows; alerts resolve |
| 10. Close | the policy resolves the incident after every alert has been clear for 5 minutes, or an operator resolves it | incident `resolved`, `resolved_by` |
| 11. Postmortem | for pages, exhausted budgets and any incident that spent over 20% of a budget | [POSTMORTEM_TEMPLATE.md](POSTMORTEM_TEMPLATE.md) |

## Roles

This is a one-person service. The owner is incident commander, operator and scribe; the
incident timeline is the scribe. If someone else is on call, the handoff uses
[ONCALL_HANDOFF.md](ONCALL_HANDOFF.md).

## Severity and response times

| Severity | Examples | Acknowledge | Mitigate |
|---|---|---|---|
| page | ServiceUnavailable, a fast burn-rate page, MonitorDown (delivered only through the monitor's webhook, so while the monitor is down it reaches nobody: no independent receiver is configured, final review 09) | 15 min (the incident is marked escalated after that) | as fast as safely possible |
| ticket | HighErrorRate, TailLatencyBreach, slow burns, SITEarlyWarning, platform health | next working day | within the week |

## Commands

```bash
OPTOK=deploy/k8s/overlays/kind/.secrets/operator-token; M=http://127.0.0.1:18080
sit incidents list --url $M --token-file $OPTOK
sit incidents show INC-00012 --url $M --token-file $OPTOK
sit incidents ack INC-00012 --url $M --token-file $OPTOK --actor ayaan
sit incidents note INC-00012 "canary scaled to 0 by hand" --url $M --token-file $OPTOK
sit incidents classify INC-00012 true_positive --url $M --token-file $OPTOK
sit incidents resolve INC-00012 "SLIs normal for 10 windows" --url $M --token-file $OPTOK
sit kill-switch on --reason "automation misbehaving" --url $M --token-file $OPTOK
```

An operator-resolved incident is never reopened; a later alert opens a new incident, and the
action controller may act again for it ([../platform/SEMANTICS.md](../platform/SEMANTICS.md)
section 9).

## What counts as an incident here

Everything in the operating record is labelled: **drill** (an injected fault, by the drill
harness or by hand, with its scope and time), **operator error** (something the owner did to the
platform by mistake), or **organic** (nothing was injected). No incident in this repository came
from a user: all traffic is synthetic.
