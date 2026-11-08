# The CI workflow, run locally

GitHub Actions has never run on this repository: Actions are not available on the account
(AUDIT_V3 I17, an owner action). Until they are, every job of `.github/workflows/ci.yml` is run
by hand in the development sandbox before a push, with the commands below, and the outcome is
recorded here. This is not a CI run: the sandbox is not a clean runner, its Python and tool
versions are listed with each run, and nothing here proves the workflow file itself works.

| Job | What it runs | Local command |
|---|---|---|
| test | lint, type check, tests with the coverage gate, smoke reproduction, slow theory tests, GPU harness end to end | `make lint typecheck test reproduce-smoke test-slow test-e2e` |
| dependency-floors | fast tests at the oldest declared versions, Python 3.10 | needs a Python 3.10 interpreter with `requirements-floors.txt` (not in the sandbox) |
| reproduce-authoring | regeneration of the production analyses and Campaign B from raw data | `python -m pytest -m slow tests/test_reproduce_analyses.py` (needs the downloaded traces) |
| platform | generated files up to date, configurations validate, promtool and amtool, kubeconform and cross-references | `scripts/ci/check-generated.sh`, `sit validate deploy/config/*.yaml deploy/compose/actions/actions.yaml`, `scripts/ci/check-prometheus.sh`, `scripts/ci/check-k8s.sh` |
| terraform | format, init without a backend, validate | `terraform fmt -check -recursive`, `terraform init -backend=false -lockfile=readonly`, `terraform validate` |
| container | image build and smoke test | `docker build -f deploy/docker/Dockerfile .` and the smoke commands of the job |
| security | gitleaks over the history, pip-audit of the locked service dependencies, bandit, actionlint | `gitleaks git --redact .`, `pip-audit --strict --require-hashes -r deploy/docker/requirements-service.lock`, `bandit -q -r src -ll`, `actionlint` |
| docs | relative links resolve | `python3 scripts/ci/check_links.py` |

## Runs

(Each run lists the commit, the date, the tool versions and every job's result, including the
ones that were not run and why.)

### Run 1: `61c3241`, 2026-11-07 12:46-12:52 UTC

Python 3.13.18, ruff 0.17.3, mypy 2.4.1, pytest 9.1.1, coverage 7.17.1; the in-cluster load
generator scaled to 0 for the run. Only the first part of the `test` job ran.

| Step | Result |
|---|---|
| `make lint` | passed (ruff check and format check over src, tests, experiments, scripts) |
| `make typecheck` | passed (mypy strict, 47 source files) |
| `make test` | **failed**: 617 tests passed, none failed, 55 deselected (slow and end-to-end), but the coverage gate failed: 81.73% of the `sit` package against 90% (AUDIT_V3 I39). Lowest: `ops/promgen.py`, `ops/loadgen.py` and `ops/demo.py` 0%, `ops/cli.py` 45%, `ops/replay.py` 64%, `ops/fakeengine.py` 70%, `ops/config.py` 74%, `ops/service.py` 78% |
| other jobs | not run in this pass |

### Run 2: the tree committed as the next commit after `ffa7838`, 2026-11-07 14:05-14:16 UTC

Same tools as run 1; the local cluster paused. The `test` job's first three steps, then the
`platform` job's checks that need no cluster, and the link check.

| Step | Result |
|---|---|
| `make lint` | passed (232 files) |
| `make typecheck` | passed (mypy strict, 47 source files) |
| `make test` | 638 passed, 1 failed, 55 deselected; **coverage 91.69%, the 90% gate passed**. The failure was a new test's wrong expectation (`test_reload_refuses_an_unreadable_policy_and_keeps_a_removed_one_until_restart` looked for the message under the wrong key); fixed, and that file's reload and Alertmanager tests rerun alone: passed. Then the configuration revision was bumped (a string no test reads) and a link fixed |
| `scripts/ci/check-generated.sh` | passed: the Prometheus rules, the Alertmanager configuration and the dashboards are what the generator makes (after the I41 fix, unchanged) |
| `sit validate deploy/config/*.yaml deploy/compose/actions/actions.yaml` | passed (four files) |
| `python3 scripts/ci/check_links.py` | 5 broken links of 116 files: four point to `OWNERSHIP_REPORT.md` and `reviews/2026-11-07.md`, which are generated after the drills; one wrong path in RELEASE_PROCESS.md, fixed |
| promtool, kubeconform, terraform, container, security jobs | not run in this pass |

### Run 3: `530d1c4` (and the gitleaks fix in the commit after it), 2026-11-07 16:33-16:49 UTC

Python 3.13.18, ruff 0.17.3, mypy 2.4.1, pytest 9.1.1, coverage 7.17.1, actionlint 1.7.7,
Terraform 1.16.7, kubeconform (a development build), promtool and amtool from the digest-pinned
`prom/prometheus:v3.5.0` and `prom/alertmanager:v0.28.1` images, gitleaks (a build without a
version string), bandit 1.9.4 and pip-audit 2.10.1 (installed for this run in a scratch
environment). The local cluster kept running its synthetic load during the run.

| Step | Result |
|---|---|
| `make lint` | passed (232 files) |
| `make typecheck` | passed (mypy strict, 47 source files) |
| `make test` | first attempt at `adfa57b`: 643 passed, **2 failed**, both tests written against old behaviour: a CR-only SSE test whose fake server never finished its generation (since review 03, V1, the gateway reports such a stream as incomplete) and a start-up grace test that asserted the late-input series were absent (since I50 they exist at zero). Both tests updated (`530d1c4`); second attempt: **645 passed, none failed**, 55 deselected (slow and end-to-end), coverage 91.89%, gate 90% passed |
| `scripts/ci/check-generated.sh` | passed |
| `sit validate deploy/config/*.yaml deploy/compose/actions/actions.yaml` | passed (four files) |
| `scripts/ci/check-prometheus.sh` | passed: 86 rules; the 14 rule unit-test scenarios; the Alertmanager configuration |
| `scripts/ci/check-k8s.sh` | passed: 53 of 53 resources valid in each overlay, 14 add-on resources |
| `actionlint` | passed |
| `terraform fmt -check -recursive`, `init -backend=false -lockfile=readonly`, `validate` | passed |
| `gitleaks git --redact .` | **failed first**: 23 findings over 454 commits, all in the action audit logs saved as evidence (`results/operations/kind-2026-11-07/*/actions.jsonl`): the `key` field, the controller's 32-hex-digit idempotency key, matched the generic API-key rule. The allowlist written for exactly this covered `.json` files only. Every flagged value was checked to be 32 hex digits; the allowlist now covers `.jsonl` too, and the rescan found no leaks. The CI security job would have failed on these commits |
| `bandit -q -r src -ll` | passed (no medium or high findings) |
| `pip-audit --strict --require-hashes -r deploy/docker/requirements-service.lock` | passed: no known vulnerabilities |
| `python3 scripts/ci/check_links.py` | 4 broken links of 119 files, all to `OWNERSHIP_REPORT.md` and `reviews/2026-11-07.md`, which are written after the drills |
| container job | image built from `f06a3f1` (`sit:1afef7aab1f9`); smoke test: `--help` passed, `validate /etc/sit/config/sit.yaml` failed because no configuration is baked into the image (the job allows this step to fail), the user is uid 10001: passed. trivy and the SBOM step need their actions and were not run |
| `reproduce-smoke`, `test-slow`, `test-e2e`, dependency floors, authoring reproduction, trivy, SBOM | not run in this pass |

### Run 4: `5a1819e`, 2026-11-08 00:33-00:42 UTC (and four checks at `a0e0cf1`, 00:47)

Python 3.13.18, ruff 0.17.3, mypy 2.4.1, pytest 9.1.1, promtool and amtool from the same pinned
images as run 3, kubeconform and gitleaks as in run 3, actionlint 1.7.7, Terraform 1.16.7. The
local cluster was running (it had restarted with the sandbox at about 00:23) with its load
generator; no drill ran. The commits after `5a1819e` change only documents and saved records,
not code or tests.

| Step | Result |
|---|---|
| `make lint` | passed (236 files) |
| `make typecheck` | passed (mypy strict, 47 source files) |
| `make test` | **677 passed, none failed**, 55 deselected (slow and end-to-end), coverage 92.14%, gate 90% passed |
| `scripts/ci/check-generated.sh` | passed: generated files up to date |
| `scripts/ci/check-prometheus.sh` | passed: 89 rules; the 17 rule unit-test scenarios; the Alertmanager configuration |
| `scripts/ci/check-k8s.sh` | passed: 53 of 53 resources valid in each overlay, 14 add-on resources |
| `gitleaks detect --redact -c .gitleaks.toml` | passed: 533 commits scanned, no leaks |
| `python3 scripts/ci/check_links.py` | **failed**: 4 broken links of 127 files, to `OWNERSHIP_REPORT.md` and `reviews/2026-11-07.md`, which had never been written. Both were then generated (`a0e0cf1`) and the check rerun: 0 broken links |
| at `a0e0cf1`: `sit validate deploy/config/*.yaml deploy/compose/actions/actions.yaml`, `actionlint`, `terraform fmt -check -recursive` | passed (four files; both actions `dry_run`) |
| `reproduce-smoke`, `test-slow`, `test-e2e`, dependency floors, authoring reproduction, `terraform init`/`validate`, the container job, bandit, pip-audit, trivy, SBOM | not run in this pass (the slow and end-to-end tests take longer than the time left before the pull request; the container and dependency scans are run 3's) |

### Run 5: `a0e0cf1`, 2026-11-08 00:46-00:55 UTC

The `test` job's remaining steps, on the same tools as run 4 (the commits after `5a1819e` change
no code or test).

| Step | Result |
|---|---|
| `make test-slow` | **53 passed**, none failed (48 exhaustive theory tests, the 4 reproductions of the production analyses from the raw traces the sandbox holds, 1 dependence test), 3 min 23 s |
| `make test-e2e` | **2 passed**: the documented GPU workflow end to end on the CPU stand-in engine, 4 min 37 s; no GPU was used |
| `make reproduce-smoke` | passed ("smoke ok") |
| dependency floors (Python 3.10), `terraform init`/`validate`, the container job, bandit, pip-audit, trivy, SBOM | not run (run 3 has the container and dependency results) |
