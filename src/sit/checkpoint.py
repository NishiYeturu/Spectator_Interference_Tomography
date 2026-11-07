"""Checkpoint and restore a running detector, so a monitor can restart without losing its state.

    from sit.checkpoint import save, load
    digest = save(detector, "stream-17.ckpt", key=secret)   # key: optional, at least 16 bytes
    detector = load("stream-17.ckpt", key=secret)            # continues exactly where it stopped

A checkpoint holds the whole detector: the fitted score model, the score stream's internal state
(EWMA levels, lag buffers), the calibrator's threshold and range, the queue of windows whose labels
are still pending, the index of the last window seen, and the monitoring counters. Restoring it and
feeding the same windows gives the same decisions, bit for bit, as never stopping
(``tests/test_checkpoint_config.py``), also when the checkpoint is saved from another thread while
the detector updates: ``save`` pickles under the detector's lock. A broken detector (an update
failed part-way) is never saved, and never loaded from a file an older version wrote.
``docs/PROOFS_V2.md`` section 7 says what happens to the guarantee when only the threshold
survives a restart.

Format (version 2): one JSON header line (format, version, library version, SHA-256 of the payload,
and, with a key, ``auth`` and ``mac``), then a pickle payload. Files are written to a unique
temporary name in the same folder, flushed to disk and renamed, so a crash, or several writers
saving to the same path at once, leaves a complete old or new checkpoint, never a mix.

Threat model. **Integrity is not authenticity.**

- *Accidental damage* (truncation, bit rot, a half-written file, a file of another format or
  version): always detected; ``load`` checks the header and the SHA-256 before unpickling.
- *Deliberate modification by someone who can write the checkpoint store*: a SHA-256 alone cannot
  detect it, because the writer can recompute the hash. Pass ``key`` to ``save`` and ``load``:
  the header then carries an HMAC-SHA256 over the header and the payload, and ``load`` verifies it
  (constant-time comparison) *before* unpickling, so a file not written with the key is never
  unpickled. Keep the key in a secret store, not next to the checkpoints. There is no encryption:
  a checkpoint reveals the detector's state to anyone who can read it.
- *Untrusted files*: the payload is a pickle. The unpickler resolves only an explicit list of
  builtins, containers and NumPy reconstructors, and classes defined in ``sit`` (``allow`` adds
  classes of other packages, e.g. scikit-learn inside a GBT baseline). It refuses dotted names,
  modules and functions, which closes the routes found by the remediation's audit to functions
  such as ``os.system`` (through ``getattr`` or a module's attributes). The one kind of function
  it resolves is the unpickler Cython generates for a compiled class (``__pyx_unpickle_C``), and
  only when the class ``C`` itself is allowed: it can build nothing but a ``C``. A crafted file
  can still call an allowed class with arguments of its choosing, so this is **not** a sandbox.
  Load only checkpoints this deployment wrote: from storage nobody else can write, or with a key.

Version 1 files (integrity hash only) are still read without a key.
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import inspect
import io
import json
import os
import pickle
import sys
import tempfile
from collections.abc import Collection
from pathlib import Path
from typing import Any

from sit.detector import BrokenDetectorError, Detector

FORMAT, VERSION = "sit-checkpoint", 2
READABLE_VERSIONS = (1, 2)
AUTH = "hmac-sha256"
MIN_KEY_BYTES = 16
_BUILTINS = {"dict", "list", "tuple", "set", "frozenset", "bytearray", "complex", "float", "int",
             "bool", "str", "bytes", "slice", "range", "object"}  # fmt: skip
#: Exact (module, name) pairs a pickled detector needs besides ``sit`` classes (found by loading
#: the pickles of every registered detector; ``tests/test_checkpoint_config.py`` checks them).
_SAFE = {
    *(("builtins", n) for n in _BUILTINS),
    ("collections", "deque"), ("collections", "OrderedDict"), ("copyreg", "_reconstructor"),
    ("numpy", "dtype"), ("numpy", "ndarray"),
    *((m, n) for m in ("numpy.core.multiarray", "numpy._core.multiarray")
      for n in ("_reconstruct", "scalar")),
    *((m, "_frombuffer") for m in ("numpy.core.numeric", "numpy._core.numeric")),
    ("numpy.random._pcg64", "PCG64"), ("numpy.random._mt19937", "MT19937"),
    ("numpy.random._generator", "Generator"), ("numpy.random.mtrand", "RandomState"),
    ("numpy.random.bit_generator", "SeedSequence"),
    ("numpy.random.bit_generator", "__pyx_unpickle_SeedSequence"),
    *(("numpy.random._pickle", n) for n in ("__bit_generator_ctor", "__generator_ctor",
                                            "__randomstate_ctor")),
}  # fmt: skip
_PYX_UNPICKLE = "__pyx_unpickle_"


class CheckpointError(ValueError):
    """The file is not a valid, intact (and, with a key, authentic) SIT checkpoint, or holds a
    class outside the allowlist or a broken detector; or the detector to save is broken."""


class _Unpickler(pickle.Unpickler):
    def __init__(self, f: io.BytesIO, allow: Collection[str]) -> None:
        super().__init__(f)
        self._allow = tuple(allow)

    def find_class(self, module: str, name: str) -> Any:
        refused = CheckpointError(f"{module}.{name} is not allowed in a checkpoint")
        if "." in name:  # a dotted name walks attributes (sit.checkpoint -> os -> system)
            raise refused
        if (module, name) in _SAFE:
            return super().find_class(module, name)
        roots = ("sit", "numpy.dtypes", *self._allow)
        real = module
        if "." not in module:
            # A compiled extension can register itself under a bare name as well, and its classes
            # then report it (scikit-learn 1.7: "_loss" for sklearn._loss._loss, so a GBT
            # checkpoint names "_loss.CyHalfSquaredError"). Such a name counts as the module it
            # aliases, and only if that module was already imported.
            alias = getattr(sys.modules.get(module), "__name__", None)
            if isinstance(alias, str) and alias != module:
                real = alias
        if not any(real == r or real.startswith(r + ".") for r in roots):
            raise refused

        def allowed_class(obj: Any) -> bool:
            owner = getattr(obj, "__module__", "") or ""
            if owner == module:
                owner = real
            return isinstance(obj, type) and any(
                owner == r or owner.startswith(r + ".") for r in roots
            )

        obj = super().find_class(module, name)
        if name.startswith(_PYX_UNPICKLE):
            # Cython's generated unpickler of a compiled class C, __pyx_unpickle_C(type, checksum,
            # state): it checks the checksum and builds C.__new__(type), so it can only make an
            # instance of C (or of a subclass, which the stream must name and this method must
            # allow). It is allowed exactly when C, from the same module, is. scikit-learn 1.4,
            # the oldest version pyproject.toml declares, pickles a GBT's loss object this way.
            # What Cython generates is a compiled function whose own name is the name looked up;
            # a Python-level function, a class, or another callable bound under that name (an
            # alias such as ``len``) is not, and stays refused.
            cls = getattr(sys.modules.get(module), name[len(_PYX_UNPICKLE) :], None)
            genuine = (
                callable(obj)
                and not inspect.isfunction(obj)
                and not isinstance(obj, type)
                and getattr(obj, "__name__", None) == name
            )
            if genuine and allowed_class(cls):
                return obj
            raise refused
        # Classes defined in the allowed package only: no modules, no functions.
        if not allowed_class(obj):
            raise refused
        return obj


def _check_key(key: bytes) -> bytes:
    if not isinstance(key, (bytes, bytearray)) or len(key) < MIN_KEY_BYTES:
        raise ValueError(f"key must be at least {MIN_KEY_BYTES} bytes")
    return bytes(key)


def _mac(key: bytes, header: dict[str, Any], payload: bytes) -> str:
    """HMAC over the canonical header (without the MAC itself) and the payload."""
    head = json.dumps({k: v for k, v in header.items() if k != "mac"}, sort_keys=True).encode()
    # incremental: the same MAC as over ``head + b"\n" + payload``, without a copy of the payload
    # (review 04, R10)
    h = hmac.new(key, head + b"\n", hashlib.sha256)
    h.update(payload)
    return h.hexdigest()


def save(detector: Detector, path: str | Path, key: bytes | None = None) -> str:
    """Write ``detector`` to ``path`` atomically and durably; return the payload's SHA-256.

    The detector is pickled under its lock (:meth:`~sit.detector.Detector.snapshot`), so saving
    from another thread never captures half an update. A broken detector (an update failed
    part-way) is refused with :class:`CheckpointError`, so it never replaces a good checkpoint."""
    from sit import __version__

    try:
        payload = detector.snapshot()
    except BrokenDetectorError as e:
        raise CheckpointError(
            f"refusing to save a broken detector ({e}); the last good checkpoint is kept"
        ) from e
    digest = hashlib.sha256(payload).hexdigest()
    header: dict[str, Any] = {"format": FORMAT, "version": VERSION, "sit": __version__,
                              "sha256": digest}  # fmt: skip
    if key is not None:
        header["auth"] = AUTH
        header["mac"] = _mac(_check_key(key), header, payload)
    p = Path(path)
    fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=f".{p.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(json.dumps(header).encode() + b"\n")
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise
    with contextlib.suppress(OSError):  # make the rename durable (not possible on every OS)
        dfd = os.open(p.parent, os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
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
    broken = getattr(obj, "_broken", None)
    if broken is not None:  # older versions saved broken detectors
        raise CheckpointError(
            f"the checkpoint holds a broken detector (an update had failed: {broken}); restore an "
            "earlier checkpoint"
        )
    return obj
