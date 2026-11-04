"""Checkpoint and restore a running detector, so a monitor can restart without losing its state.

    from sit.checkpoint import save, load
    digest = save(detector, "stream-17.ckpt")
    detector = load("stream-17.ckpt")       # continues exactly where it stopped

A checkpoint holds the whole detector: the fitted score model, the score stream's internal state
(EWMA levels, lag buffers), the calibrator's threshold and range, the queue of windows whose labels
are still pending, and the monitoring counters. Restoring it and feeding the same windows gives
the same decisions, bit for bit, as never stopping (``tests/test_checkpoint.py``). This is the
deterministic-replay property. ``docs/PROOFS_V2.md`` section 7 says what happens to the guarantee
when only the threshold survives a restart.

Format: one JSON header line (format, version, library version, SHA-256 of the payload),
followed by a pickle payload. ``load`` verifies the digest before unpickling, and unpickles with
an allowlist: classes from ``sit`` itself, NumPy arrays and scalars, and a few builtins and
standard containers. ``allow`` extends it, for example for a scikit-learn model inside a GBT
baseline. A checkpoint is still code-adjacent data: load only checkpoints this deployment wrote.
"""

from __future__ import annotations

import hashlib
import io
import json
import pickle
from collections.abc import Collection
from pathlib import Path
from typing import Any

from sit.detector import Detector

FORMAT, VERSION = "sit-checkpoint", 1
_BUILTINS = {"dict", "list", "tuple", "set", "frozenset", "bytearray", "complex", "float", "int",
             "bool", "str", "bytes", "slice", "range", "object", "getattr"}  # fmt: skip
_ALLOWED_MODULE_PREFIXES = ("sit.", "numpy.", "numpy")


class CheckpointError(ValueError):
    """The file is not a valid, intact SIT checkpoint, or holds a class outside the allowlist."""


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


def save(detector: Detector, path: str | Path) -> str:
    """Write ``detector`` to ``path`` atomically; return the payload's SHA-256."""
    from sit import __version__

    payload = pickle.dumps(detector, protocol=5)
    digest = hashlib.sha256(payload).hexdigest()
    header = {"format": FORMAT, "version": VERSION, "sit": __version__, "sha256": digest}
    p = Path(path)
    tmp = p.with_suffix(p.suffix + ".tmp")
    with tmp.open("wb") as f:
        f.write(json.dumps(header).encode() + b"\n")
        f.write(payload)
    tmp.replace(p)
    return digest


def load(path: str | Path, allow: Collection[str] = ()) -> Detector:
    """Read a checkpoint written by :func:`save`, checking its format, version and digest."""
    raw = Path(path).read_bytes()
    head, sep, payload = raw.partition(b"\n")
    try:
        header = json.loads(head) if sep else None
    except json.JSONDecodeError as e:
        raise CheckpointError("not a SIT checkpoint (bad header)") from e
    if not isinstance(header, dict) or header.get("format") != FORMAT:
        raise CheckpointError("not a SIT checkpoint")
    if header.get("version") != VERSION:
        raise CheckpointError(f"unsupported checkpoint version {header.get('version')!r}")
    if hashlib.sha256(payload).hexdigest() != header.get("sha256"):
        raise CheckpointError("checkpoint payload does not match its SHA-256 (corrupt or edited)")
    obj = _Unpickler(io.BytesIO(payload), allow).load()
    if not isinstance(obj, Detector):
        raise CheckpointError("checkpoint does not hold a Detector")
    return obj
