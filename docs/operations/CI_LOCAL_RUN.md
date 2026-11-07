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
