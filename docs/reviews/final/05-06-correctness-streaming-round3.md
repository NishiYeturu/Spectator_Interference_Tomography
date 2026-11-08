# Final acceptance review, round 3: 05 correctness and 06 streaming algorithms — internal AI review

2026-11-07. Commit reviewed: `7ad4cf8` (HEAD at the start, branch `engineering/sit-production-platform`). HEAD moved to `f3adedc` during the review; it adds two lines to OPERATING_RECORD.md (the knee rerun; batch D started at 20:08:56). Every file is cited at `7ad4cf8`. Batch D's C5 rerun (untracked, no summary at 20:25) is not reviewed.

**Method.** Read-only: file reads, grep, python3 one-liners reading result JSON, and git status, rev-parse, log, show, diff, blame, ls-tree, merge-base and archive. I read rounds 1 and 2, the commits in `e351fdf..7ad4cf8` that touch my roles, and the code, tests and documents cited. No tests, no cluster commands. I extracted `git archive 7ad4cf8 src` outside the repository and imported its unchanged `sit/ops` modules under a stub top-level package (to skip the research library), with fake clocks and temporary directories; each script took 0.08-0.13 s:
- J1: 200 ms interval, append 1 ms after a sync, timer on a 100 ms grid: synced after 0.199 s (round 2: 0.299 s).
- J2: timer drifting 5 ms per iteration, 300 appends: worst wait 0.205 s.
- J3: fsync EIO inside an `always` append: raises; next append `JournalFailed`; `close()` quiet; the reopened journal holds only the earlier record.
- J4: rotation whose `open` raises ENOSPC: `JournalFailed` twice; `close()` quiet; reopens.
- A1: half an audit record, ENOSPC, then an append: the chain verifies and reopens.
- A2: ENOSPC on the `applied` record: `run` raises; the target is changed; no verification, rollback, outcome or drift watch; `audit.failed` stays None; the incident handled again records `noop`; a restart records no `interrupted`.
- A3: as A2 with fsync EIO: the log stops; a restart records `interrupted`.
- A4: every read during the hold fails: `succeeded`, "0 reads, 15 read(s) failed".
- A5: as A2 with `max_step` 1 (1 to 4), cooldown 1 s, handled again 5 s later: writes [2, 3] under one key.
- R: appends every 10 ms for 60 s: 5.88 fsyncs/s under the new rule, 5.00 under round 2's.

`df -h /` at 20:13 UTC: 2.3 GB free, 95% used (round 2: 2.8 GB at 19:09).

## Role 05: correctness and simplicity — reject

| Round-2 failure | Now | Evidence |
|---|---|---|
| Audit log not fail-stop; monitor could not start | fixed | actions.py:128-168; A1, A3 |
| Failed journal stays ready; failed rotation; refused record replayed | fixed | service.py:939-970, journal.py:203-213, 251-285; J3, J4; sit-rules.yaml:742-751 |
| I57 "deployed"; ACTIONS step 7; kill switch's second check; board :80 | fixed | AUDIT_V3.md:175 against OPERATING_RECORD.md:138-139 (image from `a97f9c8`, which contains `93b75e3` and `09bebca`; `src/` and `deploy/` unchanged since); ACTIONS.md:46-50 against actions.py:700-706, 831-837; REVIEW_BOARD.md:80 |
| C5's false positive in no document | fixed | superseded/README.md:142-149 matches `fighting-controller-1811/summary.json` |
| DRILLS.md without results | not fixed | unchanged since `13a1e55`; :34 still promises the matrix; deferred at REVIEW_BOARD.md:84 |
| Live volume, old image | partly | image replaced; older images described at RUNBOOKS.md:322-324. `StateVolumeFillingUp` was firing before drills 13, 16 and C8 (`pre_existing_alerts`) and appears nowhere in OPERATING_RECORD.md |
| I50 on reload | fixed, untested | service.py:1164-1166 |

**New defects**
1. **An audit failure after the target write abandons the execution, and its key can run again.** `_execute` writes, then appends `applied` (actions.py:838-843); if that raises, verification, rollback, `holding` and the outcome never happen, and the key is not marked done. A cleanly truncated write error leaves `failed` unset (actions.py:156-168), so neither `StateWriteFailed` nor `ActionFailedOrUndone` fires (A2). If the incident is handled again, `noop` closes the intent and hides it from the restart (A2), or, past the cooldown and short of `desired` by more than `max_step`, the same key writes again (A5). This contradicts RUNBOOKS.md:316, ACTIONS.md:77 ("no action runs that it cannot record"), :63-64 and :76 ("each key executes at most once"). The one test sets `failed` before the run (test_ops_actions.py:804). The deployed policies are `dry_run` outside drills (deploy/config/actions.yaml:23, :42) and reach `desired` in one step (:18, :37), so A5 there needs the target moved meanwhile; A2 does not.
2. **Reruns claimed before they ran.** superseded/README.md:137, :141 and :149 say C7, C6 and C5 were run on the final image; they were committed at 19:26-19:37 UTC, before batch D began (20:08), and no record exists. :94, :111 and :115-116 claim reruns of 3, C4 and C3, which OPERATING_RECORD.md:135 says never ran.
3. **Stale headline.** README.md:27 (generated; also in RESUME and PROJECT_SUMMARY): 13 of 16 passed, failures 1, 9 and C5, C8 not run, 13 superseded. The committed records give 14 of 16, failures 1 and 9, not run 3, 11 and C3-C7, 16 superseded. Regenerated, C5's failure leaves the headline, because its run was set aside before any rerun.
4. **"Verified" without a run.** The last recorded run is CI_LOCAL_RUN.md:52-75 (`530d1c4`, 16:33-16:49 UTC: 86 rules, 14 scenarios). RUNBOOKS.md:339 ("Verified by: promtool scenario 16 and unit tests") and RESUME.md:27-28 ("checked by 16 promtool scenarios") have no record; no I55 or I58 test has been recorded passing.
5. RUNBOOKS.md:336-337, "a record that was ... never synced was never acknowledged", is false under the deployed `fsync: interval` (deploy/config/sit.yaml:44): records are acknowledged before the sync (SEMANTICS.md:155-158), and a failed timer fsync (service.py:1218-1222) leaves up to an interval of them.
6. Minor: a hold whose reads all fail passes (A4). ACTIONS.md:57-58 says so, but the I55 fix then reduces to the point check.

**Conditions.** 1 fails in part (README.md:27). Traced: 88 rules = 46 alerting + 42 recording (sit-rules.yaml), 16 scenarios (sit-rules.test.yaml), the 15 s hold (deploy/config/actions.yaml). 2 fails (defects 1, 2, 4, 5). 3: rows :80, :82, :83 and :84 hold for what they name; the audit row that :84 lists carries defect 1. 4 holds narrowly: defect 1's writes stay inside bounds and rate limits. 5 fails in part (defect 3; DRILLS.md).

**Verdict: reject.** Strongest objection: the documents promise that no action runs unrecorded and no key runs twice, and a write error between `intent` and `applied` breaks both without a page. What would change it:
- any audit failure after the write treated as a failed execution (log stopped, key marked done), with a test that fails the `applied` append;
- the superseded notes and the generated headline corrected to the records;
- a recorded run of the tests and promtool, or "verified" withdrawn.

## Role 06: streaming algorithms — accept

| Round-2 failure | Now | Evidence |
|---|---|---|
| 1.5-interval wait | fixed | journal.py:240-249 (due from the oldest unsynced record), service.py:1209-1222; J1, J2; stated with the loop-delay term in SEMANTICS.md:155-165, DISASTER_RECOVERY.md:17, journal.py:6-13, RESUME.md:29-30 |
| No test runs the service's timer | fixed, not recorded as run | test_ops_service.py:1129 (`_client` starts `_syncer`, :84-90); test_ops_storage.py:290 |
| Board row :83 | fixed | corrected and dated |
| Minor: dedup flood; grace tick after a 69-day outage | documented | engine.py:113-116; SEMANTICS.md:134-138 (100,000 × 60 s = 69.4 days) |

**New defects.** None in the streaming paths: since `e351fdf`, engine.py changed only in a comment. The new rule raises the fsync rate from 5.0 to 5.9 per second (R). The 0.67 s loop delay traces to results/bench-ops/v3-stall-1000/stall.json (`healthz_ms.max` 666.6), measured at `ffa7838`, before any timer.

**Conditions.** 1 holds (200 ms: sit.yaml:44; 0.67 s; 69 days). 2 holds narrowly: the role's claims cite tests and a design bound, not runs. 3 holds: :83, :85, :104, R1 (service.py:484-490), R6 (:579-588, :693-695). 4 holds. 5 holds: SEMANTICS dates each earlier behaviour.

**Verdict: accept.** Strongest remaining objection: the one-interval bound rests on two tests never recorded as run and on my reproduction; nothing on the cluster compares acknowledged with held records after a machine crash (DISASTER_RECOVERY.md:17 says so), and the loop-delay term was measured before the timer existed. What would change it: a failing run of those tests, or a measured wait beyond the interval plus loop delay.
