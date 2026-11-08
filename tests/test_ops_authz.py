"""Authorization matrix of the monitor's and the gateway's HTTP APIs (security validation).

Every endpoint is called with no token, a wrong token, the other role's token and the right
token; only the right one may succeed. Health and metrics endpoints are open by design (the
kubelet and Prometheus call them; NetworkPolicies limit who can reach them).
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from aiohttp.test_utils import TestClient, TestServer
from test_ops_service import HOOK, OPER, TOKEN, _client, _write_config

from sit.ops.gateway import Gateway, GatewayConfig
from sit.ops.service import MonitorService

WRONG = "w" * 32

MONITOR_OPERATOR = [
    ("GET", "/v1/status", None), ("GET", "/v1/streams", None), ("GET", "/v1/incidents", None),
    ("GET", "/v1/incidents/INC-00001", None), ("POST", "/v1/incidents/INC-00001/ack", {}),
    ("POST", "/v1/incidents/INC-00001/resolve", {}), ("GET", "/v1/audit", None),
    ("POST", "/v1/actions/kill-switch", {"engaged": False}),
    ("POST", "/v1/actions/approve", {"key": "k"}), ("POST", "/v1/config/reload", None),
    ("GET", "/v1/backup", None),
]  # fmt: skip
MONITOR_OPEN = [("GET", "/metrics"), ("GET", "/healthz"), ("GET", "/readyz")]


def _h(token: str | None) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"} if token else {}


def test_monitor_endpoints_need_their_role(tmp_path: Path) -> None:
    async def go() -> list[str]:
        svc = MonitorService(_write_config(tmp_path))
        c = await _client(svc)
        bad: list[str] = []
        for method, path, body in MONITOR_OPERATOR:
            for tok in (None, WRONG, TOKEN, HOOK):  # nor is the ingest or webhook token
                r = await c.request(method, path, json=body, headers=_h(tok))
                if r.status != 401:
                    bad.append(f"{method} {path} with {tok and tok[0]!r}: {r.status}")
            r = await c.request(method, path, json=body, headers=_h(OPER))
            if r.status == 401:
                bad.append(f"{method} {path} refused the operator token")
        for tok in (None, WRONG, OPER, HOOK):  # ingestion needs the ingest token
            r = await c.post("/v1/events", json=[], headers=_h(tok))
            if r.status != 401:
                bad.append(f"POST /v1/events with {tok and tok[0]!r}: {r.status}")
        r = await c.post("/v1/events", json=[], headers=_h(TOKEN))
        if r.status != 200:
            bad.append(f"POST /v1/events refused the ingest token: {r.status}")
        # Alertmanager's webhook has its own token: a gateway's ingest token cannot forge alerts
        for tok in (None, WRONG, OPER, TOKEN):
            r = await c.post("/v1/alertmanager", json={"alerts": []}, headers=_h(tok))
            if r.status != 401:
                bad.append(f"POST /v1/alertmanager with {tok and tok[0]!r}: {r.status}")
        r = await c.post("/v1/alertmanager", json={"alerts": []}, headers=_h(HOOK))
        if r.status != 200:
            bad.append(f"POST /v1/alertmanager refused the webhook token: {r.status}")
        for method, path in MONITOR_OPEN:
            r = await c.request(method, path)
            if r.status not in (200, 503):
                bad.append(f"{method} {path} open endpoint answered {r.status}")
        await svc.shutdown()
        await c.close()
        return bad

    assert asyncio.run(go()) == []


def test_gateway_admin_endpoints_need_the_admin_token(tmp_path: Path) -> None:
    (tmp_path / "admin").write_text("a" * 32)

    async def go() -> list[str]:
        gw = Gateway(GatewayConfig({"x": "http://127.0.0.1:9"}, {"x": 1.0},
                                   admin_token_file=str(tmp_path / "admin")))  # fmt: skip
        c = TestClient(TestServer(gw.app()))
        await c.start_server()
        bad: list[str] = []
        calls: list[tuple[str, str, Any]] = [
            ("GET", "/admin/routing", None), ("PUT", "/admin/routing", {"weights": {"x": 1}}),
            ("GET", "/admin/admission", None), ("PUT", "/admin/admission", {"limit": 2}),
            ("GET", "/admin/faults", None), ("PUT", "/admin/faults", {"backend": "x"}),
        ]  # fmt: skip
        for method, path, body in calls:
            for tok in (None, WRONG, TOKEN):
                r = await c.request(method, path, json=body, headers=_h(tok))
                if r.status != 401:
                    bad.append(f"{method} {path} with {tok and tok[0]!r}: {r.status}")
            r = await c.request(method, path, json=body, headers=_h("a" * 32))
            if r.status == 401:
                bad.append(f"{method} {path} refused the admin token")
        await c.close()  # the app's cleanup closes the gateway's client session
        return bad

    assert asyncio.run(go()) == []
