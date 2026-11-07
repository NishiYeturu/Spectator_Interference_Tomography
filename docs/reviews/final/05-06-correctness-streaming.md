# Final acceptance review: 05 correctness and 06 streaming algorithms — internal AI review

2026-11-07, commit `a867421` (branch `engineering/sit-production-platform`). HEAD moved to `2866236` during the review. That commit changes only OPERATING_RECORD.md, which now records C5 as a failure, and drill 13's record. No finding below changes.

Method: read-only. I ran no tests. I ran four in-process checks of a few milliseconds each against `src/` at this commit: journal sync counting, one failed journal flush, a start-up grace followed by catch-up, and a late terminal event. Their results are quoted below.

## Role 05: correctness and simplicity — reject

**Failed conditions**

1. **Conditions 2, 4 and 5: the controller's failed drill is contradicted where operators read.** Drill C5's committed record (`results/drills/fighting-controller/summary.json`) has `verdict: fail` and "no rollback recorded". Audit record 43 says `succeeded` 0.54 s after the write, and record 44 finds the change undone 16 s later. ARCHITECTURE.md:117 nevertheless says a fought action fails verification and ends `rolled_back`, under the heading "Each line is exercised by a drill" (:106). ROLLBACK.md:15 and ACTIONS.md:74 cite C5 as evidence of the self-rollback. ACTIONS.md was last changed in `4be958e`, before C5 ran (`6526afd`). README.md:27 lists C5 as "not yet run" and names only drills 1 and 9 as failures. DRILLS.md:32-40 promises a results matrix that does not exist. The cause, I55 (verification accepts the first matching read, actions.py:824-830), is open and is stated only in AUDIT_V3.md:173 and, from `2866236`, in OPERATING_RECORD.md. So the audit log can record `succeeded` for a change that did not hold, and ACTIONS.md does not say so.

2. **Condition 4: a full state volume can leave the monitor unable to restart, and the runbook does not say so.** The journal append is not fail-stop; the board lists this as open (REVIEW_BOARD.md:80). I simulated one ENOSPC flush. The refused batch stays in the writer's buffer and is written by the next append, together with a second record that has the same sequence number. Reopening the journal then raises `JournalCorrupt` (journal.py:125-134, 150-160). Recovery means truncating the journal or restoring a backup, and either loses acknowledged inputs. The StateVolumeFillingUp runbook (RUNBOOKS.md:305-313) does not mention this.

3. **Condition 3: rows checked.** These hold as stated:
   - R2: inputs are checked before the append (service.py:594-602), and replay skips failures (state.py:218-223).
   - R3: state.py:207-216.
   - R4: actions.py:758-763, 903-915; key includes opening time, service.py:668.
   - R5: actions.py:160-189 and service.py:525-526.
   - R9: exact fractions (rolling.py:184-205).

   I50's "again on reload" (AUDIT_V3.md:168) is false. Action series are created only in `_init_controller` (service.py:529-531), and a reload calls it only when no controller exists (:1133-1140). The 05 matrix also omits review 05's fsync finding (05 report, line 49; see role 06).

4. **Condition 2, smaller items:**
   - SEMANTICS.md:217 still says recovery "equals never having stopped" while R1 is open. The exception appears only in section 7 (:207-210).
   - SEMANTICS.md:62 says failed requests are never silently dropped. The gateway's 503s for too many request bytes in flight and for all-zero weights return before any lifecycle event or `sit_gateway_requests_total` increment (gateway.py:268-270, 289-292).

5. **Condition 1:** ACTIONS.md:83 gives the stable stream's p95 TTFT after the rollback as 2.5-2.6 s. The error-rate record's `ttft_p95_1m` (drill.py:961-963) peaks at 2.67 s, in three samples 247.7-260.0 s after the fault started (`results/drills/error-rate/samples.jsonl`).

**What holds.** "At most once, never exactly once" holds per execution key:
- `intent` is fsynced before the write (actions.py:110-119, 772-779).
- An open intent becomes `interrupted` and is never retried (:652-658).
- A finished key cannot be re-approved (:903-915).
- The key includes the incident's journaled opening time (service.py:668, 929; replay.py:136-139).

One gap remains: rate limits count only writes that succeeded and were recorded `applied` (actions.py:646-647, 779-784). An interrupted write is therefore not counted after a restart, and a write that timed out but took effect is never counted.

**Strongest remaining objection.** The documents an operator uses before enabling `enforce` say a fought mitigation rolls back, and they cite the drill that showed it does not.

**What would change the verdict:**
- ARCHITECTURE.md:117, ROLLBACK.md:15 and ACTIONS.md:74 corrected to C5's result, with I55 stated in ACTIONS.md.
- README and DRILLS.md showing C5's failure.
- A fail-stop journal append, or the runbook stating what a full volume does.
- I50 extended to reloads.
- The omitted findings added to the 05 matrix.

## Role 06: streaming algorithms — reject

**Failed conditions**

1. **Conditions 2 and 4: the `fsync: interval` durability claim is wrong.** SEMANTICS.md:141-144, journal.py:5-8 and DISASTER_RECOVERY.md:17 say a machine crash loses at most `fsync_interval` (200 ms). The code syncs only inside a later append (journal.py:161-164), and nothing syncs on a timer. In my check, a record appended within 200 ms of the last sync was still unsynced 0.6 s later because no further append came. With `tick: 1s` (sit.yaml:46), acknowledged batches stay exposed for up to about one tick, five times the stated bound. The bound grows with `server.tick`.

2. **Condition 3: the catch-up claims fail after a start-up grace.** 06 R2 says "the service catches up in accepted steps" (REVIEW_BOARD.md:87), and SEMANTICS.md:122-126 says "The service never journals such a tick". The failure runs as follows:
   - Grace ticks move the clock without a limit (engine.py:493-495).
   - `advance_limit` then returns the clock (:474-475), and `check_record` accepts it (replay.py:90-91).
   - The tick is journaled, then raises on every later attempt (engine.py:498-502), so windows never close again.

   I reproduced this with `max_close_per_advance=10` and a 20-window outage. At the deployed default it needs an outage or a restored backup older than about 69 days, and WatermarkStalled would page. No test combines grace and catch-up (test_ops_service.py:524-557, test_ops_engine.py:209).

3. **Condition 2: lateness rules.**
   - A request whose terminal event arrives after its window closed is counted `late` (engine.py:439-440), then finalised as `missing` in its expiry window (:541-548). I reproduced this: one request is reported twice. SEMANTICS.md:30-31 defines missing as no terminal event within `request_timeout`, and :106-109 says the late event is "counted and dropped". A gateway cut off from the monitor for over 30 s does this to every request it finished meanwhile.
   - SEMANTICS.md:127-129 says windows stay open "until telemetry the gateways buffered ... has arrived". The code holds them for a fixed 60 s (service.py:483, 682-683).

**Rows checked that hold:**
- R1: service.py:476-482.
- R3: statuses are exported from start-up (service.py:427-428, 607-609), with TelemetryDropped and WatermarkStalled in the rules.
- R4: its test uses 1 s windows, so it can fail.
- R6: service.py:571-580, 818-866.
- R10: gateway.py:402-477, 692-752.

Expiry order-independence (engine.py:441-450) and the retention rule (:140-144) also hold. R8 remains a disagreement, disclosed at SEMANTICS.md:84-92.

**Strongest remaining objection.** The documented machine-crash loss bound for acknowledged telemetry is not what the journal implements. Review 05 reported this in the first wave, and it never reached a remediation row.

**What would change the verdict:**
- A timer-driven sync, or documents that state the real bound.
- A catch-up that works after the grace has moved the clock, with a test that runs a grace before a catch-up.
- A late terminal event that no longer also produces a `missing` request, or the double report documented.
