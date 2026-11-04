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

## Development setup

```bash
python -m pip install -e ".[dev,eval,testbed]"
pre-commit install
make lint typecheck test
```

## Workflow

- Branch from `main` (`feature/<topic>` or `fix/<topic>`), keep commits small, and use
  conventional commit messages (`feat:`, `fix:`, `docs:`, `test:`, `refactor:`, `chore:`).
- Bug fixes start with a failing regression test.
- Open a pull request; CI (lint, mypy --strict, tests with a 90% coverage gate, smoke
  reproduction) must pass before merge.

## Code of conduct

This project follows the [Contributor Covenant](CODE_OF_CONDUCT.md).
