# Review 10: security and platform engineering (internal AI review)

## 1. Scope and what I examined

Read: `docs/security/*`, `results/security/*.json`, the relevant `src/sit/ops/*.py` modules, `src/sit/checkpoint.py`, `deploy/{config,k8s,compose,docker,terraform}/**`, `.github/workflows/*.yml`, `.gitleaks.toml`, `scripts/local/*.sh`, `scripts/cloud/deploy-gke.sh`, `tests/test_ops_authz.py`, `tests/test_ops_actions.py`. Static review only: I executed no attack, test or scanner (board rules).

Checked and found sound: token comparison (`hmac.compare_digest`, so only the length can leak); pull-request token exposure (no `pull_request_target`, read-only tokens, every action SHA-pinned); path traversal from network input; code execution through the checkpoint allowlist (no gadget found); the image build (hash-locked, digest-pinned, non-root).

## 2. Major defects

**M1. Unauthenticated memory exhaustion of the gateway.**
- `h_proxy` parses the whole body (up to 1 MiB) before admission (`gateway.py:233-240, 258, 449`) and keeps it referenced while queued.
- 2 backends × (4 active + 32 queued) (`gateway/deployment.yaml:46`) holds about 72 bodies. `{"a":[{},{},…]}` expands about 20× in CPython: over 1 GB against 512 MiB (`:55`). Occupy the slots with slow generations, then fill the queues.
- D1 (line 64) claims admission bounds a flood; it bounds concurrency, not memory.

**M2. An ingest-token holder can open incidents and run the action controller.**
- Gateway pods and Alertmanager share one `ingest-token` (`gateway/deployment.yaml:44,78`; `alertmanager.yaml:42`; `alertmanager.yml:49-52`), and the deployed config takes incidents from the webhook (`sit.yaml:34`).
- `POST /v1/alertmanager` passes attacker-chosen stream, severity and alert names to the controller (`service.py:612-639`), matching any trigger.
- Open incidents are never trimmed (`incidents.py:118-122`). Dry-run, observe and no-op executions run before the rate limit (`actions.py:589-608`), so each forged group key costs one Kubernetes API read and one fsynced audit write, unbounded.
- With any action in `enforce`, a compromised gateway scales the canary or batch tier within policy bounds. S2 (line 57) says only "can open incidents".

**M3. Monitor memory, disk and recovery are not bounded (D2, line 65, is not met).**
- (a) Shipped caps allow 10,000 streams × 100,000 in-flight records, about 10⁹ (`sit.yaml:12-14`), against 1 GiB (`statefulset.yaml:41`).
- (b) The body is parsed before the 10,000-record check (`service.py:557-571`).
- (c) Webhook payloads up to 4 MiB are journaled verbatim (`:623, 398`) on a 1 GiB volume.
- (d) Service-side stream state is never pruned (`:241-243, 417-424`). The export keeps the first 200 streams by name (`:171,197`; `sit.yaml:49`), so streams named `chat/000…` evict `chat/canary` and `chat/stable` from `/metrics`. `sit_slo_events` is uncapped (`:200`).
- (e) Records are journaled before being applied (`:398-400`), and replay has no error handling (`state.py:171-173`). A webhook with `"groupLabels":[1]` (`replay.py:31`), or an `ack` of a missing incident (`incidents.py:190-194`), is journaled, then raises. A crash before the next checkpoint (e.g. the OOM in (a)) leaves the monitor unable to start.

**M4. Automation guardrails are weaker than documented.**
- The API kill switch is in memory only (`actions.py:136-137`; `service.py:725`) and is not restored by `_recover` (`actions.py:519-540`). Any restart silently re-arms automation.
- The ConfigMap path waits for kubelet volume sync, not "at once" (`:11-12`).
- `Authorization.scope` is only checked for non-emptiness (`:163`) and is never compared with the target. There is no maximum validity.
- `by` and every operator `actor` are free text (`service.py:701-702,727,736`), so THREAT_MODEL row R1 (line 61) rests on self-asserted strings and one shared token.

**M5. The gateway admin surface is not isolated and not least-privilege.**
- `/metrics` on the client port (`gateway.py:441-462`; `networkpolicies.yaml:10-17`) exports weights, admission limits and `sit_gateway_fault_injection` (`:170-179`): the state F9 (FINDINGS line 35) claims to protect. `/admin` shares that port, so it cannot be "cluster-internal".
- One token unlocks routing plus `error_rate` 1.0 and `drop_telemetry` 1.0 (`:137-140`), with no expiry or audit record (`:437`).
- No token length check (`:189-190`; the monitor requires 16 bytes, `service.py:95-101`). An empty file yields `b""`, which a token that `str.strip()` empties (e.g. a non-breaking space) matches; parser behaviour unverified.

**M6. Tamper evidence and backups are overstated (T1 and T2, lines 58-59).**
- The audit chain is an unkeyed SHA-256 chain (`actions.py:88-90`). A volume writer can rewrite all of it, not just truncate the tail. The only tamper test edits without recomputing the chain (`test_ops_actions.py:159-173`).
- Forged `applied` records with future timestamps block every enforced change (`actions.py:554-561`).
- The journal and the backup manifest are unauthenticated (`backup.py:118-138`); only the pickle is HMAC'd.
- Backups stay in the same namespace (`cronjobs.yaml:107-118`).
- No code writes to the cloud bucket, yet its writer identity is bound to `sit/monitor` (`main.tf:145-163`; `overlays/gke/kustomization.yaml:32-36`).

**M7. Privileged release and deploy jobs install unpinned code (E4, line 70, holds only for the image).**
- `deploy.yml` obtains cloud and cluster credentials (`:57-65`), then runs `pip install -e ".[service]"` with floor-only ranges (`:69`).
- It later copies the operator token to disk (`:88-90`). On redeploys, `deploy-gke.sh:61-68` also writes every secret to the runner.
- `release.yml` builds with unpinned `setuptools>=68` while holding write permissions and `id-token` (`:131-135,149-153`). That build runs before the attestation, which would then sign a tampered artifact.
- The deploy identity is not in Terraform (`outputs.tf`), so its privileges cannot be reviewed.

**M8. Excess cluster privilege for Prometheus.**
- It has cluster-wide `get nodes/proxy` (`prometheus.yaml:14-16`). Public research reports pod command execution through the kubelet's WebSocket exec with `get` alone; I did not verify this here.
- It runs `--web.enable-lifecycle` (`:102-103`), which exposes an unauthenticated `/-/quit` to Grafana and monitor pods (`networkpolicies.yaml:46-57`).
- THREAT_MODEL calls this "minimal RBAC" (lines 67, 97).

## 3. Minor defects

- No token configured means fail-open: `_authorized` returns True (`service.py:537-539`), silently opening ingest, the webhook and five reads. Tests always configure tokens (`test_ops_authz.py:37-97`).
- Client-chosen `X-Request-Id` (`gateway.py:231-232`) collisions are dropped as duplicates (`engine.py:328-332,355-358`), hiding a client's requests from the monitor.
- `/v1/audit?n=0` returns the whole log (`service.py:744-745`); malformed bodies, 4,300-digit integers and deep nesting give 500s.
- `/v1/backup` builds synchronously in memory; `?outputs=1` is unbounded (`service.py:759-763`).
- Restore: unlimited 2 GiB members, archive read twice; `$` accepts trailing newlines (`backup.py:46-48,98-115,164-165`).
- Checkpoint filename sequence numbers are not MAC-covered, so a volume writer can pin an old checkpoint; recovery catches four exception types only (`state.py:98-103,160-165`).
- A damaged last audit line blocks startup (`actions.py:82-84`).
- CLI clients forward `Authorization` across redirects; F1 checks the first hop only (`cli.py:27-35,90-93`).
- Secrets are 0644 in a 0711 directory (`make-secrets.sh:8,14`), so any local user can read them; compose mounts every secret into every service (`docker-compose.yaml:56,67,112,129`).
- NetworkPolicy identity is a pod label; the observability rule is a sources×ports cross-product (`networkpolicies.yaml:38-57`); `kind-up.sh` defaults to non-enforcing kindnet and never runs `netpol-test.sh` (`:103-106`).
- The gitleaks allowlist is line-scoped (`.gitleaks.toml:9-11`) and one allowlisted file is a single line.
- Any writer can tag any commit `v*` for an attested release; no in-cluster TLS.

## 4. Missing technical evidence

- Raw Trivy output: `trivy-sit-image.json` is a hand-written summary.
- A Checkov rescan after F22: `checkov-k8s.json` (22:38:44) predates the probe edits (22:39:53) and still lists them.
- `netpol-test.sh` output.
- Any load or fuzz test of `/v1/events`, `/v1/alertmanager` or gateway bodies at the configured limits.
- A restart-after-rejected-record test.
- The CI platform's environment protection rules and the deploy identity's roles.

## 5. Reproducibility concerns

Trivy and Checkov claims cannot be re-derived from the committed outputs. FINDINGS reports 9,844 bandit lines; `bandit.json` reports 9,863. NetworkPolicy enforcement on kind depends on an opt-in variable.

## 6. Security or operational risks

Worst chain: a compromised gateway plants a poison record, fills the volume and incident table with webhooks, then floods events until the monitor is OOM-killed; it cannot restart, and the unpersisted API kill switch re-arms. Separately, unauthenticated clients can OOM gateways (M1). Dry-run limits M2 to load; one `enforce` edit makes it a scaling attack.

## 7. Concrete remediation requirements

- **R1** Release parsed bodies before admission waits, and cap in-flight body bytes per gateway.
- **R2** Use separate ingest and webhook tokens, each rejected on the other endpoint.
- **R3** Add global caps (in-flight records, open incidents, journal bytes, webhook size) that raise alerts when hit. Prune service-side stream state. Make the export cap unable to evict configured streams, and cap `sit_slo_events`.
- **R4** Validate before journaling, or quarantine failing records during replay. A well-formed journal must never block startup.
- **R5** Persist the API kill switch and restore it at startup, failing to engaged if it cannot be read.
- **R6** Enforce authorization scope against the target, set a maximum validity, and bind each actor to a credential.
- **R7** Move `/metrics` and `/admin` to a separate port. Use a separate fault token, with a TTL and an audit trail. Require tokens of at least 16 bytes.
- **R8** Key the audit chain, sign backup manifests, store backups outside the namespace with write-once retention, and move the cloud identity to the backup job.
- **R9** Use hash-locked installs in deploy and release, run them before any credential step, and define the deploy identity in Terraform per environment.
- **R10** Scrape kubelets through `nodes/metrics`, scope discovery to the `sit` namespace, and drop `--web.enable-lifecycle`.
- **R11** The monitor refuses to start without tokens unless an explicit insecure flag is set.
- **R12** Correct D1, D2, S2, T1, E1, E4 and F9.

## 8. Verification tests I would require

- **V1** 72 concurrent 1 MiB expanding bodies, slots busy: gateway RSS below its limit.
- **V2** The webhook returns 401 for the gateway's token.
- **V3** 10⁴ forged groups: incident cap holds; executor reads per hour within the limit.
- **V4** 10-minute flood at the caps: RSS below 80% of the limit; `chat/0xx` streams leave `chat/canary` in `/metrics`.
- **V5** Ack `INC-99999`, SIGKILL before a checkpoint: the monitor restarts and serves.
- **V6** Engage the API kill switch, restart: still engaged; `enforce` blocked.
- **V7** A mismatched scope is downgraded; over-long validity is rejected.
- **V8** Client-port `/metrics` has no weight or fault series; an empty admin token stops startup.
- **V9** A chain recomputed without the key fails `sit audit verify`.
- **V10** Workflow installs use `--require-hashes`; a staging OIDC token cannot assume the production identity.
- **V11** `kubectl auth can-i get nodes/proxy --as=system:serviceaccount:sit:prometheus` returns `no`; `/-/quit` from the monitor pod is blocked.
- **V12** A monitor without an `auth` section exits non-zero.

## 9. Residual uncertainty

- Memory figures are CPython estimates; nothing was executed.
- Not verified: whether the HTTP parser passes non-breaking spaces in headers, and the `nodes/proxy` exec escalation.
- SHA pins were not checked against upstream.
- Environment protection and the deploy identity live outside the repository.

## 10. Verdict

**Accept with required changes.** Several controls are well built: the fail-closed gateway admin check, MAC verification before unpickling, a narrow unpickler allowlist, scale-only monitor RBAC, the restricted Pod Security Standard, a hash-locked image, and SHA-pinned actions. The defects are fixable without redesign. But the security documents overstate seven claims (THREAT_MODEL D1, D2, S2, T1, E1, E4; FINDINGS F9). Unauthenticated clients can OOM the gateway, an ingest token reaches the action controller, and the kill switch silently disengages on restart. Acceptance depends on R1 through R12 and their tests passing. Until then the security documents should not be cited as describing the platform.
