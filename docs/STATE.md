# Build state

Re-read at the start of every session.

- **Status (2026-11-06):** v0.2 is on branch `v2/audit` in PR #11, **not merged** (the merge
  needs the owner). An external technical audit of the PR at `da4daee` (F01-F16) has been
  remediated by the same AI system (`docs/REMEDIATION.md`): every finding fixed or qualified,
  42 further findings (N1-N42) of its own, regression tests for each code fix, independent
  recomputation and re-runs from raw data (`results/reverify/`), the manuscript revised, five
  AI review passes. What remains is external: the authors' verification and sign-offs, a human
  review of the proofs and statistics, TMLR's human-sourced-claims expectation, the GPU study
  (needs authorization and hardware), and publication decisions (`docs/AUTHOR_CHECKLIST.md`).
  The full verification is `python scripts/verify_all.py` (logs in `docs/logs/`).
- **Final pass (2026-11-06, `docs/FINAL_PASS.md`):** a fourth production study (P4, the public
  one-year serving trace) registered (`e4c28b0`) and evaluated once; three AI review passes found
  its first write-up overstated, and it was corrected (`docs/REVIEW_V2.md`, final section);
  statistical, mathematical, engineering, TMLR-readiness, GitHub-contribution and
  contribution-record reports; an author sign-off record (`docs/SIGNOFF.md`). Still external: the
  same list as above, plus the authorship criteria for both authors.

The rest of this file is the state at the end of v0.1, kept as it was.
