"""Write-ahead journal and engine checkpoints: durability, damage handling, recovery equivalence."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap

import pytest
from ops_helpers import run, workload

from sit.checkpoint import CheckpointError
from sit.ops.engine import Engine, EngineConfig
from sit.ops.journal import Journal, JournalCorrupt, JournalRecord
from sit.ops.replay import apply_record, output_digest
from sit.ops.state import RecoveryError, list_checkpoints, load_state, recover, save_state

CFG = EngineConfig(width_s=10.0, allowed_lateness_s=5.0, request_timeout_s=120.0,
                   dedup_retention_s=150.0)  # fmt: skip


def _records(inputs):  # type: ignore[no-untyped-def]
    for kind, data in inputs:
        yield (kind, [e.to_wire() for e in data] if kind == "events" else data)


def test_append_read_rotate_and_compact(tmp_path) -> None:  # type: ignore[no-untyped-def]
    j = Journal(tmp_path, fsync="always", max_segment_bytes=400).open()
    for i in range(50):
        assert j.append("tick", 1000.0 + i) == i + 1
    j.close()
    segs = sorted(tmp_path.glob("journal-*.jsonl"))
    assert len(segs) > 3
    j2 = Journal(tmp_path).open()
    assert j2.last_seq == 50
    assert [r.data for r in j2.read(after_seq=45)] == [1045.0, 1046.0, 1047.0, 1048.0, 1049.0]
    removed = j2.compact(30)
    assert removed >= 1 and next(j2.read()).seq <= 31
    assert j2.append("tick", 1.0) == 51
    j2.close()


def test_torn_tail_is_truncated_and_middle_damage_refused(tmp_path) -> None:  # type: ignore[no-untyped-def]
    j = Journal(tmp_path, fsync="always").open()
    for i in range(10):
        j.append("tick", float(i))
    j.close()
    seg = next(tmp_path.glob("journal-*.jsonl"))
    data = seg.read_bytes()
    seg.write_bytes(data + b'{"seq": 11, "kind": "tick", "da')  # a write torn by a crash
    j2 = Journal(tmp_path).open()
    assert j2.last_seq == 10 and j2.repaired_bytes > 0
    j2.close()
    lines = seg.read_bytes().split(b"\n")
    lines[3] = lines[3].replace(b'"tick"', b'"tock"')  # damage in the middle: CRC mismatch
    seg.write_bytes(b"\n".join(lines))
    with pytest.raises(JournalCorrupt, match="refusing to skip"):
        Journal(tmp_path).open()


def test_out_of_sequence_records_are_refused(tmp_path) -> None:  # type: ignore[no-untyped-def]
    j = Journal(tmp_path).open()
    for i in range(3):
        j.append("tick", float(i))
    j.close()
    seg = next(tmp_path.glob("journal-*.jsonl"))
    lines = seg.read_text().splitlines()
    seg.write_text("\n".join([lines[0], lines[2], lines[1]]) + "\n")
    with pytest.raises(JournalCorrupt):
        Journal(tmp_path).open()


def test_recovery_equals_never_stopping(tmp_path) -> None:  # type: ignore[no-untyped-def]
    inputs = workload(11, n=120)
    recs = list(_records(inputs))
    straight = Engine(CFG)
    expected = output_digest(run(straight, inputs))
    j = Journal(tmp_path / "j", fsync="never").open()
    eng = Engine(CFG)
    outs = []
    for i, (kind, data) in enumerate(recs):
        seq = j.append(kind, data)
        outs += apply_record(eng, JournalRecord(seq, kind, data))
        if i in (100, 300):
            save_state(eng, tmp_path / "ck", seq, keep=2)
        if i == 450:
            break  # "crash": the engine is gone, the journal and checkpoints remain
    j.close()
    j2 = Journal(tmp_path / "j").open()
    seen: list = []
    rec = recover(tmp_path / "ck", j2, lambda: Engine(CFG),
                  lambda e, r: seen.extend(apply_record(e, r)))  # fmt: skip
    assert rec.checkpoint_seq == 301 and rec.replayed == 450 - 300
    rest = []
    for kind, data in recs[451:]:
        rest += apply_record(rec.engine, JournalRecord(0, kind, data))
    # the outputs produced before the crash, the ones replayed after the checkpoint (identical
    # to those produced live after it), and the rest equal the uninterrupted run
    live_before_ckpt = outs[: len(outs) - len(seen)]
    assert output_digest(live_before_ckpt + seen + rest) == expected


def test_damaged_newest_checkpoint_falls_back_to_the_previous(tmp_path) -> None:  # type: ignore[no-untyped-def]
    eng = Engine(CFG)
    run(eng, workload(2, n=30))
    save_state(eng, tmp_path, 10)
    p2 = save_state(eng, tmp_path, 20)
    raw = bytearray(p2.read_bytes())
    raw[-10] ^= 0xFF
    p2.write_bytes(bytes(raw))
    j = Journal(tmp_path / "j").open()
    rec = recover(tmp_path, j, lambda: Engine(CFG), lambda e, r: None)
    assert rec.checkpoint_seq == 10 and rec.skipped_checkpoints
    assert "SHA-256" in rec.skipped_checkpoints[0]


def test_keyed_checkpoints_and_schema_versions(tmp_path) -> None:  # type: ignore[no-untyped-def]
    eng = Engine(CFG)
    p = save_state(eng, tmp_path, 1, key=b"x" * 16)
    load_state(p, key=b"x" * 16)
    with pytest.raises(CheckpointError, match="MAC"):
        load_state(p, key=b"y" * 16)
    raw = p.read_bytes()
    head, _, payload = raw.partition(b"\n")
    h = json.loads(head)
    h["schema"] = 99
    p.write_bytes(json.dumps(h).encode() + b"\n" + payload)
    with pytest.raises(CheckpointError, match="schema 99"):
        load_state(p)


def test_retention_keeps_the_newest(tmp_path) -> None:  # type: ignore[no-untyped-def]
    eng = Engine(CFG)
    for s in range(1, 8):
        save_state(eng, tmp_path, s, keep=3)
    assert [p.name for p in list_checkpoints(tmp_path)] == [
        "state-000000000005.ckpt", "state-000000000006.ckpt", "state-000000000007.ckpt"]  # fmt: skip


def test_sigkill_during_writes_never_corrupts_the_journal(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """A writer killed with SIGKILL mid-stream leaves a journal that opens (at most a torn tail
    is dropped) and whose records are a prefix of what was written."""
    script = textwrap.dedent(f"""
        import sys
        sys.path.insert(0, {str(os.getcwd() + '/src')!r})
        from sit.ops.journal import Journal
        j = Journal({str(tmp_path)!r}, fsync="never").open()
        i = 0
        while True:
            i += 1
            j.append("events", [{{"stream": "s", "id": str(i), "phase": "arrived", "t": i}}] * 20)
    """)  # fmt: skip
    import time

    for _ in range(3):
        before = sum(f.stat().st_size for f in tmp_path.glob("journal-*.jsonl"))
        p = subprocess.Popen([sys.executable, "-c", script])
        # kill it mid-stream: once it has written something (interpreter start-up can take
        # longer than a fixed wait on a loaded machine, which made this test flaky)
        deadline = time.monotonic() + 20
        while (
            time.monotonic() < deadline
            and p.poll() is None
            and sum(f.stat().st_size for f in tmp_path.glob("journal-*.jsonl")) < before + 20_000
        ):
            time.sleep(0.02)
        p.kill()
        p.wait()
        j = Journal(tmp_path).open()
        seqs = [r.seq for r in j.read()]
        assert seqs == list(range(1, len(seqs) + 1)) and seqs
        j.close()


def test_recovery_refuses_a_journal_gap_unless_allowed(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """No usable checkpoint and a journal compacted past record 1: rebuilding from the suffix
    would silently lose requests, budgets and incidents (review 05, M3)."""
    recs = list(_records(workload(3, n=40)))
    j = Journal(tmp_path / "j", fsync="never", max_segment_bytes=2000).open()
    for kind, data in recs[:60]:
        j.append(kind, data)
    save_state(Engine(CFG), tmp_path / "ck", 30, keep=1)
    assert j.compact(30) >= 1
    j.close()
    for p in list_checkpoints(tmp_path / "ck"):
        p.write_bytes(b"damaged")  # the only checkpoint is unusable
    with pytest.raises(RecoveryError, match="journal gap"):
        recover(tmp_path / "ck", Journal(tmp_path / "j").open(), lambda: Engine(CFG),
                lambda e, r: apply_record(e, r))  # fmt: skip
    rec = recover(tmp_path / "ck", Journal(tmp_path / "j").open(), lambda: Engine(CFG),
                  lambda e, r: apply_record(e, r), allow_gap=True)  # fmt: skip
    assert rec.checkpoint is None and rec.replayed > 0


def test_a_record_that_fails_on_replay_is_skipped_not_fatal(tmp_path) -> None:  # type: ignore[no-untyped-def]
    j = Journal(tmp_path / "j", fsync="never").open()
    j.append("tick", 1_800_000_000.0)
    j.append("op", {"op": "ack", "incident": "INC-99999", "t": 1_800_000_001.0})  # unknown
    j.append("tick", 1_800_000_100.0)
    j.close()
    rec = recover(tmp_path / "ck", Journal(tmp_path / "j").open(), lambda: Engine(CFG),
                  lambda e, r: apply_record(e, r))  # fmt: skip
    assert rec.replayed == 3 and rec.failed_records == [2]
    assert rec.engine.clock == 1_800_000_100.0  # the records after it were applied


# --- final review 05 and 06: a failed write is undone; interval syncs happen on a timer ----------


def test_a_failed_append_is_undone_and_the_journal_stays_readable(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """A full volume: the write stops halfway and raises. Before, the record stayed buffered and
    was written by the next append under a reused sequence number, and the journal could not be
    reopened (JournalCorrupt)."""
    import errno

    from sit.ops.journal import Journal

    j = Journal(tmp_path, fsync="never").open()
    assert j.append("events", ["first"]) == 1
    real = j._f

    class Full:
        def write(self, b):  # type: ignore[no-untyped-def]
            real.write(bytes(b)[: len(b) // 2])  # half the record reaches the file
            raise OSError(errno.ENOSPC, "No space left on device")

        def __getattr__(self, name):  # type: ignore[no-untyped-def]
            return getattr(real, name)

    j._f = Full()
    try:
        j.append("events", ["refused"])
        raise AssertionError("the append should have failed")
    except OSError as e:
        assert e.errno == errno.ENOSPC
    j._f = real
    assert j.append("events", ["second"]) == 2  # the refused input took no sequence number
    j.close()
    again = Journal(tmp_path, fsync="never").open()
    assert [(r.seq, r.data) for r in again.read()] == [(1, ["first"]), (2, ["second"])]
    assert again.repaired_bytes == 0
    again.close()


def test_a_journal_that_cannot_undo_a_failed_write_refuses_appends(tmp_path) -> None:  # type: ignore[no-untyped-def]
    import errno

    import pytest

    from sit.ops import journal as jm

    j = jm.Journal(tmp_path, fsync="never").open()
    j.append("events", [1])

    class Broken:
        def write(self, b):  # type: ignore[no-untyped-def]
            raise OSError(errno.EIO, "I/O error")

        def fileno(self) -> int:
            return -1  # ftruncate fails too

    real, j._f = j._f, Broken()
    with pytest.raises(OSError):
        j.append("events", [2])
    j._f = real
    with pytest.raises(jm.JournalFailed):
        j.append("events", [3])
    j.close()


def test_interval_sync_happens_without_a_further_append(tmp_path) -> None:  # type: ignore[no-untyped-def]
    import time

    from sit.ops.journal import Journal

    j = Journal(tmp_path, fsync="interval", interval_ms=50).open()
    j.append("events", [1])  # the first append syncs (the interval has passed since time 0)
    synced = j.fsyncs
    j.append("events", [2])  # within the interval: not synced yet
    assert j.fsyncs == synced and j._dirty
    time.sleep(0.06)
    j.sync_if_due()
    assert j.fsyncs == synced + 1 and not j._dirty
    assert not j.sync_if_due()  # nothing new to sync
    j.close()


def test_an_interval_journal_on_its_timer_syncs_every_record_within_one_interval(  # type: ignore[no-untyped-def]
    tmp_path, monkeypatch
) -> None:
    """Final review 06, round 2: "due" counted from the last sync, so a record appended just
    after one waited one and a half intervals. With the timer every half interval, a record is
    synced within one interval of its append, wherever it falls between two syncs."""
    from sit.ops import journal as jm

    now = [1000.0]
    monkeypatch.setattr(jm.time, "monotonic", lambda: now[0])
    j = jm.Journal(tmp_path, fsync="interval", interval_ms=200).open()
    j.append("events", [0])  # syncs: the interval has passed since time 0
    worst = 0.0
    for k in range(1, 40):
        appended = now[0] = now[0] + 0.001 + 0.0137 * k % 0.2  # anywhere between two timer calls
        j.append("events", [k])
        tick = 0.1 * (int(appended / 0.1) + 1)  # the timer's next call (every half interval)
        while j._dirty:
            now[0] = tick
            j.sync_if_due()
            tick += 0.1
        worst = max(worst, now[0] - appended)
    assert worst <= 0.2 + 1e-9
    j.close()


def test_a_failed_fsync_in_an_append_removes_the_refused_record(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Final review 05, round 2: the input whose append raised was refused to its sender, yet its
    record stayed in the file and was replayed after a restart."""
    import errno

    from sit.ops import journal as jm

    j = jm.Journal(tmp_path, fsync="always").open()
    j.append("events", ["kept"])
    real = os.fsync

    def failing(fd: int) -> None:
        raise OSError(errno.EIO, "I/O error")

    monkeypatch.setattr(jm.os, "fsync", failing)
    with pytest.raises(OSError):
        j.append("events", ["refused"])
    assert j.failed and "fsync failed" in j.failed
    with pytest.raises(jm.JournalFailed):
        j.append("events", ["after"])
    j.close()  # never raises, even with fsync failing
    monkeypatch.setattr(jm.os, "fsync", real)
    again = jm.Journal(tmp_path, fsync="always").open()
    assert [r.data for r in again.read()] == [["kept"]]
    assert again.append("events", ["next"]) == 2
    again.close()


def test_a_journal_that_cannot_create_a_segment_refuses_appends_and_closes(  # type: ignore[no-untyped-def]
    tmp_path, monkeypatch
) -> None:
    """Final review 05, round 2: a failed rotation left a closed file, later appends raised
    ValueError, and shutdown's close() raised."""
    import builtins
    import errno

    from sit.ops import journal as jm

    j = jm.Journal(tmp_path, fsync="never", max_segment_bytes=200).open()
    j.append("events", ["x" * 150])
    real_open = builtins.open

    def no_space(path, *a, **kw):  # type: ignore[no-untyped-def]
        if str(path).startswith(str(tmp_path)) and "journal-" in str(path):
            raise OSError(errno.ENOSPC, "No space left on device")
        return real_open(path, *a, **kw)

    monkeypatch.setattr(builtins, "open", no_space)
    with pytest.raises(jm.JournalFailed):
        j.append("events", ["y" * 150])  # needs a new segment
    with pytest.raises(jm.JournalFailed):
        j.append("events", ["z"])
    j.close()
    monkeypatch.setattr(builtins, "open", real_open)
    again = jm.Journal(tmp_path, fsync="never").open()
    assert [r.seq for r in again.read()] == [1]
    again.close()
