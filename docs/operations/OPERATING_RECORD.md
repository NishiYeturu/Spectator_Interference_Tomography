# Operating record

What actually ran, when, and what happened. Every entry comes from the platform's own records
(the monitor's incident timelines and audit log, Prometheus series, service logs, drill
timelines) saved under `results/operations/` and `results/drills/`; times are UTC. The traffic
in every run below is **synthetic** (the platform's load generator), the environments are the
author's own sandboxes on one 2-vCPU machine, and nothing here is customer traffic or a
production outage. Injected faults are labelled as such.

This record is short because the operating history is short. It does not claim uptime it
did not observe.

## Run 1: Docker Compose stack with a real CPU-served model, 2026-11-07 03:40-04:08

Environment: `deploy/compose` (monitor, gateway, two llama.cpp servers running
SmolLM2-360M-Instruct Q8 on one CPU each, Prometheus, Alertmanager, Grafana), image `sit:dev`
built from this repository. Load: `sit loadgen`, Poisson, 0.5 requests/s, 24 output tokens.
Evidence: `results/operations/compose-2026-11-07/` (incident timelines, audit log,
Prometheus series of the run, monitor status, logs); dashboards captured from this run in
`docs/platform/screenshots/compose/`.

| Time | Event | Source |
|---|---|---|
| 03:44 | stack started; first streamed completion through the gateway ("Paris") | shell, gateway |
| 03:45 | load started | loadgen |
| 03:47 | **finding 1:** `TelemetryLoss` fired on `chat/stable` (20.8% of finished requests "without TTFT"). Cause: the load generator's prompt (`"yyy..."`) made the model stop at once; zero-token completions have no first token and were wrongly counted as missing telemetry. Fixed in the engine (no TTFT applies to a zero-token completion) and the load generator (ordinary prompts); regression test added | monitor alerts, `/v1/streams`, Prometheus |
| 03:47 | INC-00001 opened on `chat/stable` (TTFT burn, ticket) from start-up slowness while the alert windows were young | incident timeline |
| 03:51 | monitor and gateway restarted with the fixes; the monitor recovered from its final checkpoint (journal sequence 286, nothing to replay, 6 ms) | monitor log |
| **03:52:48** | **injected fault:** the canary server throttled to 0.05 CPU (`docker update --cpus`) | shell |
| 03:54:30 | INC-00002 opened on `chat/canary`: TTFT and latency burn (tickets), then availability burn (page, 6 h / 30 min rule) | incident timeline |
| 03:54:30 | `rollback-canary` evaluated in **dry_run**: "would set routing weights to canary 0, stable 4" (nothing changed) | audit log record 1 |
| 03:55 | **finding 2:** the stable version degraded too (8 of 17 requests in one window shed with HTTP 429; TTFT p95 over 8 s): the canary's slow requests held every slot of the gateway's single shared admission limit. INC-00001 was raised to a page | `/v1/streams`, incidents |
| 04:03 | INC-00001 escalated (page not acknowledged within 15 minutes; nobody was on call) | incident timeline |
| **04:03:49** | fault removed (canary back to 1 CPU) | shell |
| 04:08 | stack stopped; evidence exported | shell |

Totals at the end: 3,288 lifecycle events applied, none duplicate, late, out of order or
refused; 24 windows closed since the last restart; 2 incidents; 1 audited action (dry run).

What changed because of it: finding 1 above; finding 2 led to per-backend admission limits
(bulkheads) in the gateway, with a test that a slow backend can no longer starve another
(`tests/test_ops_service.py::test_bulkheads_keep_a_slow_backend_from_starving_another`).

What it did not show: the SIT detector (none was configured in this run), automatic
mitigation (dry run only), and anything about multi-day behaviour.
