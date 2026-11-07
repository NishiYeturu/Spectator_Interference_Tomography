"""Checkpoints of the whole engine, and recovery from checkpoint plus journal.

A checkpoint is written exactly like a detector checkpoint (:mod:`sit.checkpoint`): one JSON
header line, then a pickle payload; written to a temporary file, flushed, ``fsync``-ed and
renamed, so a crash leaves the old or the new file, never a mix. The header records the format
and **state schema version**, the library version, the journal sequence number the state
includes, the configuration revisions, the payload's SHA-256 and, with a key, an HMAC. Loading
checks all of that *before* unpickling, and unpickles through the same allowlist (classes of
``sit``, NumPy reconstructors, builtins); with a key a file this deployment did not write is never
unpickled.

**Schema versions.** ``STATE_SCHEMA`` changes whenever the engine's pickled layout changes. A
checkpoint of another schema is refused with a clear message; the recovery path for an upgrade is
to start from an empty state and replay the journal (inputs are versioned separately and stay
readable), never to unpickle a layout the code does not understand.

**Retention.** The newest ``keep`` checkpoints are kept; :func:`recover` falls back to an older
one when the newest is damaged, and replays the journal from that checkpoint's sequence number.
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import io
import json
import logging
import os
import pickle
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sit.checkpoint import AUTH, CheckpointError, _check_key, _mac, _Unpickler
from sit.ops.engine import Engine
from sit.ops.journal import Journal, JournalRecord

__all__ = [
    "STATE_SCHEMA",
    "Recovered",
    "RecoveryError",
    "list_checkpoints",
    "load_state",
    "recover",
    "save_state",
]

log = logging.getLogger("sit.ops.state")
FORMAT = "sit-engine-state"
VERSION = 1
STATE_SCHEMA = 1
_PREFIX, _SUFFIX = "state-", ".ckpt"


def _fsync_dir(d: Path) -> None:
    with contextlib.suppress(OSError):
        fd = os.open(d, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def save_state(engine: Engine, directory: str | Path, seq: int, key: bytes | None = None,
               keep: int = 3, extra: dict[str, Any] | None = None) -> Path:  # fmt: skip
    """Write ``engine`` (which includes every journal record up to ``seq``) atomically."""
    from sit import __version__

    d = Path(directory)
    d.mkdir(parents=True, exist_ok=True)
    payload = pickle.dumps(engine, protocol=5)
    header: dict[str, Any] = {
        "format": FORMAT, "version": VERSION, "schema": STATE_SCHEMA, "sit": __version__,
        "seq": int(seq), "created": time.time(), "engine_revision": engine.cfg.revision,
        "slo_revision": engine.slos.revision if engine.slos is not None else None,
        "slo_digest": engine.slos.digest if engine.slos is not None else None,
        "sha256": hashlib.sha256(payload).hexdigest(), **(extra or {}),
    }  # fmt: skip
    if key is not None:
        header["auth"] = AUTH
        header["mac"] = _mac(_check_key(key), header, payload)
    path = d / f"{_PREFIX}{seq:012d}{_SUFFIX}"
    fd, tmp = tempfile.mkstemp(dir=d, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(json.dumps(header).encode() + b"\n")
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise
    _fsync_dir(d)
    for old in list_checkpoints(d)[:-keep] if keep > 0 else []:
        with contextlib.suppress(OSError):
            old.unlink()
    return path


def list_checkpoints(directory: str | Path) -> list[Path]:
    """Checkpoint files, oldest first."""
    d = Path(directory)
    if not d.exists():
        return []
    return sorted(d.glob(f"{_PREFIX}*{_SUFFIX}"))


#: the longest header line read (a header is a few hundred bytes; this only stops a file without
#: a newline from being read whole)
_MAX_HEADER = 1 << 20


def _parse_header(head: bytes) -> dict[str, Any]:
    try:
        header = json.loads(head) if head.endswith(b"\n") else None
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise CheckpointError("not an engine checkpoint (bad header)") from e
    if not isinstance(header, dict) or header.get("format") != FORMAT:
        raise CheckpointError("not an engine checkpoint")
    return header


def read_header(path: str | Path) -> dict[str, Any]:
    """The header of a checkpoint, reading only its first line (the service reads the oldest
    checkpoint's header after every checkpoint: reading the whole file there cost twice the
    checkpoint's size every minute, review 02 defect 3)."""
    with open(path, "rb") as f:
        return _parse_header(f.readline(_MAX_HEADER))


def load_state(path: str | Path, key: bytes | None = None) -> tuple[Engine, dict[str, Any]]:
    """Check and load a checkpoint. Memory: one copy of the payload (read once, hashed and MACed
    incrementally, unpickled from the same buffer) plus the engine it holds (review 02, R4)."""
    with open(path, "rb") as f:
        header = _parse_header(f.readline(_MAX_HEADER))
        payload = f.read()
    if header.get("version") != VERSION:
        raise CheckpointError(f"unsupported checkpoint format version {header.get('version')!r}")
    if header.get("schema") != STATE_SCHEMA:
        raise CheckpointError(
            f"checkpoint has state schema {header.get('schema')!r}, this version reads "
            f"{STATE_SCHEMA}: start from an empty state and replay the journal instead"
        )
    if key is not None:
        mac = header.get("mac")
        if header.get("auth") != AUTH or not isinstance(mac, str):
            raise CheckpointError("checkpoint is not authenticated, but a key was given")
        if not hmac.compare_digest(mac, _mac(_check_key(key), header, payload)):
            raise CheckpointError("checkpoint MAC does not verify (wrong key, or the file changed)")
    if hashlib.sha256(payload).hexdigest() != header.get("sha256"):
        raise CheckpointError("checkpoint payload does not match its SHA-256 (corrupt or edited)")
    obj = _Unpickler(io.BytesIO(payload), ()).load()
    if not isinstance(obj, Engine):
        raise CheckpointError("checkpoint does not hold an Engine")
    return obj, header


@dataclass
class Recovered:
    engine: Engine
    checkpoint: Path | None
    checkpoint_seq: int
    replayed: int
    skipped_checkpoints: list[str]
    failed_records: list[int] = field(default_factory=list)  #: records whose replay raised


class RecoveryError(RuntimeError):
    """The state cannot be rebuilt faithfully (a gap between the checkpoint and the journal)."""


def recover(directory: str | Path, journal: Journal, fresh: Callable[[], Engine],
            apply: Callable[[Engine, JournalRecord], None],
            key: bytes | None = None, allow_gap: bool = False) -> Recovered:  # fmt: skip
    """Newest loadable checkpoint (or ``fresh()``), then every journal record after it.

    The first replayed record must follow the checkpoint (or be record 1 when no checkpoint
    loads): a journal compacted past every usable checkpoint would otherwise rebuild the state
    from a suffix of its inputs, silently losing requests, budgets and incidents. That raises
    :class:`RecoveryError` unless ``allow_gap`` (``SIT_ALLOW_JOURNAL_GAP=1``), which an
    operator sets only after deciding a partial state is better than restoring a backup.

    A record whose replay raises is logged, counted and skipped, exactly as the live service
    skipped it when it raised there, so one bad record cannot block recovery."""
    skipped: list[str] = []
    engine: Engine | None = None
    used: Path | None = None
    seq = 0
    for path in reversed(list_checkpoints(directory)):
        try:
            engine, header = load_state(path, key)
            used, seq = path, int(header["seq"])
            break
        except (CheckpointError, OSError, pickle.UnpicklingError, EOFError) as e:
            log.error("checkpoint %s unusable: %s", path.name, e)
            skipped.append(f"{path.name}: {e}")
    if engine is None:
        engine = fresh()
    n = 0
    failed: list[int] = []
    expected = seq + 1
    for rec in journal.read(after_seq=seq):
        if n == 0 and rec.seq != expected:
            msg = (f"journal gap: the first record after "
                   f"{'checkpoint ' + str(seq) if used else 'an empty state'} is {rec.seq}, "
                   f"expected {expected} (records were compacted away). Restore a backup "
                   "(docs/operations/DISASTER_RECOVERY.md) or set SIT_ALLOW_JOURNAL_GAP=1 to "
                   "start from a partial state")  # fmt: skip
            if not allow_gap:
                raise RecoveryError(msg)
            log.error("%s; continuing because SIT_ALLOW_JOURNAL_GAP is set", msg)
        try:
            apply(engine, rec)
        except Exception as e:
            log.error("journal record %d (%s) failed on replay and is skipped: %s",
                      rec.seq, rec.kind, e)  # fmt: skip
            failed.append(rec.seq)
        n += 1
    return Recovered(engine, used, seq, n, skipped, failed)
