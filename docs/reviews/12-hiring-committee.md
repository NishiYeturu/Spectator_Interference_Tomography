# Review 12: hiring committee (portfolio claims) — internal AI review

Date 2026-11-07. Commit reviewed: `29e1b4e` (the portfolio files and README.md are unchanged since `72ced29`, where the review began; AUDIT_V3.md, OPERATING_RECORD.md and the drill records grew during it).

## 1. Scope and what I examined

Every claim in docs/portfolio/ and README.md, and the older career files (docs/PORTFOLIO.md, linked from the portfolio; docs/CAREER.md). Evidence: CONTRIBUTION_RECORD.md; ACTIONS.md against tests/test_ops_actions.py, test_ops_executors.py and actions.py; BENCHMARKS.md, CAPACITY.md, SEMANTICS.md and results/bench-ops/v3/ (gateway.json recomputed); the knee record; 11 drill summaries and superseded/README.md; OPERATING_RECORD.md; AUDIT_V3.md I11-I53; CI_LOCAL_RUN.md; PROTOCOL_E1.md; DATA_ACCESS.md; reviews 02-04; deploy/; saved audit logs; git trailers; repository visibility (one read-only call to the code-hosting service's API). No tests run.

## 2. Major defects

**M1. The résumé's repository link is private.** RESUME.md:12-13 says "Open source" with a link; the hosting API returns `"private": true`. No reviewer can open it.

**M2. Personal-action verbs break the entry's own rule.** RESUME.md:20-22 promises "directed" and "specified", yet: "Operated it … and ran … drills" (:31-32), "Measured the serving knee … and ran a closed-loop pilot" (:56), "Author of a research manuscript" (:60; true of the byline, but the AI drafted it and proved its theorems, CONTRIBUTION_RECORD.md:39-45, and "not peer reviewed" is only in the source table, :70). All 473 non-merge commits carry the AI co-author trailer, AUDIT_V3.md:7 calls the AI "the AI system that did the work", and nothing records the candidate running a drill or measurement.

**M3. "Specified" credit is unrecorded and partly contradicted.** CONTRIBUTION_RECORD.md (2026-11-06) never mentions the platform, drills, E1, benchmarks or portfolio, and no directive text is in the repository (only references, e.g. AUDIT_V3.md:3). The record attributes several "specified" items to AI reviewers: C2's clean-tree, rotated, ranged harness and C3's loop-lag and GC probes and back-pressure before parsing (review 04 R4, R5, R8: 04-low-latency.md:87-91); the deduplication bound (review 02 R3: 02-infrastructure.md:84); A3's target-naming authorizations and available-pod verification (reviews 10 R6 and 09 R1: test_ops_actions.py:435, 461). The record does not credit him with "dry-run-first automation" or "no fabricated results" (RESUME.md:18-19; CONTRIBUTION_RECORD.md:18-23).

**M4. "11 of 13 safety requirements have unit or property tests, the others checked by a drill or the audit record" does not hold** (RESUME.md:40-41, README.md:95-97, INTERVIEW_PREP.md:37). Every cited test exists and 11 rows cite one, but:
- Preconditions: the cited test (test_ops_actions.py:64-71) covers only a matching trigger; one stream mismatch is tested elsewhere (test_ops_executors.py:88); alert-name mismatch, low severity and `noop` are untested.
- Timeout: the cited test fails a write at once (:193-197); no test makes a read or write outlast `timeout` (actions.py:717, 775).
- Failure handling: failed reads and failed rollbacks are untested.
- Scope: drill C4 deletes the RoleBinding (drill.py:551-563), testing failure handling, not the permission boundary; its only run is superseded (I53); nothing tests the Role's `resourceNames`.
- Affected service: ACTIONS.md:68 says the trigger's streams are "in every audit record". No record carries a stream (actions.py:700-701); 0 of 32 in results/operations/kind-2026-11-07/before-restore-scheduled-2/actions.jsonl.

Supported: 8 rows tested as stated, 3 partly, 2 with neither a test nor a valid record.

**M5. "Each fix has a regression test" is false for the OOM fix** (RESUME.md:36, README.md:108): `--cache-ram 128` (deploy/k8s/base/inference/llm.yaml:88, 217) is referenced by no test or CI check.

**M6. The timestamp-error figure is selective.** "At most 1.1 ms at the 99th percentile" (RESUME.md:55) is the largest per-condition median of five repetitions; single repetitions reached p99 24.6 ms (idle, 64 concurrent) and 9.6 ms (noise, 64) (gateway.json; BENCHMARKS.md:20). The backend was a sleeping stand-in (BENCHMARKS.md:93), not llama.cpp as the bullet implies.

**M7. "Guided by profiling" is unsupported** (RESUME.md:74). The 244-to-64 KB cut was "not from the profile" (INTERVIEW_PREP.md:81); the archived profile postdates the change it is cited for (BENCHMARKS.md:118-122); the 232-to-193 µs gain was measured on an uncommitted tree (BENCHMARKS.md:151-155, 201-202).

**M8. A sandbox event is presented as a real production outage.** INTERVIEW_PREP.md:148, "Production outage scenario (a real one…)", breaks docs/portfolio/README.md:22-23 and OPERATING_RECORD.md:7-8. The postmortem answer (:161) implies a postmortem exists (only the template does) and that each fix has a test; the drill-expiry fix is in scripts/drills/drill.py, which no test imports.

**M9. Linked and leftover career files claim personal building.** docs/portfolio/README.md:13 links ../PORTFOLIO.md "kept as it was": "Built and evaluated an open-source streaming monitor", "Wrote adapters", "Re-derived and sharpened a … guarantee", "Implemented its harness" (PORTFOLIO.md:20-64). docs/CAREER.md:42-58, 75-77 says "Built", "Designed", "I built a real serving testbed", calls the calibration "new" (against INTERVIEW_PREP.md:66) and has a "Finance-facing" bullet. Neither is marked superseded.

## 3. Minor defects

- "A crash loses no acknowledged event" (RESUME.md:30): with the deployed `fsync: interval` (deploy/config/sit.yaml:41) a machine crash loses up to 200 ms (SEMANTICS.md:141-144).
- "Second and third harness" (RESUME.md:89): BENCHMARKS.md has no second harness.
- E1 "registered" (RESUME.md:57) against README.md:28, "not a registered study"; one of the "four alerting policies" is "none".
- Knee: last passing step realized 0.45 request/s (67 requests in 150 s); one non-monotone sweep with `uncommitted_changes: true` (steps.json); the three-repetition rerun (I46) is not done.
- C2 omits the 0.99 s loop lag at 1,252 requests/s (BENCHMARKS.md:79); C3 implies GC-pause alerts, but only loop lag alerts (sit-rules.yaml:752-764).
- INTERVIEW_PREP: 1,350 (:38) against 1,360 (:191); "908 MiB" (:78) drops CAPACITY.md:29-33's caveat (two minutes of data, queries not saved), breaking portfolio README.md:4-5; "exactly-once" answered "at most once" (:146); "about 200 bytes, an estimate" (:185) though 260 B was measured (BENCHMARKS.md:30); acknowledgement tails from the withdrawn burst (:193); I27's unconfirmed cause stated as known (:107); bulkheads without I45's open limit.
- PROJECT_SUMMARY.md:12-13 omits DATA_ACCESS.md's two pre-registration reads of held-out latency columns; its bound (:13-14) is unchecked by any person (CONTRIBUTION_RECORD.md:34-35).
- README.md: a CI badge (:3) for workflows that never ran; "running since 04:18" despite the 05:02 restart and 12:54-14:13 pause; the malformed-webhook finding (:107-108) came from review 05 M2, not from running it.
- VERIFICATION_PLAN.md:79, "AI-assisted", understates the AI's share.
- DRILLS.md lacks the I51 note AUDIT_V3 I51 says it has.

## 4. Missing technical evidence

- A contribution record for the platform phase, and any commit of the candidate's own code.
- Drills: 23 defined (drill.py); 11 counted records (9 pass; drills 1 and 9 fail); 3, 11, 13, 16 and C1-C8 have no valid record.
- A before-measurement for "one payload copy per load instead of four".
- Competencies not shown: on-call with people (OPERATING_RECORD.md:33); operation beyond about 13 hours; multi-node or cloud deployment; GPU serving, batching or KV-cache work (review 03 line 39); native-code or sub-millisecond latency work (checkpoint stalls of 0.6-1.15 s remain, I40); a highly available monitor (I23).

## 5. Reproducibility concerns

- The repository is private.
- No script fills `{{DRILLS_*}}`, against DRILLS.md:7 ("Nothing in a record is typed by hand"); the paper's macros already lag (numbers_v3.tex: 9 run, 7 passed; records: 11 and 9).
- Drill outcomes depend on earlier state: six counted records (drills 2, 5, 7, 8, 9, 10) ran with the canary on a stale template (I51); silences carry across drills (I53); host load during drill 12 (OPERATING_RECORD.md:120). The harness has no tests.
- INTERVIEW_PREP's 232-to-193 µs and acknowledgement-tail figures come from an uncommitted tree.

## 6. Security or operational risks

- Git author identity credits the candidate for 487 of 488 commits; the trailer is the only disclosure, so author statistics and contribution graphs over-attribute.
- An interview answer built on M4, M5 or M8 fails at the first follow-up, and the controller's RBAC boundary is untested.

## 7. Concrete remediation requirements

- R1. Publish the repository, or write "private; access on request".
- R2. Replace "Operated", "ran", "Measured" with direction verbs or add "(AI-executed)"; B3: "First author; AI-drafted (disclosed); not peer reviewed".
- R3. Extend CONTRIBUTION_RECORD.md to the platform phase; each "specified" cites a directive text in the repository or becomes "adopted from internal AI review NN".
- R4. Test alert-name and severity mismatch, `noop`, read and write timeouts, failed reads and rollbacks; put `streams` in every audit record; test the Role's boundary; restate the count until then.
- R5. Check `--cache-ram` in CI, or drop "each fix has a regression test".
- R6. Timestamp error: medians over five repetitions; single repetitions up to 25 ms at 64 concurrent; stand-in backend.
- R7. Drop "guided by profiling" or limit it to the formatting fix.
- R8. Retitle INTERVIEW_PREP section 7 "Unintended automatic action during a sandbox drill"; write the postmortem or drop the claim.
- R9. Mark PORTFOLIO.md and CAREER.md "superseded, do not use" and remove the link.
- R10. Fill the drill placeholders and paper macros with one script from the same records, stating drills defined, run, passed, failed (named), superseded with reasons, the I51 caveat, mitigations applied, and the commit.
- R11. VERIFICATION_PLAN: add exercises for the gateway's timestamp error, every ACTIONS row, the knee, E1 and the calibration proof; map each résumé bullet to the check that unlocks it; record each pass as a dated commit by the candidate without the AI trailer, reviewed by another person; fix week 3, whose 10%-error computation cannot be checked against scenario 1 (50% errors, asserted only at 59 and 75 minutes).
- R12. Correct every item in section 3.

## 8. Verification tests I would require

- V1. An unauthenticated request to the URL in RESUME.md:13 returns 200.
- V2. A grep for "Operated|ran |Measured|Author of|Built|Wrote|Implemented" over docs/portfolio/, PORTFOLIO.md and CAREER.md finds no unqualified bullet.
- V3. The new action tests pass; making `Trigger.matches` return True, or removing the `wait_for` bound, fails at least one.
- V4. A `jq` count of audit records without `streams` in a fresh log is 0.
- V5. `kubectl auth can-i patch deployments/gateway --subresource=scale --as=system:serviceaccount:sit:monitor -n sit` answers no; for llm-canary, yes.
- V6. Removing `--cache-ram` from llm.yaml fails `scripts/ci/check_manifests.py`.
- V7. A test fails when RESUME.md, PROJECT_SUMMARY.md or the paper macros differ from what the fill script derives from results/drills/.
- V8. For each counted drill, the expectations in drill.py at the record's `build.commit` equal the record's.
- V9. Knee rerun on a clean tree: every rate below the reported value passes three repetitions.

## 9. Residual uncertainty

Without the production directive I cannot say which requirements the candidate wrote; the record may understate his part. I ran no tests, cluster or benchmarks (passes come from CI_LOCAL_RUN.md run 3), and drill counts changed during the review. Proofs and statistics are left to reviews 06-08.

## 10. Verdict

**Accept with required changes.** The numbers mostly match their records, and the materials are unusually candid: AI authorship is disclosed in every portfolio file, failures and superseded runs are kept with dated corrections, and the 40,000 requests/s figure appears only as withdrawn (BENCHMARKS.md:104-110, INTERVIEW_PREP.md:82, 191, CHANGELOG.md:48). These check out: 86 rules and 14 promtool scenarios (CI_LOCAL_RUN.md:67), a runbook anchor for all 44 alert rules, sustained ingest (1,252 requests/s; 6.1% refused at 1,500), the stall figures, the kernel OOM evidence, the restore drills and drills 14 and 15, the gateway's tested behaviours, and E1 reported as a null pilot. As written, though, a committee would meet a dead link, personal verbs for AI work, unsupported specification credit, a safety-test count that does not hold, and older files that say "Built". Only R4 and R5 need engineering; the materials should not be sent before R1-R10.
