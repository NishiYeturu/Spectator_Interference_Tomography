# Build state

Re-read at the start of every session.

- **Status (2026-11-04, about 13:50 MST):** v0.1 complete. Phases 0-7 merged to `main` in order
  (#2, #1, #3, #4, #5, #6, then #7 evaluation and results, #8 paper and reviews, #9 release),
  plus the built papers in `paper/pdf/`. The old default branch
  `claude/sit-interference-tomography-aXymH` is fast-forwarded to `main` after each merge. The
  session cannot change repository settings or create tags and releases, so three owner actions
  remain: make `main` the default branch, create tag `v0.1.0` on `main`, and publish the GitHub
  release with the files in `paper/pdf/` attached (`docs/RELEASE_CHECKLIST.md`).
- **Campaign (attempt 3):** 28 runs completed 2026-11-04 02:03-12:16 MST in six chunks
  (`conv-01`-`conv-16`, `shift-01`-`shift-04`, `conv-17`-`conv-24`), every run served all of its
  requests after `conv-02`; raw data, the campaign log and the harness-activity log are in
  `data/testbed/campaign-2026-11/`, the two earlier attempts beside it (D2, D4). From `conv-03`
  on, no CPU-heavy command ran during a run (D7); every heavy command and every gap between
  chunks is in `harness_activity.log`.
- **Results:** `python -m experiments.reproduce_all --check` reproduces all 84 manifest entries;
  every number in the paper is traced in `paper/CLAIMS.md`. Headline: the chained tracker held all
  ten detectors at 5.1-7.6% false alarms for a 5% target on the TEST runs (4.2-6.2% on
  REPLICATION); the pre-registered H2 test could not reject (SIT-forecast and SIT-level both
  6/6; 7/7 with REPLICATION); CAL-A held no eligible episode, so selection fell back to grid
  order (D3 item 13); injection-aligned view inconclusive on shape, p95 crossed 2-3 windows before
  every breach that followed an injection; H4 recall not evaluable (no eligible SHIFT-TEST
  episode); H5 36 microseconds per update.
- **Reviews:** review 1 (before results), review 2 passes A and B (after results), code review;
  all findings dispositioned (`docs/REVIEW_1.md`, `docs/REVIEW_2.md`, `docs/CODE_REVIEW.md`).
- **Paper:** TMLR main text 12 pages (`make -C paper pages`, blocking in CI), workshop 3 of 4
  pages, preprint and arXiv bundle build. Venue plan in `docs/VENUE.md`.
- **Owner actions before anything becomes public** (`docs/RELEASE_CHECKLIST.md`): legal and
  patent decision first, co-author confirmation, the authors' own review of code, data and text
  (then the AI-use sentence in `paper/sections/ai_use.tex`), anonymized artifact for TMLR, arXiv
  endorsement (`docs/ENDORSER_NOTE.md`), then make the repository public and submit.
- **If work resumes:** worktrees `/home/claude/sit-2` (`phase-5b/evaluation`),
  `/home/claude/sit-paper` (`phase-6/paper`), `/home/claude/sit-release` (`phase-7/release`)
  and `/home/claude/sit-campaign` (detached) are no longer needed after the merges; start new work
  from `main`.
