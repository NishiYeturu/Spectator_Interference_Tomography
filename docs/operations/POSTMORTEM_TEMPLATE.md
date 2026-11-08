# Postmortem: <short title>

Blameless: describe what the system and the people in it did and why it made sense at the time;
the goal is fewer and shorter incidents, not a culprit. Copy this file to
`docs/operations/postmortems/YYYY-MM-DD-<slug>.md`. Required for every page, for an exhausted
error budget, and for any incident that spent more than 20% of a budget ([SLO_POLICY.md](SLO_POLICY.md)).

| | |
|---|---|
| Incident(s) | INC-xxxxx (`sit incidents show INC-xxxxx`) |
| Classification | organic / drill / operator error (see [INCIDENT_RESPONSE.md](INCIDENT_RESPONSE.md)) |
| Severity | page / ticket |
| Streams and SLOs affected | |
| Start (first degradation) | UTC, from the gateway's metrics or the engine's windows |
| Detected (first alert) | UTC, alert name and source |
| Mitigated | UTC, what |
| Resolved | UTC |
| Time to detect / to mitigate / to resolve | |
| User-visible impact | failed requests, slow requests (TTFT over threshold), rejected requests: counts from `sit_gateway_requests_total` and `sit_slo_events_total` |
| Error budget spent | per SLO, from `sit_slo_budget_consumed_ratio` before and after |
| Automated actions | from the audit log: decisions, changes, verifications, rollbacks |
| Author, date | |

## Summary

Three or four sentences: what broke, who or what noticed, what fixed it.

## Timeline

Generated, not typed from memory: paste the incident's timeline (`sit incidents show`), the audit
records of the period (`GET /v1/audit`), and the relevant alert transitions; add operator actions
from the incident notes. Times in UTC.

| Time | Event | Source |
|---|---|---|

## Detection

Which signal fired first (SIT early warning, a fast signal, a burn rate, a platform alert)? How
long after the degradation began? Would a different signal have caught it sooner? Did anything
fire that should not have (false positives), or stay silent that should have fired?

## Response and mitigation

What was done, in order, and what each step was based on (runbook, dashboard, intuition). Did
the runbook hold? Did an automated action help, do nothing, or make it worse?

## Root cause and contributing factors

The chain of causes, as far as the evidence goes; say where it stops.

## What went well / what went badly / where we were lucky

## Corrective actions

| Action | Type (prevent / detect / mitigate / process) | Owner | Due | Tracking |
|---|---|---|---|---|

Each action is a change in this repository (code, configuration, runbook, test, drill) with a
link once it is made.
