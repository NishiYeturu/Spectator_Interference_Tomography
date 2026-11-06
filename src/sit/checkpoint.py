"""Checkpoint and restore a running detector, so a monitor can restart without losing its state.

    from sit.checkpoint import save, load
    digest = save(detector, "stream-17.ckpt", key=secret)   # key: optional, at least 16 bytes
    detector = load("stream-17.ckpt", key=secret)            # continues exactly where it stopped

A checkpoint holds the whole detector: the fitted score model, the score stream's internal state
(EWMA levels, lag buffers), the calibrator's threshold and range, the queue of windows whose labels
are still pending, the index of the last window seen, and the monitoring counters. Restoring it and
feeding the same windows gives the same decisions, bit for bit, as never stopping
(``tests/test_checkpoint_config.py``). ``docs/PROOFS_V2.md`` section 7 says what happens to the
guarantee when only the threshold survives a restart.

Format (version 2): one JSON header line (format, version, library version, SHA-256 of the payload,
and, with a key, ``auth`` and ``mac``), then a pickle payload. Files are written to a temporary
name, flushed to disk and renamed, so a crash leaves either the old checkpoint or the new one.

Threat model. **Integrity is not authenticity.**

- *Accidental damage* (truncation, bit rot, a half-written file, a file of another format or
  version): always detected; ``load`` checks the header and the SHA-256 before unpickling.
- *Deliberate modification by someone who can write the checkpoint store*: a SHA-256 alone cannot
  detect it, because the writer can recompute the hash. Pass ``key`` to ``save`` and ``load``:
  the header then carries an HMAC-SHA256 over the header and the payload, and ``load`` verifies it
  (constant-time comparison) *before* unpickling, so a file not written with the key is never
  unpickled. Keep the key in a secret store, not next to the checkpoints. There is no encryption:
  a checkpoint reveals the detector's state to anyone who can read it.
- *Untrusted files*: the payload is a pickle. The unpickler only resolves classes from ``sit``,
  NumPy and a few builtins and containers (``allow`` extends the list, e.g. for scikit-learn inside
  a GBT baseline); this narrows what a crafted file can reach but is **not** a sandbox. Load only
  checkpoints this deployment wrote: from storage nobody else can write, or with a key.

Version 1 files (integrity hash only) are still read without a key.
"""

from __future__ import annotations

import hashlib
import hmac
import io
import json
import os
import pickle
from collections.abc import Collection
from pathlib import Path
from typing import Any

from sit.detector import Detector

FORMAT, VERSION = "sit-checkpoint", 2
READABLE_VERSIONS = (1, 2)
AUTH = "hmac-sha256"
MIN_KEY_BYTES = 16
_BUILTINS = {"dict", "list", "tuple", "set", "frozenset", "bytearray", "complex", "float", "int",
             "bool", "str", "bytes", "slice", "range", "object", "getattr"}  # fmt: skip
_ALLOWED_MODULE_PREFIXES = ("sit.", "numpy.", "numpy")


class CheckpointError(ValueError):
    """The file is not a valid, intact (and, with a key, authentic) SIT checkpoint, or holds a
    class outside the allowlist."""


class _Unpickler(pickle.Unpickler):
    def __init__(self, f: io.BytesIO, allow: Collection[str]) -> None:
        super().__init__(f)
        self._allow = tuple(allow)

    def find_class(self, module: str, name: str) -> Any:
        ok = (
            (module == "builtins" and name in _BUILTINS)
            or (module == "collections" and name in ("deque", "OrderedDict"))
            or (module == "copyreg" and name in ("_reconstructor",))
            or module == "sit"
            or module.startswith(_ALLOWED_MODULE_PREFIXES)
            or any(module == a or module.startswith(a + ".") for a in self._allow)
        )
        if not ok:
            raise CheckpointError(f"class {module}.{name} is not allowed in a checkpoint")
        return super().find_class(module, name)


def _check_key(key: bytes) -> bytes:
    if not isinstance(key, (bytes, bytearray)) or len(key) < MIN_KEY_BYTES:
        raise ValueError(f"key must be at least {MIN_KEY_BYTES} bytes")
    return bytes(key)


def _mac(key: bytes, header: dict[str, Any], payload: bytes) -> str:
    """HMAC over the canonical header (without the MAC itself) and the payload."""
    head = json.dumps({k: v for k, v in header.items() if k != "mac"}, sort_keys=True).encode()
    return hmac.new(key, head + b"\n" + payload, hashlib.sha256).hexdigest()


def save(detector: Detector, path: str | Path, key: bytes | None = None) -> str:
    """Write ``detector`` to ``path`` atomically and durably; return the payload's SHA-256."""
    from sit import __version__

    payload = pickle.dumps(detector, protocol=5)
    digest = hashlib.sha256(payload).hexdigest()
    header: dict[str, Any] = {"format": FORMAT, "version": VERSION, "sit": __version__,
                              "sha256": digest}  # fmt: skip
    if key is not None:
        header["auth"] = AUTH
        header["mac"] = _mac(_check_key(key), header, payload)
    p = Path(path)
    tmp = p.with_suffix(p.suffix + ".tmp")
    with tmp.open("wb") as f:
        f.write(json.dumps(header).encode() + b"\n")
        f.write(payload)
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(p)
    return digest


def load(path: str | Path, allow: Collection[str] = (), key: bytes | None = None) -> Detector:
    """Read a checkpoint written by :func:`save`, checking format, version, digest and, when
    ``key`` is given, its HMAC; nothing is unpickled before every check has passed."""
    raw = Path(path).read_bytes()
    head, sep, payload = raw.partition(b"\n")
    try:
        header = json.loads(head) if sep else None
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise CheckpointError("not a SIT checkpoint (bad header)") from e
    if not isinstance(header, dict) or header.get("format") != FORMAT:
        raise CheckpointError("not a SIT checkpoint")
    if header.get("version") not in READABLE_VERSIONS:
        raise CheckpointError(f"unsupported checkpoint version {header.get('version')!r}")
    if key is not None:
        k = _check_key(key)
        mac = header.get("mac")
        if header.get("auth") != AUTH or not isinstance(mac, str):
            raise CheckpointError("checkpoint is not authenticated, but a key was given")
        if not hmac.compare_digest(mac, _mac(k, header, payload)):
            raise CheckpointError(
                "checkpoint MAC does not verify (wrong key, or the file was changed)"
            )
    if hashlib.sha256(payload).hexdigest() != header.get("sha256"):
        raise CheckpointError("checkpoint payload does not match its SHA-256 (corrupt or edited)")
    obj = _Unpickler(io.BytesIO(payload), allow).load()
    if not isinstance(obj, Detector):
        raise CheckpointError("checkpoint does not hold a Detector")
    return obj
