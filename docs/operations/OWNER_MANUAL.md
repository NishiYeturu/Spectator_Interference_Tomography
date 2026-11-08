# Owner manual

## What this service is

An owner-operated **demonstration and staging deployment** of the SIT operations platform: a
small LLM-serving system (two llama.cpp servers running SmolLM2-360M-Instruct on CPU, behind the
platform's gateway) with its monitoring, alerting, incident workflow and bounded mitigations
([../platform/ARCHITECTURE.md](../platform/ARCHITECTURE.md)). It runs on the owner's machines
(a local kind cluster; a Docker Compose stack). It has **no external users**: all traffic comes
from the platform's own load generator and drills, and nothing about it is a commercial
production service. A GKE environment is defined in code but has never been created.

| | |
|---|---|
| Owner | Ayaan Khan (repository owner, `ayaan-kk`) |
| Repository | <https://github.com/ayaan-kk/SIT-2> |
| Environments | `kind-sit` (local Kubernetes, namespace `sit`); Compose (`deploy/compose`); GKE (not created) |
| SLOs | [SLO_POLICY.md](SLO_POLICY.md) |
| Operating history | [OPERATING_RECORD.md](OPERATING_RECORD.md), and the generated [OWNERSHIP_REPORT.md](OWNERSHIP_REPORT.md) |

## Responsibilities

The owner answers pages (there is no rotation); keeps the error-budget policy; approves any
change of an action to `enforce` (an `authorization` block with name, date, scope, the targets
it covers and an expiry at most 7 days later);
runs the drills and the monthly reliability review; keeps the secrets; and decides what the
platform may cost.

## Starting, stopping, checking

```bash
# local Kubernetes
MODEL_DIR=/path/to/models KIND_NETPOL=kube-router scripts/local/kind-up.sh   # create or update
kubectl --context kind-sit -n sit apply -f deploy/k8s/testing/loadgen.yaml    # synthetic traffic
scripts/local/kind-forward.sh        # gateway :18000, monitor :18080, Prometheus :19090,
                                     # Alertmanager :19093, Grafana :13000 (admin / .secrets)
scripts/local/netpol-test.sh         # NetworkPolicies enforced
scripts/local/kind-down.sh           # delete the cluster (the monitor's state goes with it:
                                     # take a backup first, DISASTER_RECOVERY.md)

# Compose
docker compose -f deploy/compose/docker-compose.yaml up -d

# health
sit probe --gateway http://127.0.0.1:18000 --monitor http://127.0.0.1:18080 \
          --token-file deploy/k8s/overlays/kind/.secrets/operator-token
```

The model file (`smollm2-360m-instruct-q8_0.gguf`, 386 MB) is not in the repository;
`scripts/cpu_testbed/README.md` gives the download command and its expected SHA-256
(`48ab3034...0201`), and `deploy/docker/Dockerfile.model` packages it as an image.

## Where things are

| Thing | Where |
|---|---|
| Configuration (engine, SLOs, actions) | `deploy/config/`, mounted from the ConfigMap `sit-config-<hash>` |
| Secrets (ingest, operator, webhook and gateway-admin tokens, checkpoint key, Grafana password) | `deploy/k8s/overlays/kind/.secrets/` (git-ignored), Secret `sit-secrets-<hash>`; the monitor refuses to start without its three tokens, or if two of them are equal |
| Monitor state (journal, checkpoints, audit log, window outputs rotated by size) | volume `state-monitor-0`, mounted at `/var/lib/sit`; its disk budget and the monitor's memory bounds are in [CAPACITY.md](CAPACITY.md) |
| Backups | volume `monitor-backups`, CronJob `monitor-backup` (hourly) |
| Metrics | Prometheus (7 days or 3 GB); dashboards in Grafana, generated from `deploy/grafana/dashboards/` (the monitor's own limits: "9. Autoscaling and capacity") |
| Incidents and actions | the monitor's API (`/v1/incidents`, `/v1/audit`), its state volume |
| Drill records | `results/drills/` |
| Operating evidence | `results/operations/` |

## Scheduled operations

| Job | Schedule | What | Alert if it stops |
|---|---|---|---|
| `health-check` | every 5 min | `sit probe`: a completion through the gateway, monitor readiness and status | `ScheduledCheckFailing` (15 min) |
| `monitor-backup` | hourly at :17 | `sit backup`: consistent backup of the monitor's state, 48 kept | `BackupStale` (75 min) |
| checkpoints | every 60 s, in the monitor | engine state; journal compacted behind the oldest kept | `CheckpointStale` (10 min) |

## Operating rules

- Changes go through [RELEASE_PROCESS.md](RELEASE_PROCESS.md); configuration changes through a
  validated reload.
- With real users, drills only while the error budget consumed is under 50%; they are labelled
  in every record. On the local test cluster (synthetic traffic, less than the 30 days of history
  a budget needs) the consumed budget is mostly the drills' own and does not gate them; the
  ownership report says so next to the figures.
- Actions stay in `dry_run` unless an authorization naming its targets, with an expiry at most
  7 days away, is written for a specific purpose (so far: drills and experiment E1 on the local
  cluster only).
- Nothing is reported as uptime or usage that was not observed: the operating record lists only
  what the platform's own records show, with synthetic traffic and injected faults labelled.

## Reviews

Monthly (or after an exhausted budget), a reliability review under `docs/operations/reviews/`:
SLO attainment and budget per stream, incidents by classification, alert quality, drills run and
their verdicts, open risks, corrective actions. The first is
[reviews/2026-11-07.md](reviews/2026-11-07.md).

## Ownership evidence

`scripts/ops/ownership_report.py` generates [OWNERSHIP_REPORT.md](OWNERSHIP_REPORT.md) from the
running platform (Prometheus, the monitor's API and audit log, Kubernetes' rollout history, the
drill records): operation start and observed duration, availability and SLO attainment over the
period, request volume, error budget spent, incidents detected and how they were classified,
mitigations and recoveries, deployments and change failures, recovery times, manual
interventions, and the open reliability risks. It reports only what those sources contain.
