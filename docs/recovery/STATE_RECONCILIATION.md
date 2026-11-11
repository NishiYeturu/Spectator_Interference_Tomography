# State reconciliation (remote part)

Written 2026-11-11 from a fresh clone of the GitHub repository. It covers only what the remote
holds. The newer local work described in section 3 has **not** been recovered yet, so this file is
incomplete by design and Phase 0 stays blocked on it.

Evidence classes: **[measured-here]** was read or run in this session; **[reported-unverified]**
was relayed by an earlier session and has not been checked.

## 1. Remote heads [measured-here]

`git ls-remote origin` on 2026-11-11:

| Ref | Commit |
|---|---|
| default branch `claude/sit-interference-tomography-aXymH`, `main`, `archive/v0.1.0` | `b7eefe3b4f30e33f88888fbbfaebf909248dee43` |
| `engineering/sit-production-platform` (pull request 12 head) | `9f914cd5a375a8f891aea14d5227c924a0d02d73` |
| `v2/audit` (pull request 11 head, pull request 12 base) | `7f15f86b338bdc01b6c3f8b531947e20f36c4397` |
| `wip/during-e1` | `e7b8528a78382eec00f9af0a967d51500cf7406c` |
| `release/v0.1.0-artifacts` | `6e2647cb8f872bce53721e701f69b9a08c5cdece` |
| `phase-0/novelty` … `phase-7/release` | eight phase branches, pull requests 1 to 9 |

Pull requests 11 (base `main`) and 12 (base `v2/audit`) are open. Nothing was merged, closed,
renamed or deleted by this session.

## 2. Checks run at `9f914cd` [measured-here]

| Check | Result |
|---|---|
| Fast suite, `pytest -m "not slow and not e2e"`, Python 3.13.18, dependencies from `requirements-lock.txt` | **677 passed, 0 failed** (log kept by the session; same count as `docs/FINAL_REPORT_V3.md` reports) |
| `ruff check` and `ruff format --check` on `src tests experiments scripts` | clean |
| `mypy` (strict, `src/sit`) | no issues, 48 source files with the new module |
| Saved E1 detector, `results/experiments/e1/detector.bundle` | `tau == hi == 0.023502961100773934`, `lo == -0.612929173079714`, range `0.636432134180488`, `eta_frac 0.02`, `alpha 0.05` |

The E1 start-up condition is therefore confirmed from the saved bundle: the tracker decides with
`clip(score) > tau`, so with `tau == hi` no score can alarm. Each delayed normal label lowers `tau`
by `eta * alpha = 0.000636`; 250 such labels are needed before a score equal to the largest
calibration score would alarm. `src/sit/readiness.py` (new, diagnostic only) reports this for any
calibrator or bundle. E1's data and algorithm are unchanged.

Not run here: the slow tests, the end-to-end harness test, the drills, any cluster, E2.

## 3. Newer local state [reported-unverified]

An earlier session reported work that is **not on the remote**:

- code at `008dbd5ab364838d1517794661c1142e8ac31524` and a handoff commit
  `1f721aa36d468683688b0c8031c2aa3e5c1b5ab1` with `docs/ENGINEERING_HANDOFF.md`;
- eight unpushed commits (paging receiver, rollback, memory limits, leftover incidents, a new
  drill, the handoff);
- a side branch `final-fixes-2` at `d90de5a` with the E2 protocol and runner, and no E2 result;
- an untracked `results/drills-e/` with nine completed drills (four passed, five failed) and an
  interrupted drill 12;
- 680 tests passed and 2 failed at `008dbd5` (a pager metrics assertion; stale generated
  drill-count documentation);
- the I63 row of `docs/AUDIT_V3.md` claiming a cluster verification that did not happen.

None of those commits is reachable from any remote ref (checked against the list in section 1).
They exist only in three recovery files the owner holds: `ENGINEERING_HANDOFF.md`,
`sit-2-all-branches.bundle`, `sit-2-drills-e.tar.gz`.

## 4. What this branch does and does not do

This branch (`phase0/remote-prep`, from `9f914cd`) adds only files that the unpushed commits are
not reported to touch: this document, `PROGRESS.md`, `src/sit/readiness.py` and
`tests/test_readiness.py`. It deliberately does **not**:

- touch paging, rollback, capacity, incidents, drills or the issue register, which the unpushed
  commits change;
- rename the package or the repository (the rename to Foreshock waits for recovery, so the
  unpushed commits can be imported without a directory-rename conflict);
- correct I63 (the correction belongs on top of the recovered commits).

## 5. Still to do once the recovery files are available

1. `git bundle verify`, import under `refs/recovered/*`, record ancestry against `9f914cd` and
   `7f15f86`, push the recovered branches as `recovered/<name>`.
2. List the archive before extracting, hash every file into `results/drills-e/MANIFEST.sha256`.
3. Rebase or merge this branch onto the recovered tip, reproduce the two failures, fix them.
4. Complete this document: per-commit diff summaries and which reported claims were verified.
