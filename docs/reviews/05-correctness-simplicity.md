# Review 05: correctness and simplicity of the operations engine

Internal AI review (reviewer 05). This was a read-only review: I ran no tests or services, and the only thing I executed was the float expression `0.1/(1-0.9)`.

## 1. Scope and what I examined

I read SEMANTICS.md, the `src/sit/ops/` modules (engine through cli), `sit/detector.py` and `sit/sketch.py`, the six `tests/test_ops_*` files and `ops_helpers.py`, and cross-checked the actions, architecture, runbook, disaster-recovery and Prometheus-rule documents. The core design (one consumer, a deterministic engine, a CRC-protected journal) is right. The defects below are where the code leaves it.

## 2. Major defects

**M1. Configuration changes bypass the journal, so recovery does not equal never stopping (question a).** `reload()` reconfigures the engine directly from the HTTP or SIGHUP task (service.py:801). It then awaits `update_policy` (811-812) and only afterwards appends a `config` record (815). That record holds just the revision and a change list, and `apply_record` treats it as a no-op (replay.py:83-84). Start-up reconciliation runs after replay (service.py:339-346). So replay from an older checkpoint applies later inputs under the old configuration. A fresh replay, or `sit journal replay` (cli.py:303-324), uses today's configuration throughout. Inputs consumed during the await are journaled before the change but applied after it. This contradicts service.py:11-13, journal.py:3-4 and SEMANTICS.md:181-186. The recovery test journals only events and ticks (test_ops_storage.py:75-102).

**M2. Inputs are journaled before validation, so one bad record makes the state unrecoverable.** The consumer appends, then applies, then logs and continues on an exception (service.py:398-410). `recover()` replays with no error handling (state.py:170-173). Three kinds of record raise deterministically on replay:
- `{"alerts":[1]}` posted to /v1/alertmanager. The handler checks only that the body is an object (service.py:619-620), and the converter calls `.get` on each element (replay.py:31-35). Any holder of the ingest token can send this.
- An operator command that names an unknown incident, acks a resolved one, or carries an invalid note or classification (incidents.py:190-226).
- A tick refused by `max_close_per_advance` (engine.py:376-380).

A crash before the next checkpoint then turns into a crash loop. The error message recommends `sit journal repair` (journal.py:129-133), which does not exist (cli.py:506-511).

**M3. Recovery silently replays a truncated journal.** When no checkpoint loads, `recover()` replays into `fresh()` (state.py:160-173). It never checks that the first replayed record is `checkpoint_seq + 1`, and neither does `_scan` (journal.py:125). Compaction deletes everything up to the oldest checkpoint (service.py:494-495), so this path builds state from a suffix of the journal: arrivals are lost, budgets and incidents reset, and incident numbering restarts. It is triggered by a changed checkpoint key (state.py:129-134) or a schema bump, whose error message recommends exactly this path (state.py:124-128). DISASTER_RECOVERY.md:94-97 concedes the result is correct "only if the journal still holds every record"; the code never checks that.

**M4. Action idempotency has holes (question b; ACTIONS.md:30-34, 69).**
- **Repeated approval re-runs an action.** `approve()` adds the key to an approvals set that is never consumed, and removes it from `done_keys` regardless of its state (actions.py:717-720). A repeated approve re-arms a key that already succeeded. The next notification then writes a second `intent` for that key unless the no-op, cooldown or rate checks stop it (609-616). `ControllerMachine` has no approve rule (test_ops_actions.py:184-262).
- **Incident ids are reused after a reset.** Keys hash the incident id (544-547). The id is a per-engine counter (incidents.py:109-112), but `done_keys` is rebuilt from the audit log, which outlives the engine (actions.py:519-540). After any reset (M3, a wipe to escape M2, or an immutable-config change, engine.py:646-648), ids restart at INC-00001. Remediation for new incidents is then skipped as `already_done`. M1 does the same in both directions: live and recovered numbering diverge, so actions are skipped or repeated.
- **A failed audit append leaves the key runnable.** The final audit append comes before `done_keys.add` (actions.py:631-632). If it fails after the write (for example on a full volume), the key stays runnable in this process.

**M5. The API kill switch and approvals are lost on restart.** Both are held in memory (actions.py:136, 509). `h_kill` only writes an audit record (service.py:725-727), and `_recover` ignores records without a key (actions.py:522-525). The tests hide this: the state machine's restart reuses the same `KillSwitch` object (test_ops_actions.py:202-205, 228-230), and the service restart test never checks the switch (test_ops_service.py:161-181).

**M6. Dropped input is invisible, and a fresh engine trusts its first timestamp.**
- **Ingest statuses are not exported.** The engine's late, future and limit statuses never reach Prometheus. `apply_record` discards them (replay.py:57-59), and `sit_ingest_records_total` gets only `invalid_*`, `wrong_shard` and `accepted` (service.py:580-606). SEMANTICS.md:95-96 and RUNBOOKS.md:130 nevertheless point operators to `{status="late"}`.
- **The first event sets the window grid.** Before the first tick, the grid is initialised from the first event without the future check (engine.py:296-298, 308-311). HTTP starts before the ticker (service.py:453, 888-889). On a fresh state, a first event stamped in milliseconds makes every later event late, with no alert (MonitorNotIngesting watches only `accepted`, sit-rules.yaml:529-532). A very old first event makes every tick raise, and each such tick is an M2 poison record.

**M7. DetectorFailed is permanent, and the runbook mitigation does nothing.** `detector_error` is never cleared, detector templates exist only from `Engine.__init__`, and both persist in checkpoints (engine.py:254, 520-529, 603-605). Recovery compares only the engine config and the SLO digest (service.py:339-341). So the runbook's "restart or reload" (RUNBOOKS.md:85-87) changes nothing, and a new detector bundle is silently ignored once a checkpoint exists.

**M8. The reference model re-types the engine's logic and hides a false invariant (question d).** `reference_counts` (ops_helpers.py:103-159) copies the engine's rules: clock initialisation (134-141 vs engine.py:296-309), the late rule (148 vs 335), and expiry keyed on the first event *received* (150 vs 343-345). It checks only outcome counts and never forgets request ids.

The shared expiry rule breaks the contract. A request with no terminal event becomes missing in a window that depends on delivery order. For example, take `arrived` 0.2 s before a window boundary and `first_token` 0.3 s after it. Delivered in order, the request expires in window k. Delivered reversed, within the lateness bound, it expires in k+1. This contradicts SEMANTICS.md:38 and 101-103.

The reorder test cannot detect this. Ticks fall every 2 s from a T0 that is a multiple of the window width (ops_helpers.py:69-77), so every window boundary is also a batch boundary and a shuffle never crosses one.

## 3. Minor defects

- **Float burn-rate comparison.** Burn rates are compared as floats (rolling.py:170-189). With an objective of 0.9, exactly 10% bad gives 1.0000000000000002 (evaluated), so a `burn_rate: 1` rule fires exactly at budget. The "exact" property test (test_ops_units.py:181-187) is a tautology: both sides use the same k (slo.py:430-434).
- **Dead streams look healthy.** Retiring an idle stream drops its signals, which the alert tracker reads as false (engine.py:627-632; alerting.py:274-279). A dead stream's StreamSilent alert therefore resolves after `stream_idle_ttl`.
- **Unvalidated retention relation.** `stream_idle_ttl_s >= dedup_retention_s` is not validated (engine.py:121-139).
- **Action reports dropped.** Action reports are discarded when the queue is full (service.py:379-380).
- **Backup (question c).** The snapshot is consistent, but a failed checkpoint is swallowed, so the backup ships an older one (service.py:484-487, 755-756). The outputs file is unflushed, is never rewritten on replay, and is collected from a fixed path (service.py:356, 427-432; backup.py:77-79). The archive is built in memory, inside the event loop (backup.py:86-95).
- **Authorization timestamps.** Naive timestamps are read as host-local time, and `Z` fails to parse on Python 3.10 (actions.py:159).
- **fsync loss bound.** The real bound is max(interval, gap to the next append) (journal.py:160-163).
- **Journal append failure.** It is not fail-stop (service.py:407-410), so a sequence number may be reused (not executed).
- **Audit log.** There is no torn-tail repair, so a crash mid-append blocks start-up (actions.py:112-116).
- **Unbounded growth.** `_by_key` and timelines (incidents.py:99-114), controller sets (actions.py:509-514), and uncapped `cum_slo` export (service.py:200-201).

## 4. Missing technical evidence

- `docs/platform/BENCHMARKS.md` is cited (rolling.py:11; ARCHITECTURE.md:92, 99; DISASTER_RECOVERY.md:15) but does not exist.
- No service-level recovery test includes config, operator or Alertmanager records.
- No test delivers duplicates after `dedup_retention`.
- No test pins the layout behind `STATE_SCHEMA = 1` (state.py:47).
- The test cited in SEMANTICS §9 never touches the action controller (test_ops_units.py:307-334).

## 5. Reproducibility concerns

`sit journal replay` is offered as the proof that the same inputs give the same decisions (replay.py:1-7). Because of M1 and M3, it cannot reproduce a run that reloaded its configuration or compacted its journal, and it does not warn when that happens.

## 6. Security or operational risks

- M2 lets any ingest-token holder make the monitor unrestartable.
- M4 and M5 matter as soon as `enforce` is used; today it is used only in drills (ACTIONS.md:8-13).
- Checkpoint pickling and backups run inside the event loop. Checkpoints at 10,000 streams were reported as taking several seconds before the storage change (AUDIT_V3.md:120), and the later measurement is in the missing file. Probes can fail during these stalls.
- An operator who wipes state but keeps the audit log, which is the natural response to M2 or M3, triggers M4's id reuse.

## 7. Concrete remediation requirements

- **R1:** Route reload and start-up reconciliation through the consumer. Journal the full parsed configuration before applying it, and make `apply_record` apply it.
- **R2:** Validate Alertmanager payloads and operator commands before journaling. Make `apply_record` total, so that bad input becomes a deterministic rejection and never an exception. Implement `sit journal repair` or remove the reference to it.
- **R3:** `recover()` refuses any sequence gap unless an explicit override is given.
- **R4:** `approve` accepts only keys that are awaiting approval and have no final record, and an approval is consumed when used. Incident ids stay unique across resets. `done_keys` is updated before the final audit append.
- **R5:** Persist the API kill switch and approvals, and restore them on start-up.
- **R6:** Export the ingest statuses and alert on late or future ratios. Advance the clock before accepting the first batch.
- **R7:** Re-attach detectors on reload or restart, clear `detector_error`, and fix the runbook.
- **R8:** Make expiry independent of delivery order (use the earliest event time), and write an independent reference model.
- **R9:** Compare burn rates exactly, using rational arithmetic.

## 8. Verification tests I would require

| Test | Action | Pass condition |
|---|---|---|
| V1 | Reload with a new `window_slo`, SIGKILL before the next checkpoint, restart | Output digest equals an uninterrupted run, as does `sit journal replay` |
| V2 | Post `{"alerts":[1]}`, ack `INC-99999`, SIGKILL, restart | `/readyz` is 200 and state equals the live state |
| V3 | Compact the journal, invalidate every checkpoint | Recovery raises |
| V4 | Rules for approving any key, repeated approval, and a reset that keeps the audit log | At most one `intent` per physical incident and action; incidents after the reset still act |
| V5 | Engage the API kill switch, restart | Still engaged |
| V6 | Fresh state, first event at t×1000, then normal traffic | Refused as future, windows close, counters exported |
| V7 | Trigger DetectorFailed, restart | The alert resolves within two windows |
| V8 | Deliver an incomplete request in any order across ticks, within the lateness bound | Identical windows |
| V9 | Objective 0.9, 1 bad in 10, `burn_rate: 1` | Does not fire |

## 9. Residual uncertainty

- I have no execution evidence for the partial-write behaviour or for how long the event loop stalls.
- I did not check whether any drill exercised these paths.
- The gateway and the Prometheus rule generation were out of scope.

## 10. Verdict

**Accept with required changes.** The architecture is right-sized: one process, one consumer, a deterministic engine and a checksummed journal, and no message broker. But each central claim of the contract fails under a routine operation. A configuration reload breaks "recovery equals never stopping". A checkpoint-key change makes recovery silently skip inputs, which the contract says it never does. A repeated approval breaks "each action key runs at most once". The tests cited as evidence are partly tautological or cannot see these failures. R1–R5 must land and V1–V5 must pass before `enforce` is authorized anywhere, and SEMANTICS.md must not claim these properties until then.
