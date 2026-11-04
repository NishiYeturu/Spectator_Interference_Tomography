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
  Chunk 1 (`conv-01`-`conv-05`) done 03:46. **No CPU-heavy command while a run is active**
  (deviation D7, decision D8): tests, builds and evaluations run only in the gaps between chunks,
  through `/home/claude/bin/heavy`, logged in `/home/claude/campaign-logs/harness_activity.log`
  with a `--- gap after chunk N` marker. During runs: editing, reading and git only.
- **Worktrees:** `/home/claude/sit-2` (main checkout, `phase-5b/evaluation`),
  `/home/claude/sit-campaign` (detached, runs the campaign), `/home/claude/sit-paper`
  (`phase-6/paper`) and `/home/claude/sit-release` (`phase-7/release`). Never switch branches in
  a checkout whose evaluation is running. `/home/claude/bin/gapwork <N>` runs the between-chunk
  tests, event study, forecaster weights, tables and figures.
- **Done so far (04:40):** chunk 1; RCAEval and synthetic evaluations (results committed);
  score cache (exact, tested); D7; abstract and RCAEval/synthetic results drafted; release
  version 0.1.0, changelog, career templates and `experiments/fill_docs.py` on `phase-7`.
- **Earlier attempts (unused):** `/home/claude/campaign-2026-11-aborted/` (D2) and
  `/home/claude/campaign-2026-11-attempt2/` (D4). Copy both into `data/testbed/` with the final
  campaign.
- **Between chunks (machine otherwise idle):** run the CPU-heavy analyses that do not need the
  testbed: theory, synthetic, RCAEval (`data/external/rcaeval` links to
  `/home/claude/data_ext/rcaeval`).
- **Next actions:** (1) at each chunk boundary update the worktree and launch the next chunk;
  (2) after the transfer runs, run the primary testbed analysis between chunks; (3) after the
  replication runs: copy data, `python -m experiments.reproduce_all --overhead`, write results,
  abstract, discussion, conclusion, workshop body, `REVIEW_2.md`, career numbers, final report.
