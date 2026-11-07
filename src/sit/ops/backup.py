"""Backups of the monitor's state, and their restore.

A backup is a gzipped tar archive with a manifest:

* ``manifest.json``: format, version, creation time, configuration and SLO revisions, the last
  journal sequence number, the checkpoint it contains (file, sequence, SHA-256 of its payload)
  and the SHA-256 of every other file;
* ``checkpoints/state-<seq>.ckpt``: the newest checkpoint (taken just before the backup);
* ``journal/journal-<seq>.jsonl``: every journal segment still on disk (compaction keeps only
  what the retained checkpoints need, so this is small);
* ``audit/actions.jsonl``: the hash-chained action audit log;
* ``outputs/windows.ndjson``: the window outputs, only when asked for (they grow).

The service builds the archive in its event loop right after a checkpoint, so the files are a
consistent snapshot (``GET /v1/backup``). ``sit backup`` fetches it into a directory and keeps the
newest ``keep``; ``sit restore`` checks every hash, refuses to overwrite existing state unless
forced (then moves it aside, never deletes it), and writes the files into place. The monitor then
recovers from the restored directory the usual way: the checkpoint (its HMAC is checked with the
key the monitor has), then the journal after it. The round trip is tested in
``tests/test_ops_backup.py``.

Extraction never trusts member names: only the paths above are accepted, only regular files, and
each is written by name into the target directory (no tar extraction of links or devices).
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
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from sit.ops.state import list_checkpoints, read_header

__all__ = ["BackupError", "build_backup", "restore_backup", "verify_backup", "write_backup"]

FORMAT, VERSION = "sit-backup", 1
_ALLOWED = re.compile(r"^(manifest\.json|checkpoints/state-\d{12}\.ckpt|journal/journal-\d+\.jsonl"
                      r"|audit/actions\.jsonl|outputs/windows\.ndjson)$")  # fmt: skip
_MAX_MEMBER = 2 * 2**30


class BackupError(RuntimeError):
    pass


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def build_backup(state_dir: str | Path, meta: Mapping[str, Any] | None = None,
                 include_outputs: bool = False) -> bytes:  # fmt: skip
    """The archive's bytes. Call it where nothing appends to the state (the service does it in
    its event loop after a checkpoint)."""
    d = Path(state_dir)
    ckpts = list_checkpoints(d / "checkpoints")
    if not ckpts:
        raise BackupError("no checkpoint to back up yet")
    ckpt = ckpts[-1]
    header = read_header(ckpt)
    files: dict[str, bytes] = {f"checkpoints/{ckpt.name}": ckpt.read_bytes()}
    jdir = d / "journal"
    if jdir.exists():
        for seg in sorted(jdir.glob("journal-*.jsonl")):
            files[f"journal/{seg.name}"] = seg.read_bytes()
    audit = d / "audit" / "actions.jsonl"
    if audit.exists():
        files["audit/actions.jsonl"] = audit.read_bytes()
    outputs = d / "outputs" / "windows.ndjson"
    if include_outputs and outputs.exists():
        files["outputs/windows.ndjson"] = outputs.read_bytes()
    manifest = {
        "format": FORMAT, "version": VERSION, "created": time.time(), **(meta or {}),
        "checkpoint": {"file": f"checkpoints/{ckpt.name}", "seq": int(header["seq"]),
                       "payload_sha256": header.get("sha256")},
        "files": {name: _sha(data) for name, data in sorted(files.items())},
    }  # fmt: skip
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, data in [("manifest.json", json.dumps(manifest, indent=1).encode()),
                           *sorted(files.items())]:  # fmt: skip
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mtime = int(manifest["created"])
            info.mode = 0o600
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def _read_members(archive: str | Path) -> dict[str, bytes]:
    out: dict[str, bytes] = {}
    try:
        with tarfile.open(archive, mode="r:gz") as tar:
            for m in tar.getmembers():
                if not m.isfile() or not _ALLOWED.match(m.name):
                    raise BackupError(f"unexpected member {m.name!r} (type {m.type!r})")
                if m.size > _MAX_MEMBER:
                    raise BackupError(f"member {m.name} is too large ({m.size} bytes)")
                if m.name in out:
                    raise BackupError(f"member {m.name} appears twice")
                f = tar.extractfile(m)
                if f is None:
                    raise BackupError(f"cannot read {m.name}")
                out[m.name] = f.read()
    except (tarfile.TarError, OSError, EOFError) as e:
        raise BackupError(f"not a readable backup archive: {e}") from e
    return out


def verify_backup(archive: str | Path) -> dict[str, Any]:
    """Check the archive against its manifest; return the manifest."""
    members = _read_members(archive)
    if "manifest.json" not in members:
        raise BackupError("no manifest.json")
    manifest = json.loads(members.pop("manifest.json"))
    if manifest.get("format") != FORMAT or manifest.get("version") != VERSION:
        raise BackupError("not a sit backup of a supported version")
    listed = manifest.get("files") or {}
    if set(listed) != set(members):
        raise BackupError(f"files differ from the manifest: {sorted(set(listed) ^ set(members))}")
    for name, data in members.items():
        if _sha(data) != listed[name]:
            raise BackupError(f"{name} does not match its SHA-256 in the manifest")
    ck = manifest.get("checkpoint") or {}
    if ck.get("file") not in members:
        raise BackupError("the manifest's checkpoint is not in the archive")
    _, _, payload = members[ck["file"]].partition(b"\n")
    if _sha(payload) != ck.get("payload_sha256"):
        raise BackupError("the checkpoint's payload does not match its SHA-256")
    return dict(manifest)


def write_backup(data: bytes, out_dir: str | Path, keep: int = 7) -> Path:
    """Store an archive as ``backup-<UTC time>.tar.gz`` atomically; keep the newest ``keep``."""
    d = Path(out_dir)
    d.mkdir(parents=True, exist_ok=True)
    name = time.strftime("backup-%Y%m%dT%H%M%SZ.tar.gz", time.gmtime())
    path = d / name
    tmp = d / f".{name}.tmp"
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    for old in sorted(d.glob("backup-*.tar.gz"))[:-keep] if keep > 0 else []:
        with contextlib.suppress(OSError):
            old.unlink()
    return path


def restore_backup(
    archive: str | Path, state_dir: str | Path, force: bool = False
) -> dict[str, Any]:
    """Write a verified backup into ``state_dir``. Existing state is refused unless ``force``, in
    which case it is moved to ``state_dir/pre-restore-<time>/`` (kept, never deleted)."""
    manifest = verify_backup(archive)
    members = _read_members(archive)
    members.pop("manifest.json")
    d = Path(state_dir)
    d.mkdir(parents=True, exist_ok=True)
    present = [p for p in ("checkpoints", "journal", "audit", "outputs") if (d / p).exists()
               and any((d / p).iterdir())]  # fmt: skip
    moved = None
    if present:
        if not force:
            raise BackupError(f"{d} already holds state ({', '.join(present)}); use --force to "
                              "move it aside")  # fmt: skip
        moved = d / time.strftime("pre-restore-%Y%m%dT%H%M%SZ", time.gmtime())
        moved.mkdir()
        for p in present:
            shutil.move(str(d / p), str(moved / p))
    for name, data in members.items():
        target = d / name
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
    return {"restored": sorted(members), "checkpoint_seq": manifest["checkpoint"]["seq"],
            "journal_last_seq": manifest.get("journal_last_seq"),
            "moved_aside": str(moved) if moved else None}  # fmt: skip
