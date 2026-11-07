# Contributing to SIT

Thanks for your interest. SIT is a research artifact, so the bar for changes is reproducibility.

## Ground rules

1. **No unreproducible numbers.** Any number added to the README, docs, or paper must be produced
   by a script in this repository and listed in `paper/CLAIMS.md` with its reproducing command.
2. **Synthetic data is labeled synthetic.** Results from the simulator never serve as headline
   evidence.
3. **The evaluation protocol is frozen.** `docs/PROTOCOL.md` was committed before the evaluation
   ran. Changes to it are allowed only as logged deviations in `docs/DEVIATIONS.md`.
4. **Citations are verified.** New references need a DOI or arXiv ID that `make verify-refs`
   can resolve.
5. **New experiments are registered first.** A protocol in `docs/` (for example
   `docs/PROTOCOL_E1.md`) is committed before the first run; later changes are dated amendments
   or deviations, and every run, including failed and aborted ones, is reported.
6. **Records are machine-made.** Drill records, benchmark results and operating evidence are
   written by the scripts that produce them (`scripts/drills/`, `experiments/bench_ops.py`,
   `scripts/ops/`); never edit them by hand. The same holds for the generated Prometheus rules,
   Alertmanager configuration and Grafana dashboards (`scripts/ci/check-generated.sh`).
7. **Automatic actions stay in `dry_run` in committed configuration.** A change to the action
   controller comes with a test of the safety property it touches (`docs/platform/ACTIONS.md`).

## Development setup

```bash
python -m pip install -e ".[dev,eval,testbed]"
pre-commit install
make lint typecheck test
```

## Workflow

- Branch from the default branch (`feature/<topic>` or `fix/<topic>`) and keep commits small and
  coherent; the subject line says what changed (conventional prefixes such as `fix:` are welcome,
  not required).
- Bug fixes start with a failing regression test.
- Open a pull request; CI (lint, mypy --strict, tests with a coverage gate, smoke reproduction,
  manifest, rule and generated-file checks) must pass before merge. Until Actions run on the
  repository, run the same checks locally (`make lint typecheck test`, `scripts/ci/*.sh`) and
  paste their output into the pull request.

## Code of conduct

This project follows the [Contributor Covenant](CODE_OF_CONDUCT.md).
