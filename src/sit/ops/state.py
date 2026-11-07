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
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sit.checkpoint import AUTH, CheckpointError, _check_key, _mac, _Unpickler
from sit.ops.engine import Engine
from sit.ops.journal import Journal, JournalRecord

__all__ = ["STATE_SCHEMA", "Recovered", "list_checkpoints", "load_state", "recover", "save_state"]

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


def read_header(path: str | Path) -> dict[str, Any]:
    raw = Path(path).read_bytes()
    head, sep, _ = raw.partition(b"\n")
    try:
        header = json.loads(head) if sep else None
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise CheckpointError("not an engine checkpoint (bad header)") from e
    if not isinstance(header, dict) or header.get("format") != FORMAT:
        raise CheckpointError("not an engine checkpoint")
    return header


def load_state(path: str | Path, key: bytes | None = None) -> tuple[Engine, dict[str, Any]]:
    raw = Path(path).read_bytes()
    _, _, payload = raw.partition(b"\n")
    header = read_header(path)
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


def recover(directory: str | Path, journal: Journal, fresh: Callable[[], Engine],
            apply: Callable[[Engine, JournalRecord], None],
            key: bytes | None = None) -> Recovered:  # fmt: skip
    """Newest loadable checkpoint (or ``fresh()``), then every journal record after it."""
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
    for rec in journal.read(after_seq=seq):
        apply(engine, rec)
        n += 1
    return Recovered(engine, used, seq, n, skipped)
