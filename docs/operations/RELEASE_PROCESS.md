# Release process

How a change reaches a running environment. Each stage names the command or workflow that
performs it and what it checks; nothing is promoted that has not passed the stage before.

```
change on a branch
  -> pull request: CI (.github/workflows/ci.yml)
  -> merge to main (the owner; branch protection, below)
  -> local integration environment: kind (scripts/local/kind-up.sh), drills that touch the change
  -> version tag vX.Y.Z (the owner)
  -> release workflow (.github/workflows/release.yml): CI again, then publish
  -> staging: deploy workflow (.github/workflows/deploy.yml, environment "staging")
       smoke test (sit probe) and SLO gate (sit slo-gate) -> automatic rollback on failure
  -> production: the same workflow, environment "production", after review
```

**Status, stated plainly.** The CI, release and deploy workflows are written, pinned and linted
(actionlint), and every check they run has been run locally with the same commands
(`scripts/ci/*`; results in [../engineering/CI_LOCAL_RUN.md](../engineering/CI_LOCAL_RUN.md)). They have **not run on GitHub**:
GitHub Actions is disabled for this repository by a billing block on the account (the owner can
lift it). There is no staging or production GKE environment (no authorized project or budget),
so the release and deploy workflows have never executed. The local kind environment is real
and is where every stage below the pull request was exercised.

## 1. Pull request

`ci.yml` runs on every pull request with read-only permissions and no secrets: formatting, lint,
strict type checks, the test suite on Python 3.10-3.13 (unit, property, regression, API and
service integration tests, the mathematical checks), the smoke reproduction of the paper's
results, the slow reproduction on 3.12, the GPU harness against the fake engine, the dependency
floors; the platform job (generated rules, Alertmanager configuration and dashboards up to date;
`sit validate` on every configuration; promtool rule tests; amtool; kubeconform and the manifest
cross-reference checks on both overlays); Terraform fmt and validate; the container build with
a vulnerability scan (Trivy, fails on fixable HIGH/CRITICAL) and an SBOM; the security job
(gitleaks over the history, pip-audit on the locked service dependencies, bandit, actionlint);
relative-link checks on the documentation. Every third-party action is pinned to a commit SHA.

## 2. Merge

Recommended branch protection for `main` (the owner sets it; Settings, Branches): require a pull
request, require the CI checks above to pass, require linear history, forbid force pushes and
deletion, and include administrators. Nothing in this repository changes those settings.

## 3. Local integration

```bash
docker build -f deploy/docker/Dockerfile -t sit:dev .        # or let kind-up build it
MODEL_DIR=/path/to/models KIND_NETPOL=kube-router scripts/local/kind-up.sh
scripts/local/netpol-test.sh                                  # NetworkPolicies enforced
python3 scripts/drills/drill.py run <drill>                   # the drills the change touches
```

`kind-up.sh` reloads a changed `sit:dev` and restarts the workloads that run it.

## 4. Version and tag

Bump `version` in `pyproject.toml`, add a `## [X.Y.Z]` section to `CHANGELOG.md` (the release
notes are taken from it, and the release fails without one), merge, then tag the merge commit
`vX.Y.Z` and push the tag. Tags are created only by the owner.

## 5. Release workflow

Runs the full CI, checks that the tag matches the package version, then publishes: the sdist and
wheel with `SHA256SUMS`; the image `ghcr.io/<owner>/sit-2:vX.Y.Z` (referenced by digest from then
on) with an SPDX SBOM and build-provenance attestations (Sigstore, through GitHub's OIDC) for the
image and the distribution files; `sit-manifests.yaml` rendered with the digest; a GitHub release.
Verify an image's provenance with `gh attestation verify oci://ghcr.io/<owner>/sit-2@<digest>
--owner <owner>`.

## 6. Deploy workflow

Started by hand with the environment and the released digest. The environment's protection rules
(required reviewers) gate it; it authenticates to Google Cloud through workload identity
federation (no stored keys), copies the released image unchanged into Artifact Registry, applies
the gke overlay's namespaced objects pinned to that digest (`scripts/cloud/deploy-gke.sh
promote`), waits for the rollouts, then runs `sit probe` and `sit slo-gate` for `gate_minutes`.
If any step fails, a rollout never becomes ready, or the run is cancelled, it rolls every
workload back (`kubectl rollout undo` on the gateway, both model servers and the monitor) and
fails. Its identity (`sit-deploy`, created by the Terraform) cannot change RBAC, so the
cluster-scoped objects (Namespace, ClusterRoles and bindings, PriorityClass) are applied by the
owner with `BOOTSTRAP=1 scripts/cloud/deploy-gke.sh build`, and a routine deploy stops if they
differ from the cluster's.

## Changing the model server (canary)

The model version is the `llm-canary` Deployment's image (and its model image). Change it alone,
let the gateway send it its share of traffic (weight 1 of 5), and watch it with
`sit slo-gate --streams chat/canary`. Promote by giving `llm-stable` the same images; roll back
by scaling the canary to 0 (the `rollback-canary` action does this automatically when enabled).
[ROLLBACK.md](ROLLBACK.md) has the commands.

## Configuration changes

SLOs, alert thresholds and action policies are files (`deploy/config/`). Validate
(`sit validate`), regenerate the rules and dashboards (`sit gen ...`; CI fails if they are stale),
deploy the ConfigMap, then `POST /v1/config/reload`: the monitor validates the configuration,
SLOs and action policy together and applies all or nothing (`ConfigReloadFailed` otherwise).
Bump `revision` on every change; the audit log records action policy changes.
