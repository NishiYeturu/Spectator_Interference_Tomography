"""Backups of the monitor's state, and their restore.

A backup is a gzipped tar archive with a manifest:

* ``checkpoints/state-<seq>.ckpt``: the newest checkpoint (taken just before the backup);
* ``journal/journal-<seq>.jsonl``: every journal segment still on disk (compaction keeps only
  what the retained checkpoints need; segments are up to 64 MiB and only whole inactive ones are
  deleted, so this is up to a few segments, not "small");
* ``audit/actions.jsonl``: the hash-chained action audit log;
* ``outputs/windows.ndjson``: the current window-outputs file, only when asked for;
* ``manifest.json`` (the last member since review 02; earlier archives have it first, and both
  verify): format, version, creation time, configuration and SLO revisions, the last journal
  sequence number, the checkpoint it contains (file, sequence, SHA-256 of its payload) and the
  SHA-256 of every other member.

**Consistency without a stall, in bounded memory (review 02, defects 3 and 4).** The service
takes a :func:`snapshot` in its event loop right after a checkpoint: it opens every file and
records its size at that instant (the journal flushes every record, so the sizes end on record
boundaries). The archive is then written from those open files by :func:`write_archive` in a
worker thread, streaming in 1 MiB chunks to a temporary file that is streamed to the client.
Open files keep their contents even if compaction or checkpoint retention deletes their paths
meanwhile, and only the recorded size of an append-only file is copied. Memory: a few MiB
whatever the state size (before: every file, plus the compressed archive, in the event loop).

``sit backup`` streams the archive to disk and verifies it before it replaces anything;
:func:`verify_backup` and :func:`restore_backup` stream too. ``sit restore`` checks every hash
while writing the members into a staging directory on the target volume; only when all of them
are written, synced and verified does it move existing state aside (``--force``; kept in
``pre-restore-<time>/``, never deleted) and rename the staged directories into place, so a full
volume or a bad archive leaves the existing state untouched. The monitor then recovers from the
restored directory the usual way: the checkpoint (its HMAC is checked with the key the monitor
has), then the journal after it. The round trip is tested in ``tests/test_ops_backup.py``.

Extraction never trusts member names: only the paths above are accepted, only regular files, and
each is written by name into the staging directory (no tar extraction of links or devices).
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import tarfile
import tempfile
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, Any, BinaryIO

from sit.ops.state import list_checkpoints, read_header

__all__ = ["BackupError", "Snapshot", "build_backup", "restore_backup", "snapshot",
           "verify_backup", "write_archive", "write_backup"]  # fmt: skip

FORMAT, VERSION = "sit-backup", 1
_ALLOWED = re.compile(r"^(manifest\.json|checkpoints/state-\d{12}\.ckpt|journal/journal-\d+\.jsonl"
                      r"|audit/actions\.jsonl|outputs/windows\.ndjson)$")  # fmt: skip
_MAX_MEMBER = 2 * 2**30
_MAX_MANIFEST = 16 << 20
_CHUNK = 1 << 20
#: gzip level: 6 is about four times faster than tarfile's default 9 for a few per cent more bytes
COMPRESSLEVEL = 6


class BackupError(RuntimeError):
    pass


@dataclass
class Snapshot:
    """Open files and the number of bytes of each to archive (see the module documentation)."""

    checkpoint: dict[str, Any]
    members: list[tuple[str, BinaryIO, int]] = field(default_factory=list)

    def close(self) -> None:
        for _, f, _ in self.members:
            with contextlib.suppress(OSError):
                f.close()


def snapshot(state_dir: str | Path, include_outputs: bool = False,
             outputs_file: str | Path | None = None) -> Snapshot:  # fmt: skip
    """Open the files of a backup and record their sizes. Call it where nothing appends to the
    state (the service does it in its event loop, right after a checkpoint); it does no I/O
    beyond opening files and reading one header line."""
    d = Path(state_dir)
    ckpts = list_checkpoints(d / "checkpoints")
    if not ckpts:
        raise BackupError("no checkpoint to back up yet")
    ckpt = ckpts[-1]
    header = read_header(ckpt)
    paths: list[tuple[str, Path]] = [(f"checkpoints/{ckpt.name}", ckpt)]
    jdir = d / "journal"
    if jdir.exists():
        paths += [(f"journal/{seg.name}", seg) for seg in sorted(jdir.glob("journal-*.jsonl"))]
    audit = d / "audit" / "actions.jsonl"
    if audit.exists():
        paths.append(("audit/actions.jsonl", audit))
    outputs = Path(outputs_file) if outputs_file is not None else d / "outputs" / "windows.ndjson"
    if include_outputs and outputs.exists():
        paths.append(("outputs/windows.ndjson", outputs))
    snap = Snapshot({"file": f"checkpoints/{ckpt.name}", "seq": int(header["seq"]),
                     "payload_sha256": header.get("sha256")})  # fmt: skip
    try:
        for name, path in paths:
            f = open(path, "rb")  # noqa: SIM115 - closed by Snapshot.close
            snap.members.append((name, f, os.fstat(f.fileno()).st_size))
    except OSError:
        snap.close()
        raise
    return snap


class _Hashing:
    """A reader that hashes what it returns (tarfile reads exactly the member's size)."""

    def __init__(self, f: BinaryIO) -> None:
        self.f = f
        self.h = hashlib.sha256()

    def read(self, n: int = -1) -> bytes:
        b = self.f.read(n)
        self.h.update(b)
        return b


def write_archive(snap: Snapshot, out: IO[bytes],
                  meta: Mapping[str, Any] | None = None) -> dict[str, Any]:  # fmt: skip
    """Write the archive of ``snap`` to ``out``, streaming; return its manifest. Safe to run in a
    worker thread (it touches only the snapshot's own open files)."""
    created = time.time()
    hashes: dict[str, str] = {}
    with tarfile.open(fileobj=out, mode="w:gz", compresslevel=COMPRESSLEVEL) as tar:
        for name, f, size in sorted(snap.members, key=lambda m: m[0]):
            f.seek(0)
            info = tarfile.TarInfo(name)
            info.size = size
            info.mtime = int(created)
            info.mode = 0o600
            hf = _Hashing(f)
            tar.addfile(info, hf)  # type: ignore[arg-type]
            hashes[name] = hf.h.hexdigest()
        manifest = {
            "format": FORMAT, "version": VERSION, "created": created, **(meta or {}),
            "checkpoint": dict(snap.checkpoint), "files": dict(sorted(hashes.items())),
        }  # fmt: skip
        data = json.dumps(manifest, indent=1).encode()
        info = tarfile.TarInfo("manifest.json")
        info.size = len(data)
        info.mtime = int(created)
        info.mode = 0o600
        tar.addfile(info, io.BytesIO(data))
    return manifest


def build_backup(state_dir: str | Path, meta: Mapping[str, Any] | None = None,
                 include_outputs: bool = False) -> bytes:  # fmt: skip
    """The archive's bytes, in memory (tests and small states; the service streams instead)."""
    snap = snapshot(state_dir, include_outputs)
    try:
        buf = io.BytesIO()
        write_archive(snap, buf, meta)
        return buf.getvalue()
    finally:
        snap.close()


def _scan(archive: str | Path, sink: Callable[[str], BinaryIO] | None = None,
          ) -> tuple[bytes | None, dict[str, str], dict[str, str]]:  # fmt: skip
    """Read the archive once, checking member names and types; return the manifest's bytes, the
    SHA-256 of every other member and of each checkpoint's payload. ``sink(name)`` gives a file
    each member is also written to."""
    manifest: bytes | None = None
    hashes: dict[str, str] = {}
    payloads: dict[str, str] = {}
    try:
        with tarfile.open(archive, mode="r:gz") as tar:
            for m in tar:
                if not m.isfile() or not _ALLOWED.match(m.name):
                    raise BackupError(f"unexpected member {m.name!r} (type {m.type!r})")
                if m.size > _MAX_MEMBER:
                    raise BackupError(f"member {m.name} is too large ({m.size} bytes)")
                if m.name in hashes or (m.name == "manifest.json" and manifest is not None):
                    raise BackupError(f"member {m.name} appears twice")
                f = tar.extractfile(m)
                if f is None:
                    raise BackupError(f"cannot read {m.name}")
                if m.name == "manifest.json":
                    if m.size > _MAX_MANIFEST:
                        raise BackupError("manifest.json is too large")
                    manifest = f.read()
                    continue
                h = hashlib.sha256()
                ph = hashlib.sha256() if m.name.startswith("checkpoints/") else None
                in_header = True
                out = sink(m.name) if sink is not None else None
                while chunk := f.read(_CHUNK):
                    h.update(chunk)
                    if ph is not None:
                        if in_header:
                            i = chunk.find(b"\n")
                            if i >= 0:
                                in_header = False
                                ph.update(chunk[i + 1 :])
                        else:
                            ph.update(chunk)
                    if out is not None:
                        out.write(chunk)
                hashes[m.name] = h.hexdigest()
                if ph is not None:
                    payloads[m.name] = ph.hexdigest()
    except (tarfile.TarError, OSError, EOFError) as e:
        raise BackupError(f"not a readable backup archive: {e}") from e
    return manifest, hashes, payloads


def _check(manifest_bytes: bytes | None, hashes: Mapping[str, str],
           payloads: Mapping[str, str]) -> dict[str, Any]:  # fmt: skip
    if manifest_bytes is None:
        raise BackupError("no manifest.json")
    try:
        manifest = json.loads(manifest_bytes)
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise BackupError(f"manifest.json is not JSON: {e}") from e
    if not isinstance(manifest, dict) or manifest.get("format") != FORMAT \
            or manifest.get("version") != VERSION:  # fmt: skip
        raise BackupError("not a sit backup of a supported version")
    listed = manifest.get("files") or {}
    if set(listed) != set(hashes):
        raise BackupError(f"files differ from the manifest: {sorted(set(listed) ^ set(hashes))}")
    for name, digest in hashes.items():
        if digest != listed[name]:
            raise BackupError(f"{name} does not match its SHA-256 in the manifest")
    ck = manifest.get("checkpoint") or {}
    if ck.get("file") not in hashes:
        raise BackupError("the manifest's checkpoint is not in the archive")
    if payloads.get(ck["file"]) != ck.get("payload_sha256"):
        raise BackupError("the checkpoint's payload does not match its SHA-256")
    return manifest


def verify_backup(archive: str | Path) -> dict[str, Any]:
    """Check the archive against its manifest, streaming; return the manifest."""
    return _check(*_scan(archive))


def write_backup(data: bytes | IO[bytes], out_dir: str | Path, keep: int = 7) -> Path:
    """Store an archive (bytes, or a stream such as an HTTP response, copied in 1 MiB chunks) as
    ``backup-<UTC time>.tar.gz`` atomically, after verifying it; keep the newest ``keep``. A
    download that fails verification is deleted and replaces nothing (review 02, R6)."""
    d = Path(out_dir)
    d.mkdir(parents=True, exist_ok=True)
    name = time.strftime("backup-%Y%m%dT%H%M%SZ.tar.gz", time.gmtime())
    path = d / name
    tmp = d / f".{name}.tmp"
    try:
        with open(tmp, "wb") as f:
            if isinstance(data, (bytes, bytearray, memoryview)):
                f.write(data)
            else:
                shutil.copyfileobj(data, f, _CHUNK)
            f.flush()
            os.fsync(f.fileno())
        verify_backup(tmp)
    except BaseException:
        with contextlib.suppress(OSError):
            tmp.unlink()
        raise
    os.replace(tmp, path)
    for old in sorted(d.glob("backup-*.tar.gz"))[:-keep] if keep > 0 else []:
        with contextlib.suppress(OSError):
            old.unlink()
    return path


def _fsync_dir(d: Path) -> None:
    with contextlib.suppress(OSError):
        fd = os.open(d, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def restore_backup(
    archive: str | Path, state_dir: str | Path, force: bool = False
) -> dict[str, Any]:
    """Write a verified backup into ``state_dir``: staged, then renamed into place (see the module
    documentation). Existing state is refused unless ``force``, in which case it is moved to
    ``state_dir/pre-restore-<time>/`` (kept, never deleted)."""
    d = Path(state_dir)
    d.mkdir(parents=True, exist_ok=True)
    present = [p for p in ("checkpoints", "journal", "audit", "outputs") if (d / p).exists()
               and any((d / p).iterdir())]  # fmt: skip
    if present and not force:
        raise BackupError(f"{d} already holds state ({', '.join(present)}); use --force to "
                          "move it aside")  # fmt: skip
    stage = Path(tempfile.mkdtemp(dir=d, prefix=".restore-"))
    opened: dict[str, BinaryIO] = {}

    def sink(name: str) -> BinaryIO:
        target = stage / name
        target.parent.mkdir(parents=True, exist_ok=True)
        f = opened[name] = open(target, "wb")  # noqa: SIM115 - closed below
        return f

    try:
        try:
            manifest_bytes, hashes, payloads = _scan(archive, sink)
            for f in opened.values():
                f.flush()
                os.fsync(f.fileno())
        finally:
            for f in opened.values():
                f.close()
        manifest = _check(manifest_bytes, hashes, payloads)
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    moved = None
    if present:
        moved = d / time.strftime("pre-restore-%Y%m%dT%H%M%SZ", time.gmtime())
        moved.mkdir()
        for p in present:
            shutil.move(str(d / p), str(moved / p))  # a rename: same volume
    for top in sorted({n.split("/", 1)[0] for n in hashes}):
        _fsync_dir(stage / top)
        os.replace(stage / top, d / top)  # replaces an empty directory, never a full one
    _fsync_dir(d)
    shutil.rmtree(stage, ignore_errors=True)
    return {"restored": sorted(hashes), "checkpoint_seq": manifest["checkpoint"]["seq"],
            "journal_last_seq": manifest.get("journal_last_seq"),
            "moved_aside": str(moved) if moved else None}  # fmt: skip
