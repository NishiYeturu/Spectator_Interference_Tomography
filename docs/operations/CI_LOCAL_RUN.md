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
