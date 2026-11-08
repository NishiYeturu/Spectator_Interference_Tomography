# Final acceptance review, round 2: 05 correctness and 06 streaming algorithms — internal AI review

2026-11-07. Commit reviewed: `e351fdf` (HEAD at the start, branch `engineering/sit-production-platform`). HEAD moved to `2082bf5` during the review: five commits touch only experiments, their tests and the paper, and `93b75e3` adds `verify_hold` (I55) and corrects ACTIONS.md:46-48. None of them is reviewed here; every file is cited at `e351fdf`.

**Method.** Read-only. I read round 1, each remediation commit, and the code, tests and documents cited. No tests run. Three in-process scripts, kept outside the repository, imported `src/` from `git archive e351fdf` and used temporary directories (0.45-0.50 s each):
- S1: `Journal(fsync="interval")`, 200 ms, fake clock; an append 1 ms after a sync; `sync_if_due()` every 100 ms, as `_syncer` calls it: synced 0.299 s after the append.
- S2: `os.fsync` raising EIO inside `append` (`always`): the append raises, yet a reopened journal reads that record back.
- S3: a rotation whose `open` raises ENOSPC: later appends raise `ValueError`, also after space returns; `close()` raises.
- S4: `AuditLog.append` writing half a record and raising ENOSPC, then one append: "line 2 is not JSON", and `AuditLog()` raises. With a failing fsync instead: "line 3: chain broken".
- E1: round 1's late-terminal case: late 1, missing 0.
- E2: `max_close_per_advance=10`, 25-window outage, service path: `check_record` refuses the grace tick; an event at the new time is `future`; catch-up takes 3 ticks.
- E3: `advance(close=False)` over 25 windows, then `advance_limit` ticks: 25 contiguous windows close; a clock 1,000 times too large is still refused.
- E4: `max_dedup_total=3`: three late terminals of unseen requests fill the map; the next new request is `inflight_full`.

Also `df -h /` at 19:09 UTC: 2.8 GB available, 94% used.

## Role 05: correctness and simplicity — reject

| Round-1 failure | Now | Evidence |
|---|---|---|
| C5 contradicted where operators read | partly | Fixed: ARCHITECTURE.md:117, ROLLBACK.md:15, ACTIONS.md:74, :85, README.md:27. DRILLS.md is unchanged since `13a1e55`: :34-35 announces a matrix that is absent and C5 is not mentioned, yet the new ARCHITECTURE.md:106 sends readers there for "which of them held" |
| Full volume stops a restart | partly | Journal fixed (journal.py:176-204; `test_a_failed_append_is_undone_and_the_journal_stays_readable`); the audit log on the same volume is not (defect 1) |
| I50 not on reload | fixed, untested | service.py:1141-1143 |
| fsync finding missing from the matrix | partly | Row added, REVIEW_BOARD.md:83; its "the documents state the real bound" is false (role 06) |
| SEMANTICS recovery claim and gateway 503s | fixed | SEMANTICS.md:230-236; :62-66 matches gateway.py:268-270, 289-292 |
| 2.5-2.6 s figure | fixed | ACTIONS.md:83 "up to 2.67 s": maximum `ttft_p95_1m` 2.667 at t=1794063296.7, `results/drills/error-rate/samples.jsonl` |
| Rate limits count only applied writes | fixed in code | actions.py:644-650, 776; `test_a_write_that_timed_out_or_was_interrupted_counts_against_the_rate_limit`. ACTIONS.md:46-48 still says "counted from the `applied` records" |

**New defects**
1. **The audit log keeps the journal's old defect.** `AuditLog.append` (actions.py:110-119, unchanged since `a867421`) neither removes a partial record nor survives a failed fsync; `seq` and `last_hash` then lag the file (S4). `_init_controller` (service.py:518-531) runs inside `recover()` (:503), so with the deployed `actions_file` (deploy/config/sit.yaml:43) the monitor cannot start. `_repair_torn_tail` (actions.py:92-108) handles only a last line. RUNBOOKS.md:314-321 says "free space, then restart the monitor".
2. **The live cluster is exposed now.** `StateVolumeFillingUp` was already firing in drills C5, 13 and 16 (`pre_existing_alerts` in their `summary.json`); the host disk had 2.8 GB free; the cluster's image is built from `cb77455` (OPERATING_RECORD.md:128), which has the buffered journal. The operating record does not mention the alert, and the runbook describes only the new code.
3. **A failed journal stays up and green.** `/healthz` and `/readyz` ignore it (service.py:937-947), so nothing restarts it. A failed rotation (journal.py:228-234) leaves a closed file and makes shutdown's unguarded `close()` raise (service.py:1217; S3). A record whose fsync fails is refused to its sender but replayed after a restart (S2), against "refused, not lost" (SEMANTICS.md:157-158): harmless for deduplicated events, not for an operator note.
4. **Overstatements.** AUDIT_V3.md:175 calls the I57 fixes "deployed in the image rebuilt after the drills"; no such rebuild is recorded. ACTIONS.md:46-48 contradicts the code (corrected later in `93b75e3`), and neither version says that an attempt stopped by the kill switch's second check (actions.py:776-781) spends the hourly budget and the cooldown. REVIEW_BOARD.md:80 still lists "journal append not fail-stop" as open, beside :82 calling it fixed. C5's other unmet expectation, `SITEarlyWarning` on the untouched `chat/stable` (`false_positive_alerts`), appears in no document.

The rebuilt rate history cannot block forever (entries age out, actions.py:675-682) or admit extra writes: every write but the rollback write follows an intent.

**Conditions.** 1 holds for what I traced: ACTIONS.md:83, and README.md:27's 16 records, 13 passing, failures 1, 9, C5 against `results/drills/*/summary.json`. The exception is the 200 ms bound. 2 fails (defect 4). 3 fails in part (:80 against :82; :83). R3 (state.py:208-217), R4 (actions.py:763, 906-918) and R5 (actions.py:153-189) hold. 4 fails (defects 1-2). 5 fails in part (DRILLS.md; C5's false positive).

**Verdict: reject.** Strongest objection: after a full state volume the documented recovery can leave the monitor unable to start, because the audit log on that volume is written the way the journal was. What would change it:
- a truncating or fail-stop audit append with a test, or the runbook stating the repair;
- DRILLS.md with results, C5 included;
- AUDIT_V3 I57 and REVIEW_BOARD.md:80 corrected;
- the live volume dealt with, or the old image's behaviour stated.

## Role 06: streaming algorithms — reject

| Round-1 failure | Now | Evidence |
|---|---|---|
| `fsync: interval` bound | partly | The timer exists (service.py:1186-1199, journal.py:219-226). "Due" counts from the last sync, so a record appended just after one waits up to 1.5 intervals: 0.299 s at 200 ms (S1). SEMANTICS.md:153-156, DISASTER_RECOVERY.md:17, journal.py:6-10 and RESUME.md:29-30 say about 200 ms. The test calls `sync_if_due` by hand. Its assertion at test_ops_storage.py:283 accepts either outcome. No test runs the service's timer |
| Catch-up after a grace | fixed | engine.py:507-518; `test_windows_behind_a_grace_moved_clock_close_in_steps`; E3 |
| Late terminal also missing | fixed | engine.py:419-425, 444-449, 551-562; tests/ops_helpers.py:121-163; `test_a_late_terminal_event_is_late_and_not_also_missing`; E1 |
| Grace said to wait for telemetry | fixed | SEMANTICS.md:136-139 |

A retired request's bookkeeping holds. In-flight is decremented once (engine.py:555-556) and its expiry entry dropped (:557). Stale index entries are skipped at close (:570-573), and the dedup count follows (:561-562). No window is skipped or counted twice.

**New defects (minor)**
1. Late terminals of never-seen requests now hold deduplication slots for `dedup_retention` (engine.py:423-424); a flood refuses new requests (E4). The capacity note (engine.py:109-113) omits this, and the reference model ignores the bound (tests/ops_helpers.py:147-151), so the property tests cannot see it.
2. In the service, a grace tick after an outage longer than `max_close_per_advance` windows is refused (replay.py:90-91). The clock stays and new events are refused as `future` (E2), against SEMANTICS.md:136-137. At the default (100,000 windows, about 69 days) this is remote; the state the new test builds is reachable in the service only by lowering the limit (a reload or a restore).

**Rows checked.** R1 (service.py:476-482), R3 (:427-428), R6 (:571-580) and the four items of the final-06 row (REVIEW_BOARD.md:102) hold; :83 does not.

**Conditions.** 1 and 2 fail: no test supports the 200 ms bound, and the code allows 300 ms plus loop delay. 3 fails in part (:83). 4 holds, because the loss is now bounded. 5 holds: SEMANTICS dates each earlier behaviour.

**Verdict: reject**, narrowly. Strongest objection: the stated machine-crash recovery point is a third shorter than the 300 ms worst case the code allows, and the board row says the documents are right. What would change it:
- sync when the oldest unsynced record reaches the interval, or state 1.5 × `fsync_interval` plus loop delay in all four places;
- a test that runs the service's timer.
