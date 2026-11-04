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
- **Done so far (10:35):** chunks 1-4 (all TEST and transfer runs); primary testbed analysis,
  SLO sensitivity, harness check, harness-free SLO, injection-aligned event study and incremental
  SNR (results committed, `results/testbed*`); review 2 passes A and B (`docs/REVIEW_2.md` on
  `phase-6/paper`, every finding dispositioned); pass B fixes in code (tables, figures,
  injection-study additions, D3 items 13-14; committed, not yet regenerated) and in the paper,
  workshop and release documents. Chunk 5 (`conv-17`-`conv-21`) started 09:27, ends about 11:09.
- **Key results so far:** pre-registered SLO 13.49 s (D7 may have raised it; harness-free 5.70 s,
  12.68 s without only the marked windows outside injected episodes) leaves 6 eligible TEST
  episodes (SIT-forecast, SIT-level and static all 6/6; H2 McNemar p = 1, a test that could not
  reject); CAL-A held no eligible episode, so every detector used its first grid configuration;
  80th percentile SLO: 20 episodes, SIT-level alone detected 1, SIT-forecast alone 0; harness-free: 14 episodes, SIT-forecast alone 1, SIT-level alone 0;
  transfer SLO 71 s, no eligible episode (H4 recall not evaluable). Chained tracker 5.1-7.6% FA at
  5% on TEST. Injection-aligned: spread unusual first after 10 of 21 testbed injections, p95 first
  after 5 (p = 0.30); before the six eligible breaches the p95 crossed 2-3 windows ahead.
- **Earlier attempts (unused):** `/home/claude/campaign-2026-11-aborted/` (D2) and
  `/home/claude/campaign-2026-11-attempt2/` (D4). Copy both into `data/testbed/` with the final
  campaign.
- **Between chunks (machine otherwise idle):** run the CPU-heavy analyses that do not need the
  testbed: theory, synthetic, RCAEval (`data/external/rcaeval` links to
  `/home/claude/data_ext/rcaeval`).
- **Next actions:** (1) gap 5 at about 11:09: `/home/claude/bin/gap5 analysis` (theory, event
  study, tables, figures, tests, mypy), check the new macros (`TBConvInjBreach*`,
  `TBSLOStaticMaxGap*`) against the text, commit results, `/home/claude/bin/restack`, then
  `/home/claude/bin/gap5 paper` (builds, pages, claims); update `/home/claude/sit-campaign` to the
  head of `phase-5b/evaluation` and launch chunk 6 (`conv-22`-`conv-24`); (2) after chunk 6:
  `/home/claude/bin/finalize_data`, commit the data, then `/home/claude/bin/final_repro`
  (inventory, RCAEval manifest, `reproduce_all --overhead`, then `--check`, lint, typecheck,
  test, smoke); write the replication and H5 text, resolve every `%TB-VERIFY`, `claims --check`,
  `fill_docs`, builds and `make -C paper pages` (main text at most 12 pages), fresh-clone gates,
  make the paper length check blocking again (`.github/workflows/paper.yml`, drop
  `continue-on-error`), merges in order (#7, #8, #9), tag v0.1.0. Rebase the stacked branches with
  `/home/claude/bin/restack` (it rebases only each branch's own commits).
