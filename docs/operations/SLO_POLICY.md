# SLO policy

The service-level objectives live in one file, `deploy/config/slo.yaml` (validated by
`sit validate`, revisioned; bump `revision` on every change). The monitor's burn-rate alerts and,
through `sit gen prometheus-rules`, Prometheus's are generated from it, so the two cannot drift.

## Objectives (28-day rolling period, every `chat/*` stream)

| SLO | SLI: good / valid | Objective | Budget |
|---|---|---|---|
| `availability` | completed / (completed + server errors + timeouts + admission rejections) | 99.5% | 0.5% of valid requests (about 3.4 hours of total outage in 28 days at constant traffic) |
| `ttft` | completed streaming requests whose first token arrived within 2 s / valid; timeouts count as slow | 95% | 5% |
| `latency` | requests completed within 10 s end to end / valid; timeouts count as slow | 95% | 5% |

Excluded from every SLI: client errors (4xx) and client cancellations, as documented
non-service outcomes. A request whose telemetry is incomplete is **missing**: reported
(`sit_slo_events_total{result="missing"}`, `TelemetryLoss`) and excluded from the ratio under
`missing: exclude`, never counted as good. The configuration validator refuses an SLO that
excludes server errors. Definitions: [../platform/SEMANTICS.md](../platform/SEMANTICS.md)
section 2.

**Why these numbers.** They are the targets of a CPU-served 360M-parameter model on a shared
two-vCPU machine, chosen so that the drills can tell a healthy system from a degraded one; they
are not a claim about what a production LLM service should promise. Change them when the serving
hardware changes, and record why.

## Error-budget policy

| Budget consumed in the period | What changes |
|---|---|
| below 50% | normal: changes ship through the release process at any time |
| 50-100% | changes to the serving path need a rollback plan written in the change; drills that degrade the service move to the next period |
| above 100% (exhausted) | freeze: only fixes that reduce errors or latency, and rollbacks, until the 28-day budget recovers below 100%; a postmortem for the incident(s) that spent it |
| one incident spends more than 20% | postmortem required, whatever the total |

The budget consumed is on Grafana "2. SLOs and error budgets" and in
`sit_slo_budget_consumed_ratio{slo, stream}`.

**Drills spend budget.** Injected faults spend real budget on the streams they touch; the drill
records report how much. Drills are scheduled only while the budget consumed is below 50%, and
their incidents are classified `drill` so that they are counted apart from organic incidents in
the ownership report. Synthetic traffic is not customer traffic: in this repository every request
so far has come from the platform's own load generator, and the SLO numbers describe that
traffic only.

## Alerting on the SLOs

Multiwindow, multi-burn-rate alerts as in the SRE Workbook; the four rules, their severities and
the time they take to fire are in [../platform/ALERTS.md](../platform/ALERTS.md). Fast signals
(`ServiceUnavailable`, `HighErrorRate`, `TailLatencyBreach`, the SIT early warning) complement
them where the budget arithmetic is slow.

## Review

Every 28 days (or after an exhausted budget): attainment and budget per SLO and stream, the
incidents and their classification, alert quality (pages that needed action, pages that did
not, incidents found by a human first), whether the objectives still match what users need, and
the reliability risks. The record goes into `docs/operations/reviews/`.
