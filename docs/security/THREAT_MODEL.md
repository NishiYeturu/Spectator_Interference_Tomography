# Threat model

Scope: the operations platform (gateway, monitor, action controller, the observability stack,
the Kubernetes manifests, the Terraform, the CI/CD workflows) as deployed on the local kind
cluster, and as it would be deployed on GKE. The research code is a library run by its user on
their own data and is out of scope except as a dependency of the platform. This is the
project's own analysis; no professional security audit or penetration test has been done.

## Assets

| Asset | Why it matters |
|---|---|
| The serving path (gateway, model servers) | availability of the service |
| The monitor's state: journal, checkpoints, audit log | the record of incidents and automated actions; a checkpoint is unpickled on recovery |
| The action controller's ability to scale Deployments | a hijacked controller could take the service down |
| Tokens: ingest, operator, gateway admin, checkpoint key, Grafana admin password | each unlocks one of the above |
| Telemetry: request lifecycle events, window outputs, traces, logs | request ids, timings, token counts, stream names; **no prompt or completion text is recorded anywhere** |
| The supply chain: images, Python dependencies, GitHub Actions, the release workflow's permissions | a compromised build is a compromised platform |
| Cloud identities (GKE, Artifact Registry, the backup bucket, the deploy identity) | cost and data exposure (GKE not deployed) |

## Trust boundaries and interfaces

```
 [clients] --HTTP:8000--> [gateway] --HTTP:8080--> [llama.cpp x2]
                              |  NDJSON + ingest token          (no auth; reachable only from
                              v                                  the gateway and Prometheus)
 [Prometheus] --scrape--> [monitor :8080] <--webhook + webhook token-- [Alertmanager]
      |                        |  operator token: status, incidents, actions, reload, backup
      v                        v
 [Alertmanager] <--v2 API-- [monitor]  --SA token, scale subresource--> [Kubernetes API]
 [Grafana :3000] (anonymous Viewer; admin password from a Secret)
 [GitHub Actions] --OIDC--> [GCP] (deploy workflow only; protected environments)
```

| Interface | Exposure | Authentication | Authorization |
|---|---|---|---|
| gateway `POST /v1/(chat/)completions` | public (the service) | none (the service has no user accounts) | per-backend admission limits bound the cost of a request flood |
| gateway `/admin/*` (routing, admission, faults) | cluster-internal | admin bearer token, compared in constant time; **no token configured = admin API closed** | the token holder may change routing and fault hooks within validated bounds |
| gateway `/metrics`, `/healthz`, `/readyz` | cluster-internal | none | read-only, no request content |
| monitor `POST /v1/events` | gateway pods only (NetworkPolicy) | ingest token | append-only, validated per record (schema, sizes, stream patterns, `max_future`, per-stream limits) |
| monitor `POST /v1/alertmanager` | Alertmanager only | webhook token (Alertmanager's `credentials_file`), distinct from the ingest token and refused on every other endpoint | creates and updates incidents |
| monitor `GET /v1/status`, `/v1/streams`, `/v1/incidents[/id]`, `/v1/audit`, `/v1/backup`; `POST` incident operations, kill switch, approvals, reload | operators (port-forward), CronJobs | operator token | full operator control; reload validates everything first |
| monitor `/metrics`, `/healthz`, `/readyz` | Prometheus, kubelet | none | read-only |
| llama.cpp `:8080` | gateway and Prometheus only | none | NetworkPolicy is the control |
| Grafana `:3000` | operators (port-forward) | anonymous viewer; admin password | dashboards are read-only provisioned |
| Kubernetes API (from the monitor) | in-cluster | ServiceAccount token | Role: `get`/`patch` on `deployments/scale` and `get` on `deployments` (to verify a change by the pods that exist and are available) of `llm-canary` and `batch-cpu` only |
| GitHub Actions to GCP | internet | GitHub OIDC token, workload identity federation | repository name, owner's numeric id and ref must match; environments with required reviewers |

The authorization matrix of both HTTP APIs is a test (`tests/test_ops_authz.py`: every protected
endpoint refuses no token, a wrong token and the other role's token).

## Threats and mitigations (STRIDE)

| # | Threat | Mitigation | Residual risk |
|---|---|---|---|
| S1 | A pod in the cluster posts forged telemetry to hide an outage or fake one | ingest token; NetworkPolicy allows only gateway pods; records are validated and conflicting phases counted | a compromised gateway can lie; the conventional path (Prometheus scraping the gateway) is independent of the monitor's data |
| S2 | Forged Alertmanager webhook opens incidents and triggers actions | the webhook needs its own token, which only Alertmanager mounts (the gateways' ingest token is refused there, and the monitor refuses to start if the tokens are equal); payloads are validated before they are journaled; actions are bounded, rate-limited and dry-run by default | whoever holds Alertmanager's token, or can make Alertmanager fire (by writing metrics Prometheus scrapes), can open incidents; there is no cap on open incidents yet (review 10, R3) |
| T1 | Tampering with the audit log to hide an action | hash chain, verified by `sit audit verify`; append-only writes | the chain is not keyed: anyone who can write the volume can rewrite the whole log consistently, not only truncate it; only a copy kept elsewhere (a backup outside the namespace, not yet set up) would show it (review 10, M6) |
| T2 | A malicious checkpoint executes code when unpickled | checkpoints carry an HMAC under a separate key (refused if it does not verify) and are unpickled with an allowlisting unpickler (`sit.checkpoint._Unpickler`); backups are refused unless every member matches the manifest | an attacker with both the volume and the checkpoint key |
| T3 | Path traversal or links in a restored backup | only named members, regular files, written by name (`tests/test_ops_backup.py`) | |
| R1 | An automated change nobody can attribute | every decision audited with the incident, action, mode, target and authorization | `by` and operator `actor` names are self-asserted text behind one shared operator token (binding each actor to a credential is open). An authorization may list its `targets`, and then covers nothing else; one without `targets` still covers every target in its policy, and its free-text `scope` is checked only for being present. Every authorization lasts at most 7 days (review 10, M4 and R6) |
| I1 | Telemetry leaks user data | no prompt or completion text is stored, logged, traced or exported; only timings, counts and ids | stream names are configuration |
| I2 | Operational data (incidents, notes, routing, drill state) readable by any pod | operator and admin tokens on every read endpoint (found and fixed by the authorization matrix: reads were open) | `/metrics` stays open by design |
| D1 | Request flood exhausts the model servers or the gateway | bulkheads (per-backend concurrency and queue), queue timeout, 429 with `Retry-After`; bodies at most 256 KiB and 32 MiB held in total, the parsed copy dropped before queueing (`1fd13e2`); HPA within bounds | admission bounds concurrency, and the body caps bound the gateway's memory; there is no per-client rate limiting (no client identity) |
| D2 | Telemetry flood exhausts the monitor | body size limit (413), per-stream and global in-flight caps, stream-count cap, bounded queue with 429 backpressure, cardinality cap on exported series; inputs validated before the journal, so none can block recovery (`c7ec2a9`) | partly met: held request records are capped at 500,000 over all streams, deduplication ids at 1,000,000 (review 02, R3), streams at 2,000; open incidents at 1,000 (refusals page as `IncidentsRefused`), each incident's timeline at 2,000 entries, webhook bodies at 1 MiB, exported streams at 200 with the configured streams first, and the service forgets retired streams (review 10, R3). A full queue answers 429 before a batch is parsed (review 04, R5). Refusals at these bounds raise `MonitorAtCapacity`. Not bounded: the journal's size between checkpoints (it grows with the input rate; `StateVolumeFillingUp` projects the volume). An ingest-token holder can still fill the bounds and so starve legitimate streams of capacity: the bounds protect the process, not fairness between streams |
| D3 | The automation itself takes the service down | `dry_run` by default; bounds and steps; rate limit and cooldown; kill switch; verification with rollback; never restarts on latency | an authorized `enforce` policy with wrong bounds |
| E1 | The monitor's ServiceAccount is abused | Role limited to two named Deployments' scale; only the monitor, Prometheus and kube-state-metrics mount a token, each bound to its own minimal role (`automountServiceAccountToken: false` everywhere else) | Prometheus's role is cluster-wide for discovery and kubelet scraping (review 10, R10: scoping it to the namespace and scraping through `nodes/metrics` is open); on GKE the monitor's ServiceAccount is bound to the backup bucket's writer although no code in it writes there |
| E2 | Container escape or privilege escalation | non-root, read-only root filesystem, no privilege escalation, all capabilities dropped, `RuntimeDefault` seccomp, Pod Security Standard `restricted` enforced on the namespace; no pip in the runtime image | the kube-router add-on is privileged (it programs iptables; local kind only) |
| E3 | A pull request steals deployment credentials | no secrets on `pull_request`; deploy and release run only on tags or manual dispatch with write access; OIDC instead of stored keys; actions pinned by SHA; `persist-credentials: false` | an owner who approves a malicious change |
| E4 | A compromised dependency or base image | the service image: hash-locked Python dependencies, digest-pinned base, Trivy and pip-audit; SBOM and provenance attestations on release | holds for the image only: the deploy workflow installs the package with floor-only version ranges after it has obtained cloud credentials, and the release workflow builds with an unpinned setuptools while it holds write and token permissions (review 10, M7; open); unfixed OS CVEs in Debian 12 (below) |

## Data retention

| Data | Where | Retention |
|---|---|---|
| journal | monitor volume | compacted behind the oldest kept checkpoint (minutes) |
| checkpoints | monitor volume | newest 3 |
| audit log | monitor volume, backups | unbounded (small: one line per decision) |
| window outputs | monitor volume | unbounded; rotate or delete by hand (measured: about 2 KB per stream and minute, with alert transitions) |
| backups | `monitor-backups` volume | newest 48 (two days hourly) |
| metrics | Prometheus volume | 7 days |
| traces | Collector debug log only (no trace store on Kubernetes) | container log rotation |
| logs | container runtime | node log rotation |

## Failure modes with security impact

The action controller fails closed: an unreadable target, a failed write, an expired
authorization, an authorization that does not list the action's target, or an engaged kill
switch means no change. The gateway's admin API with no token configured is closed, not open. The
monitor refuses to start without an ingest and an operator token unless its configuration says
`auth.allow_unauthenticated: true` (only the loopback demo does), and refuses to start rather
than skip journal damage.
A configuration reload is all or nothing. Kubernetes API denial is recorded and leaves the
incident to a human (drill C4).

## Kubernetes controls (Part 14 checklist)

| Control | Status |
|---|---|
| minimal RBAC | monitor: scale of two Deployments; kube-state-metrics: list/watch; Prometheus: discovery and metrics proxy; nothing else has a token |
| non-root, read-only root, minimal capabilities, seccomp | every container (Grafana runs as the image's uid 472) |
| resource requests and memory limits | every container; CPU limits deliberately absent on the serving path (throttling would add latency) |
| NetworkPolicies | default-deny ingress plus explicit flows; enforcement verified (`scripts/local/netpol-test.sh`, 8/8) |
| egress control | **not restricted** (DNS, the API server and the model image are needed; no egress policy written) |
| secret references | Secrets mounted as files with only the needed keys, mode 0440 + fsGroup; never in env or args |
| administrative operations | operator token; kill switch; reload validated; backups and restores by named commands |

## Supply chain (Part 14 checklist)

| Control | Status |
|---|---|
| least-privilege workflow permissions | `contents: read` by default; write scopes only in the release and deploy jobs |
| pinned actions | every action pinned to a commit SHA (tags in comments) |
| dependency checks | pip-audit on the locked service and build dependencies |
| secret scanning | gitleaks over the full history |
| container scanning | Trivy (CI fails on fixable HIGH/CRITICAL) |
| static analysis | ruff, mypy `--strict`, bandit |
| lockfiles | `deploy/docker/requirements-*.lock` (hashes), `.terraform.lock.hcl`, digest-pinned images |
| SBOM | SPDX from the release and CI images (anchore/sbom-action); CycloneDX available locally (`cyclonedx-py`) |
| provenance | build-provenance attestations for the image and the distribution (release workflow) |
| OIDC cloud access | workload identity federation, no stored keys |
| branch protection | guidance in [../operations/RELEASE_PROCESS.md](../operations/RELEASE_PROCESS.md); not configured by this work |
| OpenSSF Scorecard | reviewed as a checklist (pinned dependencies, token permissions, dangerous workflows, branch protection, SAST, signed releases); the Scorecard action itself was not added, since it needs Actions to run and publishes results publicly |

Findings of the scans and what was done about each: [FINDINGS.md](FINDINGS.md).
