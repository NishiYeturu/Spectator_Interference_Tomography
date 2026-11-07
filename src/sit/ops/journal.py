"""Write-ahead journal of the engine's inputs, for crash recovery and exact replay.

The service appends every input (a batch of events, a clock tick, a configuration change, an
Alertmanager notification, an operator command) *before* applying it, and acknowledges a batch
to its producer only after the append returned. With ``fsync="always"`` an acknowledged batch
survives a crash of the process or the machine; with ``"interval"`` it survives a crash of the
process (the operating system holds the data), and a machine crash loses at most the records
appended in the last ``interval_ms`` before it, plus however long the event loop was delayed: the
service calls :meth:`Journal.sync_if_due` on a timer every half interval, and it syncs once the
oldest unsynced record is half an interval old (before, nothing synced until the next append:
final review 06; then a record appended just after a sync could wait one and a half intervals:
final review 06, round 2). Event-loop stalls of up to 0.67 s were measured at the stream bound
(AUDIT_V3 I40). ``"never"`` leaves flushing to the operating system.

A failed write (a full volume) is undone: the partial record is truncated away and the append
raises, so the caller refuses that input and later appends continue from a consistent file. A
failed fsync inside an append also removes that append's record, so a refused input is not
replayed after a restart. If the truncation fails, if an fsync fails, or if a new segment cannot
be created, the journal stops accepting appends (:class:`JournalFailed`, :attr:`Journal.failed`)
until it is reopened: a buffered record written later under a reused sequence number made the
journal unreadable on restart (final review 05). :meth:`Journal.close` never raises.

Format: segment files ``journal-<first seq>.jsonl``, one record per line::

    {"seq": 41, "kind": "events", "data": [...]} 1a2b3c4d

where the last field is the CRC-32 of the JSON text. Reading stops at the first record that does
not parse or whose CRC does not match. A damaged record at the very end of the newest segment is a
write torn by a crash: :meth:`Journal.open` truncates it (and says so). Damage anywhere else is
refused with :class:`JournalCorrupt`, because skipping records would silently change the state.

Recovery: load the newest valid checkpoint (it records the last sequence number it includes),
then replay the journal records after it (``sit.ops.state.recover``). Segments wholly covered by
the oldest retained checkpoint are deleted by :meth:`Journal.compact`.
"""

from __future__ import annotations

import contextlib
import errno
import json
import logging
import os
import time
import zlib
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

__all__ = ["Journal", "JournalCorrupt", "JournalFailed", "JournalRecord"]

log = logging.getLogger("sit.ops.journal")
_PREFIX, _SUFFIX = "journal-", ".jsonl"


class JournalCorrupt(RuntimeError):
    pass


class JournalFailed(RuntimeError):
    """The journal could not undo a failed write or sync and refuses further appends."""


@dataclass(frozen=True)
class JournalRecord:
    seq: int
    kind: str
    data: Any


def _encode(seq: int, kind: str, data: Any) -> bytes:
    body = json.dumps({"seq": seq, "kind": kind, "data": data}, separators=(",", ":"),
                      allow_nan=False)  # fmt: skip
    crc = zlib.crc32(body.encode()) & 0xFFFFFFFF
    return f"{body} {crc:08x}\n".encode()


def _decode(line: bytes) -> JournalRecord | None:
    try:
        text = line.decode()
        body, crc = text.rstrip("\n").rsplit(" ", 1)
        if not text.endswith("\n") or int(crc, 16) != zlib.crc32(body.encode()) & 0xFFFFFFFF:
            return None
        obj = json.loads(body)
        return JournalRecord(int(obj["seq"]), str(obj["kind"]), obj["data"])
    except (ValueError, KeyError, UnicodeDecodeError, TypeError):
        return None


def _segments(directory: Path) -> list[tuple[int, Path]]:
    out = []
    for p in directory.glob(f"{_PREFIX}*{_SUFFIX}"):
        try:
            out.append((int(p.name[len(_PREFIX) : -len(_SUFFIX)]), p))
        except ValueError:
            continue
    return sorted(out)


class Journal:
    def __init__(self, directory: str | Path, fsync: str = "interval", interval_ms: float = 200.0,
                 max_segment_bytes: int = 64 << 20) -> None:  # fmt: skip
        if fsync not in ("always", "interval", "never"):
            raise ValueError("fsync must be always, interval or never")
        self.dir = Path(directory)
        self.fsync = fsync
        self.interval_s = interval_ms / 1000.0
        self.max_segment_bytes = int(max_segment_bytes)
        self._f: Any = None
        self._size = 0
        self._last_sync = 0.0
        self.last_seq = 0
        self.repaired_bytes = 0
        self.fsyncs = 0
        self.bytes_written = 0
        self._dirty = False  #: appended since the last sync
        self._dirty_since = 0.0  #: monotonic time of the oldest record not yet synced
        self._failed: str | None = None

    @property
    def failed(self) -> str | None:
        """Why the journal refuses appends, or ``None`` while it accepts them."""
        return self._failed

    # -- opening and recovery ------------------------------------------------------------------

    def open(self) -> Journal:
        self.dir.mkdir(parents=True, exist_ok=True)
        segs = _segments(self.dir)
        for i, (_, path) in enumerate(segs):
            last = i == len(segs) - 1
            self.last_seq = self._scan(path, repair=last, start_seq=self.last_seq)
        if segs:
            path = segs[-1][1]
            # unbuffered: no record can wait in a userspace buffer to be written later, after a
            # failed append, under a sequence number that was reused (final review 05)
            self._f = open(path, "ab", buffering=0)  # noqa: SIM115 - kept open for appends
            self._size = path.stat().st_size
        return self

    def _scan(self, path: Path, repair: bool, start_seq: int) -> int:
        """Validate one segment; return its last sequence number."""
        good_end = 0
        last = start_seq
        with open(path, "rb") as f:
            data = f.read()
        pos = 0
        while pos < len(data):
            nl = data.find(b"\n", pos)
            line = data[pos:] if nl < 0 else data[pos : nl + 1]
            rec = _decode(line)
            if rec is None or (last and rec.seq != last + 1):
                is_tail = nl < 0 or nl + 1 == len(data)
                if repair and rec is None and is_tail:
                    break  # a write torn by a crash, at the end of the newest segment
                raise JournalCorrupt(
                    f"{path.name}: record at byte {pos} is damaged or out of sequence (expected "
                    f"seq {last + 1}); refusing to skip it. Restore the state from a backup "
                    "(docs/operations/DISASTER_RECOVERY.md); to keep what is before the damage "
                    f"instead, truncate the file at byte {pos} by hand after deciding what to lose"
                )
            last = rec.seq
            pos += len(line)
            good_end = pos
        if good_end < len(data):
            self.repaired_bytes += len(data) - good_end
            log.warning("journal %s: truncating a torn tail of %d bytes", path.name,
                        len(data) - good_end)  # fmt: skip
            with open(path, "r+b") as f:
                f.truncate(good_end)
                f.flush()
                os.fsync(f.fileno())
        return last

    # -- appending --------------------------------------------------------------------------------

    def append(self, kind: str, data: Any) -> int:
        if self._failed is not None:
            raise JournalFailed(f"the journal refuses appends after an error: {self._failed}")
        seq = self.last_seq + 1
        line = _encode(seq, kind, data)
        if self._f is None or (self._size + len(line) > self.max_segment_bytes and self._size > 0):
            self._rotate(seq)
        assert self._f is not None
        try:
            view = memoryview(line)
            while view:
                n = self._f.write(view)
                if not n:
                    raise OSError(errno.EIO, "short write to the journal")
                view = view[n:]
        except Exception as e:
            self._undo_partial(e)
            raise
        before = self._size
        self._size += len(line)
        self.bytes_written += len(line)
        now = time.monotonic()
        if not self._dirty:
            self._dirty_since = now
        self._dirty = True
        if self.fsync == "always" or (
            self.fsync == "interval" and now - self._last_sync >= self.interval_s
        ):
            try:
                self.sync()  # on failure the journal is now failed (fail-stop)
            except OSError:
                # this input is refused: take its record out, so a restart does not replay it
                with contextlib.suppress(OSError):
                    os.ftruncate(self._f.fileno(), before)
                    self._size = before
                raise
        self.last_seq = seq
        return seq

    def _undo_partial(self, err: Exception) -> None:
        """Truncate a partly written record away, or stop accepting appends if that fails."""
        assert self._f is not None
        try:
            os.ftruncate(self._f.fileno(), self._size)
            log.warning("journal append failed (%s); the partial record was removed", err)
        except OSError as e:
            self._failed = f"{err}; removing the partial record failed: {e}"
            log.error("journal append failed and could not be undone: %s", self._failed)

    def sync(self) -> None:
        if self._f is not None:
            try:
                os.fsync(self._f.fileno())
            except OSError as e:
                # after a failed fsync the kernel's copy of the data is in doubt: stop (fail-stop)
                self._failed = f"fsync failed: {e}"
                log.error("journal fsync failed; refusing further appends: %s", e)
                raise
            self._last_sync = time.monotonic()
            self.fsyncs += 1
            self._dirty = False

    def sync_if_due(self) -> bool:
        """Under ``fsync="interval"``, sync once the oldest record not yet synced is half the
        interval old. Called on a timer every half interval (the service's ``_syncer``), no record
        waits longer than about the interval, plus the timer's own delay. Returns whether it
        synced."""
        if (self.fsync == "interval" and self._dirty and self._failed is None
                and time.monotonic() - self._dirty_since >= self.interval_s / 2):  # fmt: skip
            self.sync()
            return True
        return False

    def _rotate(self, first_seq: int) -> None:
        if self._f is not None:
            self.sync()
            self._f.close()
            self._f = None
        path = self.dir / f"{_PREFIX}{first_seq:012d}{_SUFFIX}"
        try:
            self._f = open(path, "ab", buffering=0)  # noqa: SIM115
        except OSError as e:  # no new segment (a full volume): stop, never write to a closed file
            self._failed = f"could not create {path.name}: {e}"
            log.error("journal rotation failed; refusing further appends: %s", e)
            raise JournalFailed(
                f"the journal refuses appends after an error: {self._failed}"
            ) from e
        self._size = 0
        with contextlib.suppress(OSError):
            fd = os.open(self.dir, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)

    def close(self) -> None:
        """Sync and close. Never raises: a failed final sync is logged (the journal is then in
        its failed state, and recovery reads what reached the file)."""
        if self._f is not None:
            try:
                if self._failed is None:
                    self.sync()
            except OSError as e:
                log.error("journal: the final sync failed: %s", e)
            finally:
                with contextlib.suppress(OSError):
                    self._f.close()
                self._f = None

    # -- reading and compaction -------------------------------------------------------------------

    def read(self, after_seq: int = 0) -> Iterator[JournalRecord]:
        """Every record with ``seq > after_seq``, in order (call after :meth:`open`)."""
        if self._f is not None:
            self._f.flush()
        for _, path in _segments(self.dir):
            with open(path, "rb") as f:
                for line in f:
                    rec = _decode(line)
                    if rec is None:
                        raise JournalCorrupt(f"{path.name}: damaged record while reading")
                    if rec.seq > after_seq:
                        yield rec

    def compact(self, upto_seq: int) -> int:
        """Delete segments whose records all have ``seq <= upto_seq``; return how many."""
        segs = _segments(self.dir)
        removed = 0
        for i, (first, path) in enumerate(segs):
            nxt = segs[i + 1][0] if i + 1 < len(segs) else None
            if nxt is not None and nxt - 1 <= upto_seq:
                path.unlink()
                removed += 1
            elif nxt is None or first > upto_seq:
                break
        return removed

    def size_bytes(self) -> int:
        return sum(p.stat().st_size for _, p in _segments(self.dir))
