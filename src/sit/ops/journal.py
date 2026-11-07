"""Write-ahead journal of the engine's inputs, for crash recovery and exact replay.

The service appends every input (a batch of events, a clock tick, a configuration change, an
Alertmanager notification, an operator command) *before* applying it, and acknowledges a batch
to its producer only after the append returned. With ``fsync="always"`` an acknowledged batch
survives a crash of the process or the machine; with ``"interval"`` it survives a crash of the
process (the operating system holds the data) and at most ``interval_ms`` of it can be lost with
the machine; ``"never"`` leaves flushing to the operating system.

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
import json
import logging
import os
import time
import zlib
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

__all__ = ["Journal", "JournalCorrupt", "JournalRecord"]

log = logging.getLogger("sit.ops.journal")
_PREFIX, _SUFFIX = "journal-", ".jsonl"


class JournalCorrupt(RuntimeError):
    pass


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

    # -- opening and recovery ------------------------------------------------------------------

    def open(self) -> Journal:
        self.dir.mkdir(parents=True, exist_ok=True)
        segs = _segments(self.dir)
        for i, (_, path) in enumerate(segs):
            last = i == len(segs) - 1
            self.last_seq = self._scan(path, repair=last, start_seq=self.last_seq)
        if segs:
            path = segs[-1][1]
            self._f = open(path, "ab")  # noqa: SIM115 - kept open for appends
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
        seq = self.last_seq + 1
        line = _encode(seq, kind, data)
        if self._f is None or (self._size + len(line) > self.max_segment_bytes and self._size > 0):
            self._rotate(seq)
        assert self._f is not None
        self._f.write(line)
        self._f.flush()
        self._size += len(line)
        self.bytes_written += len(line)
        self.last_seq = seq
        now = time.monotonic()
        if self.fsync == "always" or (self.fsync == "interval" and
                                      now - self._last_sync >= self.interval_s):  # fmt: skip
            self.sync()
        return seq

    def sync(self) -> None:
        if self._f is not None:
            os.fsync(self._f.fileno())
            self._last_sync = time.monotonic()
            self.fsyncs += 1

    def _rotate(self, first_seq: int) -> None:
        if self._f is not None:
            self.sync()
            self._f.close()
        path = self.dir / f"{_PREFIX}{first_seq:012d}{_SUFFIX}"
        self._f = open(path, "ab")  # noqa: SIM115
        self._size = 0
        with contextlib.suppress(OSError):
            fd = os.open(self.dir, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)

    def close(self) -> None:
        if self._f is not None:
            self.sync()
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
