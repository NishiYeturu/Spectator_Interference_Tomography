# Build state

Re-read at the start of every session.

- **Merged to `main`:** Phase 0 (#2), 1 (#1), 2 (#3), 3 (#4), 4 (#5), 5a testbed + protocol (#6).
  After each merge the old default branch `claude/sit-interference-tomography-aXymH` is
  fast-forwarded to `main` (the session cannot change the default branch; owner action in
  `docs/DECISIONS.md` D2).
- **Open, stacked:** `phase-5b/evaluation` (draft PR #7: harness, testbed fix D4, replication
  set D5, review fixes D6; results pending) <- `phase-6/paper` (manuscript, reviews) <-
  `phase-7/release` (README, API, career assets). Rebase the later branches after each change
  to an earlier one.
- **Campaign (attempt 3):** started 2026-11-04 02:03 MST from the worktree
  `/home/claude/sit-campaign` (commit 2b96d34 for chunk 1; update the worktree to the head of
  `phase-5b/evaluation` before each later chunk). 28 runs: `conv-01`-`conv-16` (SmolLM2,
  2.5 req/s), `shift-01`-`shift-04` (Qwen2.5-0.5B, 1.8 req/s), `conv-17`-`conv-24`
  (replication). Run in background chunks of at most five runs (2 h tool limit):
  `/home/claude/bin/chunk <label> <ids>`, appending to `/home/claude/campaign-logs/campaign.log`.
  Chunks 1-3 (`conv-01`-`conv-15`) done 07:36, all 3,000 requests served in every run after
  `conv-02`; chunk 4 (`conv-16`, `shift-01`-`shift-04`) started 07:37. **No CPU-heavy
  command while a run is active** (deviation D7, decision D8): tests, builds and evaluations
  run only in the gaps between chunks,
  through `/home/claude/bin/heavy`, logged in `/home/claude/campaign-logs/harness_activity.log`
  with a `--- gap after chunk N` marker. During runs: editing, reading and git only.
- **Worktrees:** `/home/claude/sit-2` (main checkout, `phase-5b/evaluation`),
  `/home/claude/sit-campaign` (detached, runs the campaign), `/home/claude/sit-paper`
  (`phase-6/paper`) and `/home/claude/sit-release` (`phase-7/release`). Never switch branches in
  a checkout whose evaluation is running. `/home/claude/bin/gapwork <N>` runs the between-chunk
  tests, event study, forecaster weights, tables and figures.
- **Done so far (07:50):** chunks 1-3; RCAEval and synthetic evaluations, event study,
  forecaster weights, first-episode recall and summary table (results committed); score
  cache; D7 and its addendum (post-hoc TEST analysis at the harness-free SLO,
  `run_eval testbed --slo-harness-free`, specified before any detector ran on campaign
  data); paper RCAEval/synthetic results, abstract draft and workshop body; paper CI
  (`.github/workflows/paper.yml`, `make -C paper pages`) on `phase-6`; release 0.1.0,
  career templates and `experiments/fill_docs.py` on `phase-7`.
- **Earlier attempts (unused):** `/home/claude/campaign-2026-11-aborted/` (D2) and
  `/home/claude/campaign-2026-11-attempt2/` (D4). Copy both into `data/testbed/` with the final
  campaign.
- **Between chunks (machine otherwise idle):** run the CPU-heavy analyses that do not need the
  testbed: theory, synthetic, RCAEval (`data/external/rcaeval` links to
  `/home/claude/data_ext/rcaeval`).
- **Next actions:** (1) after chunk 4, run `/home/claude/bin/gap4` (primary testbed analysis,
  SLO sensitivity, harness check and harness-free SLO, event study, weights, tables,
  figures, tests), commit `results/`, update the campaign worktree, launch chunk 5
  (`conv-17`-`conv-21`), then write the testbed results text while it runs; (2) chunk 6
  (`conv-22`-`conv-24`), REVIEW_2 by an independent agent while it runs; (3) after the last
  run: copy data and `harness_activity.log` into `data/testbed/campaign-2026-11/`,
  `python -m experiments.reproduce_all --overhead`, then `--check`; replication and H5
  text, conclusion, claims, career numbers, final report, builds, fresh-clone gates,
  merges, tag v0.1.0.
