# Security policy

## Scope

- **The library (`src/sit`, except `sit.ops`)** is observe-only: it reads latency measurements and
  emits alerts. It changes nothing in the systems it watches.
- **The platform (`src/sit/ops`, `deploy/`)** is not observe-only. Its action controller can
  scale two named Kubernetes Deployments and set the gateway's routing weights, but only in
  `enforce` mode with a written authorization that names its targets and expires within 7 days;
  the committed policy keeps every action in `dry_run`, and a kill switch stops all changes.
  How it is protected, and what is not protected, is in
  [docs/security/THREAT_MODEL.md](docs/security/THREAT_MODEL.md); scan results and open findings
  are in [docs/security/FINDINGS.md](docs/security/FINDINGS.md).

No professional security audit or penetration test has been done. The security review in
`docs/reviews/10-security-platform.md` is an internal review by an AI system.

## Reporting a vulnerability

Please report suspected vulnerabilities privately through GitHub's private vulnerability
reporting (the repository's **Security** tab, then **Report a vulnerability**). Do not open a
public issue. You can expect an acknowledgement within 7 days.

## Supported versions

There has been no release since 0.1.0. Fixes land on the default branch; the latest commit there
is the only supported version.

## Running the platform safely

- Generate fresh secrets for every deployment (`scripts/local/make-secrets.sh`); never commit
  them (`deploy/**/.secrets` is ignored). The monitor refuses to start without its ingest,
  operator and webhook tokens, or when two of them are equal.
- Keep actions in `dry_run` until a drill has shown what an action would do, and authorize
  `enforce` for a bounded purpose and time.
- Expose the gateway's and the monitor's ports only inside the cluster; the NetworkPolicies in
  `deploy/k8s/base/` assume a CNI that enforces them.
