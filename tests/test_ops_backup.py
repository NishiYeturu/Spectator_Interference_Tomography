"""Backups of the monitor's state and their restore (Part 9: backups with a tested restore)."""

from __future__ import annotations

import asyncio
import io
import json
import tarfile
import time
from pathlib import Path
from typing import Any

import pytest
from test_ops_service import OPER, TOKEN, _client, _events, _write_config

from sit.ops.actions import verify_audit_log
from sit.ops.backup import BackupError, restore_backup, verify_backup, write_backup
from sit.ops.service import MonitorService


def _take_backup(tmp: Path) -> tuple[bytes, dict[str, Any]]:
    async def go() -> tuple[bytes, dict[str, Any]]:
        svc = MonitorService(_write_config(tmp))
        c = await _client(svc)
        auth = {"Authorization": f"Bearer {TOKEN}"}
        oper = {"Authorization": f"Bearer {OPER}"}
        for _ in range(4):  # failing traffic: windows close, an incident opens, a dry-run action
            await c.post("/v1/events", json=_events(20, time.time(), fail=0.5), headers=auth)
            await asyncio.sleep(0.6)
        await asyncio.sleep(1.5)
        assert (await c.get("/v1/backup")).status == 401
        r = await c.get("/v1/backup", headers=oper)
        assert r.status == 200 and r.content_type == "application/gzip"
        data = await r.read()
        # the state the backup must reproduce; nothing is ingested after the backup
        await svc.shutdown()
        await c.close()
        assert svc.engine is not None
        return data, svc.engine.stats()

    return asyncio.run(go())


def test_backup_restores_to_the_same_state(tmp_path: Path) -> None:
    src = tmp_path / "src"
    src.mkdir()
    data, before = _take_backup(src)
    archive = write_backup(data, tmp_path / "backups", keep=2)
    manifest = verify_backup(archive)
    assert manifest["checkpoint"]["seq"] >= 1 and "audit/actions.jsonl" in manifest["files"]

    dst = tmp_path / "dst"
    dst.mkdir()
    cfg = _write_config(dst)
    info = restore_backup(archive, dst / "state")
    assert info["moved_aside"] is None and info["restored"]
    svc = MonitorService(cfg)
    svc.recover()
    assert svc.engine is not None
    after = svc.engine.stats()
    for k in ("windows_closed", "incidents_open", "counts", "records", "streams"):
        assert after[k] == before[k], k
    ok, n, _, _problem = verify_audit_log(dst / "state" / "audit" / "actions.jsonl")
    assert ok and n >= 1


def test_restore_refuses_existing_state_unless_forced_and_keeps_it(tmp_path: Path) -> None:
    src = tmp_path / "src"
    src.mkdir()
    data, _ = _take_backup(src)
    archive = write_backup(data, tmp_path / "b")
    with pytest.raises(BackupError, match="already holds state"):
        restore_backup(archive, src / "state")
    info = restore_backup(archive, src / "state", force=True)
    moved = Path(info["moved_aside"])
    assert (moved / "checkpoints").is_dir() and (src / "state" / "checkpoints").is_dir()


def test_tampered_or_hostile_archives_are_refused(tmp_path: Path) -> None:
    src = tmp_path / "src"
    src.mkdir()
    data, _ = _take_backup(src)
    good = write_backup(data, tmp_path / "b")

    def rewrite(path: Path, edit: Any) -> Path:
        members: list[tuple[tarfile.TarInfo, bytes]] = []
        with tarfile.open(good, "r:gz") as tar:
            for m in tar.getmembers():
                f = tar.extractfile(m)
                members.append((m, f.read() if f else b""))
        members = edit(members)
        out = tmp_path / f"{path.name}.tar.gz"
        with tarfile.open(out, "w:gz") as tar:
            for m, b in members:
                m.size = len(b)
                tar.addfile(m, io.BytesIO(b))
        return out

    def flip_journal(
        ms: list[tuple[tarfile.TarInfo, bytes]],
    ) -> list[tuple[tarfile.TarInfo, bytes]]:
        return [(m, (b[:-2] + b"X\n") if m.name.startswith("journal/") else b) for m, b in ms]

    def traversal(ms: list[tuple[tarfile.TarInfo, bytes]]) -> list[tuple[tarfile.TarInfo, bytes]]:
        evil = tarfile.TarInfo("../../etc/evil")
        return [*ms, (evil, b"x")]

    def link(ms: list[tuple[tarfile.TarInfo, bytes]]) -> list[tuple[tarfile.TarInfo, bytes]]:
        sym = tarfile.TarInfo("audit/actions.jsonl")
        sym.type = tarfile.SYMTYPE
        sym.linkname = "/etc/passwd"
        return [(m, b) for m, b in ms if m.name != "audit/actions.jsonl"] + [(sym, b"")]

    for name, edit, msg in (("flip", flip_journal, "SHA-256"), ("trav", traversal, "unexpected"),
                            ("link", link, "unexpected")):  # fmt: skip
        bad = rewrite(tmp_path / name, edit)
        with pytest.raises(BackupError, match=msg):
            verify_backup(bad)
        dst = tmp_path / f"dst-{name}"
        with pytest.raises(BackupError):
            restore_backup(bad, dst)
        assert not (dst / "checkpoints").exists()
    assert json.loads(json.dumps(verify_backup(good)))["format"] == "sit-backup"
