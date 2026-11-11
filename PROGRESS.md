# Progress

Durable state for whoever continues this work. Read it first; do not redo finished work.

## Current phase

Phase 0 (recovery, closeout, rename to Foreshock): **BLOCKED** on the three recovery files.
Remote-only preparation is done on branch `phase0/remote-prep`.

## Done

- 2026-11-11: fresh clone; remote heads recorded (`docs/recovery/STATE_RECONCILIATION.md`).
- 2026-11-11: fast suite at `9f914cd`: 677 passed, 0 failed; lint, format and type checks clean
  [measured-here].
- 2026-11-11: E1 start-up condition confirmed from the saved bundle (`tau == hi`).
- 2026-11-11: `src/sit/readiness.py` and `tests/test_readiness.py` added (diagnostic only; 11 tests).

## Decisions

- The package and repository rename to Foreshock waits until the unpushed commits are recovered,
  so they can be imported without a directory-rename conflict. Assumption: the eight unpushed
  commits edit files under `src/sit/ops`, `deploy`, `scripts/drills` and `docs`.
- The readiness diagnostic lives in `src/sit/readiness.py` for now and moves with the package at
  the rename.
- No pull request is opened for this branch yet; it is opened when Phase 0 is complete.

## Blockers (owner actions)

1. Put `ENGINEERING_HANDOFF.md`, `sit-2-all-branches.bundle` and `sit-2-drills-e.tar.gz` in
   `~/research/recovery/` on the machine where the work continues.

## Long jobs in flight

None.

## Next three actions

1. Phase 0.1: verify and import the bundle under `refs/recovered/*`; push `recovered/*` branches.
2. Phase 0.3: reproduce and fix the two reported test failures on the recovered tip.
3. Phase 0.4: correct the I63 row with a dated note and give I56 to I64 their dispositions.
