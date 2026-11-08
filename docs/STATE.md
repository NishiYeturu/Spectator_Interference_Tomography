# Build state

Re-read at the start of every session.

- **Status (2026-11-07):** branch `engineering/sit-production-platform`, stacked on `v2/audit`
  (PR #11, still not merged): the operations platform (`src/sit/ops`, `deploy/`), operated on a
  local kind cluster since 04:18 UTC with synthetic traffic (`docs/operations/OPERATING_RECORD.md`);
  an internal AI review board and its remediation matrix (`docs/reviews/REVIEW_BOARD.md`); the
  issue register `docs/AUDIT_V3.md`; experiment E1 (`docs/PROTOCOL_E1.md`; complete at 12:44
  UTC: a descriptive pilot; no trigger acted in any of its eight episodes, and its SIT arm could
  not alarm at all, AUDIT_V3 I56) and the drills (`docs/operations/DRILLS.md`: 22 of 23 recorded,
  16 met their expectations, C7 not run); manuscript v0.3 (`paper/v3/`, summaries rescoped; v0.2 unchanged).
  Not done and why: the GPU study (no GPU), any cloud deployment (needs the owner's authorization
  and budget), GitHub Actions runs (unavailable on the account). The final report of this phase
  is `docs/FINAL_REPORT_V3.md`. Reviews 02 (capacity) and 04 (low latency) withdrew the
  first benchmark harness's HTTP figure and found the memory, disk and recovery models
  incomplete; their remediation is in REVIEW_BOARD.md (second wave), the third harness in
  `experiments/bench_ops_v3.py`. The final acceptance review ended without unanimous approval
  (REVIEW_BOARD.md, final review matrix; open issues I61-I64). The cluster runs an image built
  before the last controller fix (`acd9c20`) and no drill ran on it after the sandbox
  stopped at 22:12 UTC (it restarted at about 00:23).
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
