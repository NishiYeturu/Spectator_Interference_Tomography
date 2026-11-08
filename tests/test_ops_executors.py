"""The HTTP JSON executor (the canary rollback of ``sit demo`` and the Compose stack) against the
gateway's real admin API, alone and driven by the action controller (AUDIT_V3 I39: no test used
it; the controller's tests use an in-memory executor)."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from aiohttp.test_utils import TestServer

from sit.ops.actions import (
    ActionController,
    AuditLog,
    HttpJsonExecutor,
    KillSwitch,
    load_action_specs,
    verify_audit_log,
)
from sit.ops.gateway import Gateway, GatewayConfig

ADMIN = "a" * 32


async def _gateway(tmp: Path) -> tuple[TestServer, Gateway, str]:
    (tmp / "admin").write_text(ADMIN + "\n")
    nowhere = "http://127.0.0.1:9"  # the backends are never called here
    gw = Gateway(GatewayConfig({"stable": nowhere, "canary": nowhere}, {"stable": 4, "canary": 1},
                               admin_token_file=str(tmp / "admin"), health_interval_s=0))  # fmt: skip
    srv = TestServer(gw.app())
    await srv.start_server()
    return srv, gw, str(srv.make_url("/admin/routing"))


def test_http_json_executor_reads_and_writes_the_gateways_routing(tmp_path: Path) -> None:
    async def go() -> None:
        srv, gw, url = await _gateway(tmp_path)
        try:
            ex = HttpJsonExecutor(url, str(tmp_path / "admin"))
            assert ex.describe() == url
            assert await ex.read() == {"weights": {"stable": 4.0, "canary": 1.0}}
            await ex.write({"weights": {"canary": 0}})
            assert gw.cfg.weights == {"stable": 4.0, "canary": 0.0}
            with pytest.raises(RuntimeError, match="returned HTTP 400"):  # unknown backend
                await ex.write({"weights": {"nope": 1}})
            with pytest.raises(RuntimeError, match="returned HTTP 401"):  # no token
                await HttpJsonExecutor(url).read()
            with pytest.raises(RuntimeError, match="returned HTTP 401"):
                await HttpJsonExecutor(url).write({"weights": {}})
            assert gw.cfg.weights == {
                "stable": 4.0,
                "canary": 0.0,
            }  # refused writes changed nothing
        finally:
            await srv.close()

    asyncio.run(go())


def test_the_controller_takes_the_canary_out_of_rotation_through_the_gateway(
    tmp_path: Path,
) -> None:
    """The demo's action end to end in one process: an authorized ``http_json`` action sets the
    canary's weight to 0 through the admin API, verifies it by reading it back, and audits each
    step in the hash chain."""

    async def go() -> None:
        srv, gw, url = await _gateway(tmp_path)
        now = datetime.now(timezone.utc)
        spec = {"name": "rollback-canary", "kind": "http_json",
                "target": {"url": url, "token_file": str(tmp_path / "admin")},
                "desired": {"weights": {"canary": 0}},
                "trigger": {"alerts": ["*BurnRate"], "streams": ["chat/canary"],
                            "min_severity": "page"},
                "mode": "enforce", "max_per_hour": 2, "cooldown": "5m", "timeout": "5s",
                "verify_timeout": "10s", "verify_hold": "1s", "rollback": True,
                "authorization": {"by": "test", "at": now.isoformat(), "scope": "a test gateway",
                                  "expires": (now + timedelta(hours=1)).isoformat()}}  # fmt: skip
        specs = load_action_specs({"apiVersion": "sit/v1", "kind": "ActionPolicy",
                                   "actions": [spec]})  # fmt: skip
        audit = AuditLog(tmp_path / "audit.jsonl")
        ex = HttpJsonExecutor(url, str(tmp_path / "admin"))
        c = ActionController(specs, {"rollback-canary": ex}, audit, KillSwitch())
        try:
            # an alert on another stream does not trigger it
            assert await c.handle("INC-0", "chat/stable", "page", ["AvailabilityBurnRate"]) == []
            out = await c.handle("INC-1", "chat/canary", "page", ["AvailabilityBurnRate"])
            assert out == ["succeeded"]
            assert gw.cfg.weights == {"stable": 4.0, "canary": 0.0}
            assert [r["event"] for r in audit.records()] == ["intent", "applied", "succeeded"]
            assert verify_audit_log(tmp_path / "audit.jsonl")[0]
        finally:
            await srv.close()

    asyncio.run(go())
