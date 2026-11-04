# Build state

Re-read at the start of every session.

- **Merged to `main`:** Phase 0 (#2), 1 (#1), 2 (#3), 3 (#4), 4 (#5), 5a testbed + protocol (#6).
  After each merge the old default branch `claude/sit-interference-tomography-aXymH` is
  fast-forwarded to `main` (the session cannot change the default branch; owner action in
  `docs/DECISIONS.md` D2).
- **In progress:** Phase 5b (`phase-5b/evaluation`): harness committed; results pending.
- **Campaign:** 20 runs started 2026-11-04 01:06 MST from a worktree pinned at commit 237b5c2
  (`/home/claude/sit-campaign`), writing to `data/testbed/campaign-2026-11/` there; about 7 hours.
  Log: `/home/claude/campaign-logs/campaign.log`. CPU-heavy work during the campaign is wrapped by
  `/home/claude/bin/heavy`, which logs intervals to `/home/claude/campaign-logs/harness_activity.log`.
  The aborted first attempt is in `/home/claude/campaign-2026-11-aborted/` (deviation D2).
- **External data:** RCAEval RE2 OB+TT (180 cases) in `/home/claude/data_ext/rcaeval/`;
  analysis waits until the campaign ends (CPU contention).
- **Paper:** sections drafted in `paper/sections/` (problem, method, guarantees, related, setup,
  proofs, protocol appendix); results-dependent sections wait for data. TMLR style in
  `paper/tmlr/`. `paper/references.bib` has three verified additions (McNemar, Wilson,
  SmolLM2) not yet committed.
- **Blockers:** none.
- **Next 3 actions:** (1) when the campaign ends: copy data into the repo, run
  `python -m experiments.run_eval testbed`, then RCAEval and synthetic; (2) generate tables,
  figures and `paper/generated/numbers.tex`; write results, abstract, intro, discussion; (3) Phase 6
  review files, Phase 7 career assets, release checklist, final report.
