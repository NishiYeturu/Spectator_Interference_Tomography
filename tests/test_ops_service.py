"""The monitoring service and the gateway, end to end over HTTP (aiohttp test servers)."""

from __future__ import annotations

import asyncio
import contextlib
import json
import time
from pathlib import Path
from typing import Any

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from sit.ops.fakeengine import FakeEngine
from sit.ops.gateway import Gateway, GatewayConfig
from sit.ops.service import MonitorService

TOKEN = "i" * 32
OPER = "o" * 32
HOOK = "h" * 32  #: Alertmanager's webhook token


def _write_config(d: Path, queue: int = 64, revision: str = "t1", grace: str = "0s",
                  **extra: str) -> Path:  # fmt: skip
    (d / "ingest").write_text(TOKEN)
    (d / "oper").write_text(OPER)
    (d / "hook").write_text(HOOK)
    (d / "slo.yaml").write_text("""\
apiVersion: sit/v1
kind: SLOConfig
revision: s1
slos:
  - name: avail
    sli: {type: availability}
    objective: 0.99
    alerting: {min_events: 2, rules: [{long: 4s, short: 1s, burn_rate: 2, severity: page}]}
""")
    (d / "actions.yaml").write_text("""\
apiVersion: sit/v1
kind: ActionPolicy
actions:
  - name: memo
    kind: memory
    target: {initial: 1}
    desired: 2
    trigger: {alerts: ["*BurnRate"], streams: ["*"]}
    mode: dry_run
""")
    cfg = f"""\
apiVersion: sit/v1
kind: ServiceConfig
revision: {revision}
engine: {{window: 1s, allowed_lateness: 0.5s, request_timeout: 5s, dedup_retention: 10s,
         streams: ["chat/*"]}}
alerts: {{error_rate_window: 2s, unavailable_window: 2s, n_min: 2}}
policy: {{group_wait: 0s, group_interval: 1s}}
slo_file: slo.yaml
actions_file: actions.yaml
storage: {{dir: state, fsync: always, checkpoint_interval: 1h}}
server: {{listen: "127.0.0.1:0", tick: 0.1s, queue_batches: {queue}, startup_grace: {grace}}}
auth: {{ingest_token_file: ingest, operator_token_file: oper, webhook_token_file: hook}}
"""
    for k, v in extra.items():
        cfg += f"{k}: {v}\n"
    (d / "sit.yaml").write_text(cfg)
    return d / "sit.yaml"


def _events(n: int, t0: float, fail: float = 0.0) -> list[dict[str, Any]]:
    out = []
    for i in range(n):
        t = t0 + i * 0.01
        out.append({"stream": "chat/a", "id": f"r{t0:.3f}-{i}",
                    "outcome": "error" if i < fail * n else "ok", "t_arrival": t,
                    "t_first_token": t + 0.05, "t_end": t + 0.2})  # fmt: skip
    return out


def arun(coro: Any) -> Any:
    return asyncio.run(coro)


async def _client(svc: MonitorService, background: bool = True) -> TestClient:
    svc.recover()
    client = TestClient(TestServer(svc.app()))
    await client.start_server()
    if background:
        await svc.start_background()
    return client


def test_ingest_auth_validation_and_windows(tmp_path: Path) -> None:
    async def go() -> None:
        svc = MonitorService(_write_config(tmp_path))
        c = await _client(svc)
        auth = {"Authorization": f"Bearer {TOKEN}"}
        r = await c.post("/v1/events", json=_events(3, time.time()))
        assert r.status == 401
        bad = [{"stream": "chat/a", "id": "x", "phase": "nope", "t": 1}, {"oops": 1}]
        r = await c.post("/v1/events", json=_events(20, time.time()) + bad, headers=auth)
        body = await r.json()
        assert r.status == 200 and body["accepted"] == 60 and body["rejected"] == 2
        assert {e["code"] for e in body["errors"]} == {"unknown_phase", "missing_field"}
        nd = "\n".join(json.dumps(e) for e in _events(5, time.time()))
        r = await c.post("/v1/events", data=nd, headers={**auth,
                                                          "Content-Type": "application/x-ndjson"})  # fmt: skip
        assert (await r.json())["accepted"] == 15
        await asyncio.sleep(2.5)
        streams = await (
            await c.get("/v1/streams", headers={"Authorization": f"Bearer {OPER}"})
        ).json()
        assert "chat/a" in streams
        m = await (await c.get("/metrics")).text()
        for name in ("sit_ingest_records_total", "sit_window_latency_seconds",
                     "sit_slo_events_total", "sit_stream_requests_total", "sit_queue_depth"):  # fmt: skip
            assert name in m, name
        assert (await c.get("/healthz")).status == 200
        assert (await c.get("/readyz")).status == 200
        await svc.shutdown()
        await c.close()

    arun(go())


def test_backpressure_answers_429(tmp_path: Path) -> None:
    async def go() -> None:
        svc = MonitorService(_write_config(tmp_path, queue=1))
        c = await _client(svc, background=False)  # nothing consumes the queue
        svc.queue.put_nowait(("tick", time.time(), None))
        r = await c.post("/v1/events", json=_events(1, time.time()),
                         headers={"Authorization": f"Bearer {TOKEN}"})  # fmt: skip
        assert r.status == 429 and r.headers["Retry-After"] == "1"
        assert (await c.get("/readyz")).status == 503  # queue full: not ready
        await c.close()

    arun(go())


def test_incidents_operator_auth_kill_switch_and_restart(tmp_path: Path) -> None:
    async def go() -> dict[str, Any]:
        svc = MonitorService(_write_config(tmp_path))
        c = await _client(svc)
        auth = {"Authorization": f"Bearer {TOKEN}"}
        for _ in range(4):  # failing traffic: the availability burn alert pages
            await c.post("/v1/events", json=_events(20, time.time(), fail=0.5), headers=auth)
            await asyncio.sleep(0.6)
        await asyncio.sleep(2.0)
        assert (
            await c.get("/v1/incidents")
        ).status == 401  # read endpoints need the operator token
        incs = await (
            await c.get("/v1/incidents", headers={"Authorization": f"Bearer {OPER}"})
        ).json()
        assert incs, "an incident should have opened"
        iid = incs[0]["id"]
        assert (await c.post(f"/v1/incidents/{iid}/ack", json={})).status == 401
        oper = {"Authorization": f"Bearer {OPER}"}
        r = await c.post(f"/v1/incidents/{iid}/ack", json={"actor": "alice"}, headers=oper)
        assert r.status == 200
        full = await (await c.get(f"/v1/incidents/{iid}", headers=oper)).json()
        types = [e["type"] for e in full["timeline"]]
        assert "opened" in types and "acknowledged" in types
        assert any(t == "action_dry_run" for t in types)  # the dry-run action was recorded
        r = await c.post("/v1/actions/kill-switch", json={"engaged": True, "reason": "test"},
                         headers=oper)  # fmt: skip
        assert (await r.json())["kill_switch"] is True
        status = await (await c.get("/v1/status", headers=oper)).json()
        await svc.shutdown()
        await c.close()
        return status

    before = arun(go())

    async def again() -> dict[str, Any]:
        svc2 = MonitorService(tmp_path / "sit.yaml")
        svc2.recover()
        assert svc2.engine is not None
        st = svc2.engine.stats()
        assert svc2.m_recovered._value.get() == 0  # the final checkpoint covered everything
        # the API kill switch engaged before the restart is still engaged after it
        assert svc2.controller is not None and svc2.controller.kill.engaged()[0] is True
        return st

    after = arun(again())
    assert after["windows_closed"] == before["windows_closed"]
    assert after["incidents_open"] == before["incidents_open"]


def test_config_reload_refuses_bad_files_and_applies_good_ones(tmp_path: Path) -> None:
    async def go() -> None:
        path = _write_config(tmp_path)
        svc = MonitorService(path)
        c = await _client(svc)
        oper = {"Authorization": f"Bearer {OPER}"}
        good = path.read_text()
        path.write_text(good.replace("objective", "objectiv").replace("window: 1s", "window: -1s"))
        r = await c.post("/v1/config/reload", headers=oper)
        assert r.status == 422 and (await r.json())["problems"]
        assert svc.cfg.revision == "t1"
        path.write_text(good.replace("revision: t1", "revision: t2"))
        r = await c.post("/v1/config/reload", headers=oper)
        assert r.status == 200 and svc.cfg.revision == "t2"
        path.write_text(good.replace("window: 1s", "window: 2s").replace("revision: t1",
                                                                         "revision: t3"))  # fmt: skip
        r = await c.post("/v1/config/reload", headers=oper)
        assert r.status == 422 and svc.cfg.revision == "t2"  # a new window grid is refused
        m = await (await c.get("/metrics")).text()
        assert 'sit_config_reloads_total{result="invalid"} 2.0' in m
        await svc.shutdown()
        await c.close()

    arun(go())


# ------------------------------------------------------------------------------------------ gateway


class Capture:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    async def h(self, request: web.Request) -> web.Response:
        self.events.extend(await request.json())
        return web.json_response({"accepted": 1, "rejected": 0})

    def app(self) -> web.Application:
        a = web.Application()
        a.router.add_post("/v1/events", self.h)
        return a


async def _gateway(tmp_path: Path, engine: FakeEngine, **kw: Any) -> tuple[TestClient, Capture,
                                                                           list[Any]]:  # fmt: skip
    cap = Capture()
    s_eng, s_cap = TestServer(engine.app()), TestServer(cap.app())
    await s_eng.start_server()
    await s_cap.start_server()
    (tmp_path / "admin").write_text("a" * 32)
    gw = Gateway(GatewayConfig({"stable": str(s_eng.make_url("")).rstrip("/")}, {"stable": 1},
                               monitor_urls=[str(s_cap.make_url("")).rstrip("/")],
                               admin_token_file=str(tmp_path / "admin"), **kw))  # fmt: skip
    gw.emitter.flush_interval_s = 0.05  # type: ignore[union-attr]
    c = TestClient(TestServer(gw.app()))
    await c.start_server()
    return c, cap, [s_eng, s_cap]


def test_reload_also_reloads_the_action_policy_or_nothing(tmp_path: Path) -> None:
    """Found by the first drill on the local cluster: a reload left the action policy as it was
    at start-up, so a drill's authorization never took effect."""
    from datetime import datetime, timedelta, timezone

    async def go() -> None:
        path = _write_config(tmp_path)
        svc = MonitorService(path)
        c = await _client(svc)
        oper = {"Authorization": f"Bearer {OPER}"}
        actions = tmp_path / "actions.yaml"
        dry = actions.read_text()
        now = datetime.now(timezone.utc)
        auth = (
            f'    authorization: {{by: tester, at: "{now.isoformat()}", scope: test, '
            f'expires: "{(now + timedelta(hours=1)).isoformat()}"}}\n'
        )
        actions.write_text(dry.replace("    mode: dry_run\n", "    mode: enforce\n" + auth))
        r = await c.post("/v1/config/reload", headers=oper)
        assert r.status == 200, await r.text()
        assert "actions: memo: mode dry_run -> enforce" in (await r.json())["changes"]
        st = await (await c.get("/v1/status", headers=oper)).json()
        assert st["actions"]["actions"]["memo"] == "enforce"
        audit = await (await c.get("/v1/audit?n=10", headers=oper)).json()
        assert audit[-1]["event"] == "policy_reloaded" and audit[-1]["modes"] == {"memo": "enforce"}
        # an invalid policy is refused as a whole: the engine and the actions stay as they were
        actions.write_text(dry.replace("mode: dry_run", "mode: sometimes"))
        path.write_text(path.read_text().replace("revision: t1", "revision: t9"))
        r = await c.post("/v1/config/reload", headers=oper)
        assert r.status == 422
        st = await (await c.get("/v1/status", headers=oper)).json()
        assert st["actions"]["actions"]["memo"] == "enforce" and svc.cfg.revision == "t1"
        await svc.shutdown()
        await c.close()

    arun(go())


def test_gateway_streams_and_emits_the_lifecycle(tmp_path: Path) -> None:
    async def go() -> None:
        eng = FakeEngine(prefill_ms=5, decode_ms=1, slots=2, iters_per_ms=50)
        c, cap, servers = await _gateway(tmp_path, eng)
        r = await c.post("/v1/completions", json={"prompt": "hi", "max_tokens": 5, "stream": True},
                         headers={"X-Request-Id": "req-1"})  # fmt: skip
        body = await r.read()
        assert r.status == 200 and body.count(b'"text": "x"') == 5
        await asyncio.sleep(0.4)
        phases = [e["phase"] for e in cap.events if e["id"] == "req-1"]
        assert phases == ["arrived", "admitted", "started", "first_token", "completed"]
        done = next(e for e in cap.events if e["phase"] == "completed")
        assert done["output_tokens"] == 5 and done["stream"] == "chat/stable"
        m = await (await c.get("/metrics")).text()
        assert 'sit_gateway_requests_total{backend="stable",outcome="ok"} 1.0' in m
        assert "sit_gateway_ttft_seconds_bucket" in m
        await c.close()
        for s in servers:
            await s.close()

    arun(go())


def test_gateway_sheds_load_and_classifies_failures(tmp_path: Path) -> None:
    async def go() -> None:
        eng = FakeEngine(prefill_ms=300, decode_ms=1, slots=1, iters_per_ms=50)
        c, cap, servers = await _gateway(tmp_path, eng, max_concurrency=1, max_queue=0)
        body = {"prompt": "x", "max_tokens": 2, "stream": True}
        r1, r2 = await asyncio.gather(c.post("/v1/completions", json=body),
                                      c.post("/v1/completions", json=body))  # fmt: skip
        assert sorted([r1.status, r2.status]) == [200, 429]
        await r1.read()
        await r2.read()
        eng.faults["error_rate"] = 1.0
        r = await c.post("/v1/completions", json=body)
        assert r.status == 500
        r = await c.post("/v1/completions", json={"prompt": "x", "max_tokens": 0})
        assert r.status == 400
        await asyncio.sleep(0.4)
        terminal = sorted(e["phase"] + ":" + e.get("error_class", "") for e in cap.events
                          if e["phase"] in ("completed", "failed", "rejected"))  # fmt: skip
        assert terminal == ["completed:", "failed:client", "failed:server", "rejected:"]
        await c.close()
        for s in servers:
            await s.close()

    arun(go())


def test_gateway_admin_api_requires_the_token(tmp_path: Path) -> None:
    async def go() -> None:
        eng = FakeEngine(iters_per_ms=50)
        c, _, servers = await _gateway(tmp_path, eng)
        r = await c.put("/admin/routing", json={"weights": {"stable": 0}})
        assert r.status == 401
        auth = {"Authorization": "Bearer " + "a" * 32}
        r = await c.put("/admin/routing", json={"weights": {"stable": 0}}, headers=auth)
        assert r.status == 400  # at least one positive weight
        r = await c.put("/admin/admission", json={"max_concurrency": 3, "max_queue": 7},
                        headers=auth)  # fmt: skip
        assert (await r.json()) == {"stable": {"max_concurrency": 3, "max_queue": 7}}
        r = await c.put("/admin/faults", json={"backend": "stable", "error_rate": 2.0},
                        headers=auth)  # fmt: skip
        assert r.status == 400  # out of range
        r = await c.put("/admin/faults", json={"backend": "stable", "error_rate": 0.5})
        assert r.status == 401
        await c.close()
        for s in servers:
            await s.close()

    arun(go())


def test_bulkheads_keep_a_slow_backend_from_starving_another(tmp_path: Path) -> None:
    """The first live run: one shared admission limit let a throttled canary hold every slot
    and the stable version shed requests. Each backend now has its own limit."""

    async def go() -> None:
        slow = FakeEngine(prefill_ms=800, decode_ms=1, slots=4, iters_per_ms=50)
        fast = FakeEngine(prefill_ms=5, decode_ms=1, slots=4, iters_per_ms=50)
        s_slow, s_fast = TestServer(slow.app()), TestServer(fast.app())
        await s_slow.start_server()
        await s_fast.start_server()
        gw = Gateway(GatewayConfig({"canary": str(s_slow.make_url("")).rstrip("/"),
                                    "stable": str(s_fast.make_url("")).rstrip("/")},
                                   {"canary": 1, "stable": 0}, max_concurrency=2, max_queue=0,
                                   health_interval_s=0))  # fmt: skip
        c = TestClient(TestServer(gw.app()))
        await c.start_server()
        body = {"prompt": "x", "max_tokens": 2, "stream": True}
        slow_reqs = [asyncio.create_task(c.post("/v1/completions", json=body)) for _ in range(2)]
        await asyncio.sleep(0.2)  # the canary's two slots are now busy
        gw.cfg.weights = {"canary": 0.0, "stable": 1.0}
        r = await c.post("/v1/completions", json=body)
        assert r.status == 200  # the stable backend still has its own slots
        await r.read()
        for t in slow_reqs:
            await (await t).read()
        await c.close()
        await s_slow.close()
        await s_fast.close()

    arun(go())


def test_fault_hooks_inject_errors_and_drop_telemetry(tmp_path: Path) -> None:
    async def go() -> None:
        eng = FakeEngine(prefill_ms=5, decode_ms=1, slots=2, iters_per_ms=50)
        c, cap, servers = await _gateway(tmp_path, eng)
        auth = {"Authorization": "Bearer " + "a" * 32}
        r = await c.put("/admin/faults", json={"backend": "stable", "error_rate": 1.0,
                                                "clock_offset_s": 30.0}, headers=auth)  # fmt: skip
        assert r.status == 200
        r = await c.post("/v1/completions", json={"prompt": "x", "max_tokens": 2})
        assert r.status == 503
        await c.put("/admin/faults", json={"backend": "stable", "error_rate": 0.0,
                                           "drop_terminal": 1.0, "clock_offset_s": 0.0},
                    headers=auth)  # fmt: skip
        r = await c.post("/v1/completions", json={"prompt": "x", "max_tokens": 2, "stream": True},
                         headers={"X-Request-Id": "keep-going"})  # fmt: skip
        await r.read()
        await asyncio.sleep(0.4)
        failed = [e for e in cap.events if e["phase"] == "failed"]
        assert failed and failed[0]["t"] > time.time() + 20  # the injected clock offset
        phases = [e["phase"] for e in cap.events if e["id"] == "keep-going"]
        assert "completed" not in phases and "first_token" in phases
        m = await (await c.get("/metrics")).text()
        assert 'sit_gateway_fault_injection{backend="stable",kind="drop_terminal"} 1.0' in m
        await c.close()
        for s in servers:
            await s.close()

    arun(go())


def test_health_checks_eject_and_restore_a_backend(tmp_path: Path) -> None:
    async def go() -> None:
        good = FakeEngine(prefill_ms=1, decode_ms=1, slots=2, iters_per_ms=50)
        s_good = TestServer(good.app())
        await s_good.start_server()
        gw = Gateway(GatewayConfig({"stable": str(s_good.make_url("")).rstrip("/"),
                                    "canary": "http://127.0.0.1:9"},  # nothing listens here
                                   {"stable": 1, "canary": 100}, health_interval_s=0.05))  # fmt: skip
        c = TestClient(TestServer(gw.app()))
        await c.start_server()
        await asyncio.sleep(0.4)
        assert gw.healthy == {"stable": True, "canary": False}
        for _ in range(5):  # weight 100 on the dead canary, yet every request succeeds
            r = await c.post("/v1/completions", json={"prompt": "x", "max_tokens": 1})
            assert r.status == 200
        await c.close()
        await s_good.close()

    arun(go())


def test_tracing_exports_spans_over_otlp(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    pytest = __import__("pytest")
    pytest.importorskip("opentelemetry.sdk")

    async def go() -> None:
        got: list[str] = []

        async def collector(request: web.Request) -> web.Response:
            got.append(request.headers.get("Content-Type", ""))
            await request.read()
            return web.Response(status=200)

        app = web.Application()
        app.router.add_post("/v1/traces", collector)
        s_col = TestServer(app)
        await s_col.start_server()
        monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", str(s_col.make_url("")).rstrip("/"))
        monkeypatch.setenv("OTEL_BSP_SCHEDULE_DELAY", "50")
        eng = FakeEngine(prefill_ms=1, decode_ms=1, slots=2, iters_per_ms=50)
        c, _, servers = await _gateway(tmp_path, eng)
        r = await c.post("/v1/completions", json={"prompt": "x", "max_tokens": 2, "stream": True})
        await r.read()
        await c.close()  # shuts the tracer down, flushing the batch
        await asyncio.sleep(0.3)
        assert got and "protobuf" in got[0]
        for s in (*servers, s_col):
            await s.close()

    arun(go())


def test_inputs_that_would_fail_never_reach_the_journal(tmp_path: Path) -> None:
    """A malformed Alertmanager payload or a command for an unknown incident used to be
    journaled and then fail on every replay, so the monitor could not restart (review 05, M2)."""

    async def go() -> None:
        svc = MonitorService(_write_config(tmp_path))
        c = await _client(svc)
        assert svc.journal is not None
        before = svc.journal.last_seq
        r = await c.post("/v1/alertmanager", json={"alerts": [1]},
                         headers={"Authorization": f"Bearer {HOOK}"})  # fmt: skip
        assert r.status == 400
        r = await c.post("/v1/incidents/INC-99999/ack", json={},
                         headers={"Authorization": f"Bearer {OPER}"})  # fmt: skip
        assert r.status == 400 and "no incident" in (await r.json())["error"]
        await asyncio.sleep(0.3)
        recs = [x for x in svc.journal.read(after_seq=before) if x.kind != "tick"]
        assert recs == []
        m = await (await c.get("/metrics")).text()
        assert 'sit_inputs_refused_total{kind="op"} 1.0' in m
        await svc.shutdown()
        await c.close()

    arun(go())
    svc2 = MonitorService(tmp_path / "sit.yaml")
    svc2.recover()  # and the state recovers
    assert svc2.m_replay_failed._value.get() == 0


def test_a_new_state_starts_its_clock_from_wall_time(tmp_path: Path) -> None:
    """The first event no longer sets the window grid: an event a day old is late, and the
    engine's statuses reach Prometheus (reviews 05 and 06)."""

    async def go() -> str:
        svc = MonitorService(_write_config(tmp_path))
        c = await _client(svc)
        assert svc.engine is not None and svc.engine.next_k is not None
        old = _events(1, time.time() - 86_400)
        r = await c.post("/v1/events", json=old, headers={"Authorization": f"Bearer {TOKEN}"})
        assert r.status == 200
        await asyncio.sleep(0.3)
        m = await (await c.get("/metrics")).text()
        await svc.shutdown()
        await c.close()
        return m

    m = arun(go())
    assert 'sit_ingest_records_total{status="late"} 3.0' in m


def test_startup_grace_keeps_outage_windows_open_for_buffered_telemetry(tmp_path: Path) -> None:
    """After a restart the first tick used to close every window of the outage before the
    gateways delivered what they buffered, which was then dropped as late (review 06, R4)."""
    cfg = _write_config(tmp_path, grace="3s")
    auth = {"Authorization": f"Bearer {TOKEN}"}

    async def first() -> float:
        svc = MonitorService(cfg)
        c = await _client(svc)
        await asyncio.sleep(0.5)
        t_down = time.time()
        await svc.shutdown()
        await c.close()
        return t_down

    t_down = arun(first())

    async def second() -> str:
        await asyncio.sleep(2.0)  # the outage: the gateways buffer
        svc = MonitorService(cfg)
        c = await _client(svc)
        r = await c.post("/v1/events", json=_events(5, t_down + 1.0), headers=auth)
        assert (await r.json())["accepted"] == 15
        await asyncio.sleep(3.5)  # past the grace: the windows close with the buffered data
        m = await (await c.get("/metrics")).text()
        await svc.shutdown()
        await c.close()
        return m

    m = arun(second())
    assert 'sit_ingest_records_total{status="applied"} 15.0' in m
    # nothing was late (the series exist at zero from start-up: I50)
    assert 'sit_ingest_records_total{status="late"} 0.0' in m
    assert 'sit_ingest_records_total{status="late_after_expiry"} 0.0' in m


def test_gateway_bounds_request_bodies(tmp_path: Path) -> None:
    """A body over the size limit is refused with 413, and bodies held by queued requests are
    capped in total, so clients cannot exhaust the gateway's memory (review 10, R1)."""

    async def go() -> None:
        eng = FakeEngine(prefill_ms=5, decode_ms=1, slots=4, iters_per_ms=50)
        s_eng = TestServer(eng.app())
        await s_eng.start_server()
        servers = [s_eng]
        gw = Gateway(GatewayConfig({"a": str(s_eng.make_url("")).rstrip("/")}, {"a": 1},
                                   health_interval_s=0, max_body_bytes=4096,
                                   max_inflight_body_bytes=8192))  # fmt: skip
        gc = TestClient(TestServer(gw.app()))
        await gc.start_server()
        big = {"model": "m", "prompt": "x" * 5000}
        assert (await gc.post("/v1/completions", json=big)).status == 413
        gw._body_bytes = 7000  # as if other requests held their bodies
        ok = {"model": "m", "max_tokens": 4, "prompt": "x" * 2000}
        r = await gc.post("/v1/completions", json=ok)
        assert r.status == 503 and r.headers["Retry-After"] == "1"
        gw._body_bytes = 0
        r = await gc.post("/v1/completions", json=ok)
        assert r.status == 200 and gw._body_bytes == 0  # released when the request ends
        await gc.close()
        for srv in servers:
            await srv.close()

    arun(go())


def test_monitor_refuses_to_serve_without_tokens_unless_told(tmp_path: Path) -> None:
    """Review 10, R11: no ingest, operator or webhook token is a configuration error, not an open
    API, unless the config says auth.allow_unauthenticated: true (the local demo does); and the
    three tokens must differ (R2: each is refused on the others' endpoints)."""
    import pytest

    from sit.ops.config import ServiceConfigError

    path = _write_config(tmp_path)
    text = path.read_text()
    full = (
        "auth: {ingest_token_file: ingest, operator_token_file: oper, webhook_token_file: hook}\n"
    )
    path.write_text(
        text.replace(full, "auth: {ingest_token_file: ingest, operator_token_file: oper}\n")
    )
    with pytest.raises(ServiceConfigError, match="no webhook token"):
        MonitorService(path)
    (tmp_path / "hook").write_text(TOKEN)
    path.write_text(text)
    with pytest.raises(ServiceConfigError, match="must differ"):
        MonitorService(path)
    path.write_text(text.replace(full, "auth: {allow_unauthenticated: true}\n"))
    svc = MonitorService(path)
    assert svc.ingest_token is None and svc.operator_token is None and svc.webhook_token is None


def test_webhook_size_priority_streams_and_pruning(tmp_path: Path) -> None:
    """Review 10, R3: an oversized webhook is refused before it is parsed; /metrics exports the
    configured priority streams even when other streams would fill the export cap; and the
    service forgets the metrics of streams the engine retired."""

    async def go() -> None:
        path = _write_config(tmp_path, metrics="{max_streams: 2, priority_streams: [chat/z]}")
        path.write_text(path.read_text().replace("server: {", "server: {webhook_max_bytes: 2048, "))
        svc = MonitorService(path)
        c = await _client(svc)
        big = {"alerts": [{"labels": {"alertname": "X", "pad": "p" * 4000}}]}
        r = await c.post("/v1/alertmanager", json=big, headers={"Authorization": f"Bearer {HOOK}"})
        assert r.status == 413
        t0 = time.time()  # the clock starts at wall time: older events would be late
        evs = []
        for s in ("chat/a", "chat/b", "chat/z"):
            for e in _events(5, t0):
                evs.append({**e, "stream": s, "id": s + e["id"]})
        r = await c.post("/v1/events", json=evs, headers={"Authorization": f"Bearer {TOKEN}"})
        assert r.status == 200
        for _ in range(100):
            if len(svc.last_windows) == 3:
                break
            await asyncio.sleep(0.1)
        assert sorted(svc.last_windows) == ["chat/a", "chat/b", "chat/z"]
        assert svc.exported_streams(svc.last_windows) == ["chat/z", "chat/a"]
        m = await (await c.get("/metrics")).text()
        assert 'stream="chat/z"' in m and 'stream="chat/b"' not in m
        assert svc.engine is not None
        del svc.engine.streams["chat/a"]  # as the engine's idle retirement does
        svc._prune_streams()
        assert "chat/a" not in svc.last_windows and "chat/a" not in svc.cum_requests
        assert all(k[0] != "chat/a" for k in svc.cum_slo)
        await svc.shutdown()
        await c.close()

    arun(go())


class _Scripted:
    """A stand-in model server that streams exactly the given byte chunks, with pauses."""

    def __init__(self, chunks: list[tuple[float, bytes]]) -> None:
        self.chunks = chunks

    def app(self) -> web.Application:
        async def h(request: web.Request) -> web.StreamResponse:
            await request.read()
            resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
            await resp.prepare(request)
            for pause, data in self.chunks:
                await asyncio.sleep(pause)
                await resp.write(data)
            await resp.write_eof()
            return resp

        a = web.Application()
        a.router.add_post("/v1/chat/completions", h)
        return a


def test_gateway_parses_crlf_reasoning_usage_and_enforces_the_first_token_deadline(
    tmp_path: Path,
) -> None:
    """Review 06: SSE with CRLF framing counts; a reasoning delta is a first token; the server's
    usage count is the output token count; keep-alive comments do not extend the first-token
    deadline (sock_read alone was an idle timeout)."""
    import json as _json

    def ev(obj: dict[str, Any], nl: bytes = b"\r\n") -> bytes:
        return b"data: " + _json.dumps(obj).encode() + nl + nl

    async def go() -> None:
        reasoning = {"choices": [{"delta": {"reasoning_content": "hm"}}]}
        content = {"choices": [{"delta": {"content": "x"}}]}
        final = {"choices": [{"delta": {}}], "usage": {"completion_tokens": 7}}
        crlf = _Scripted([(0.0, ev(reasoning)[:9]), (0.01, ev(reasoning)[9:]),  # split mid-event
                          (0.01, ev(content)), (0.01, ev(content, b"\r")),
                          (0.01, ev(final)), (0.0, b"data: [DONE]\r\n\r\n")])  # fmt: skip
        c, cap, servers = await _gateway(tmp_path, crlf)  # type: ignore[arg-type]
        r = await c.post("/v1/chat/completions", json={"stream": True, "messages": []},
                         headers={"X-Request-Id": "crlf-1"})  # fmt: skip
        assert r.status == 200
        await r.read()
        await asyncio.sleep(0.3)
        mine = {e["phase"]: e for e in cap.events if e["id"] == "crlf-1"}
        assert "first_token" in mine and mine["completed"]["output_tokens"] == 7
        assert mine["arrived"]["t"] <= mine["first_token"]["t"] <= mine["completed"]["t"]
        await c.close()
        for s in servers:
            await s.close()

        pings = _Scripted([(0.05, b": keep-alive\n\n")] * 12 + [(0.0, ev(content, b"\n"))])
        c, cap, servers = await _gateway(tmp_path, pings, first_token_timeout_s=0.3)  # type: ignore[arg-type]
        r = await c.post("/v1/chat/completions", json={"stream": True, "messages": []},
                         headers={"X-Request-Id": "slow-1"})  # fmt: skip
        await r.read()
        await asyncio.sleep(0.3)
        phases = [e["phase"] for e in cap.events if e["id"] == "slow-1"]
        assert phases[-1] == "timed_out" and "first_token" not in phases
        await c.close()
        for s in servers:
            await s.close()

    arun(go())


def test_a_reload_attaches_a_new_detector_to_existing_streams(tmp_path: Path) -> None:
    """Review 05, R7: a detector added by a reload reaches the streams that already exist (it
    used to need a monitor started from an empty state); a restart keeps it with its state."""
    from ops_helpers import fitted_detector

    from sit.io import save_bundle

    det = fitted_detector()
    save_bundle(tmp_path / "d.bundle", det.model, det.calibrator, n_min=det.n_min)

    async def go() -> list[str]:
        path = _write_config(tmp_path)
        svc = MonitorService(path)
        c = await _client(svc)
        r = await c.post("/v1/events", json=_events(3, time.time()),
                         headers={"Authorization": f"Bearer {TOKEN}"})  # fmt: skip
        assert r.status == 200
        assert svc.engine is not None and svc.engine.streams["chat/a"].detector is None
        path.write_text(path.read_text() + 'detectors: [{bundle: d.bundle, streams: ["chat/*"]}]\n')
        r = await c.post("/v1/config/reload", headers={"Authorization": f"Bearer {OPER}"})
        body = await r.json()
        assert r.status == 200, body
        assert svc.engine.streams["chat/a"].detector is not None
        await svc.shutdown()
        await c.close()
        return list(body["changes"])

    changes = arun(go())
    assert "stream chat/a: detector attached (fresh state)" in changes
    svc2 = MonitorService(tmp_path / "sit.yaml")
    svc2.recover()
    assert svc2.engine is not None
    st = svc2.engine.streams["chat/a"]
    assert (
        st.detector is not None
        and st.detector_source
        and st.detector_source.startswith("d.bundle@")
    )


def test_the_queue_is_bounded_in_events_and_a_dropped_tick_is_applied_later(tmp_path: Path) -> None:
    """Review 06, R6: the ingest queue is bounded in events as well as in batches, and a tick
    that found the queue full is applied right after the consumer's current input, so the
    event-time clock does not stall behind a backlog."""

    async def go() -> None:
        path = _write_config(tmp_path)
        path.write_text(
            path.read_text().replace("server: {", "server: {ack: queued, queue_events: 8, ")
        )
        svc = MonitorService(path)
        c = await _client(svc, background=False)  # nothing consumes the queue yet
        auth = {"Authorization": f"Bearer {TOKEN}"}
        r = await c.post("/v1/events", json=_events(2, time.time()), headers=auth)  # 6 events
        assert r.status == 202  # queued (acknowledged before it is applied)
        r = await c.post("/v1/events", json=_events(2, time.time() + 1), headers=auth)
        assert r.status == 429  # 6 queued + 6 more > 8
        assert svc._queued_events == 6
        assert svc.engine is not None
        clock0 = svc.engine.clock
        svc._missed_tick = time.time() + 2.0  # as if the ticker had found the queue full
        await svc.start_background()
        for _ in range(50):
            if svc.engine.clock >= clock0 + 1.5 and svc._queued_events == 0:
                break
            await asyncio.sleep(0.1)
        assert svc._missed_tick is None and svc.engine.clock >= clock0 + 1.5
        assert svc._queued_events == 0
        await svc.shutdown()
        await c.close()

    arun(go())


def test_engine_alerts_are_pushed_to_alertmanager_and_their_resolution_too(tmp_path: Path) -> None:
    """The engine's own alerts reach the one router (Alertmanager) by a push every
    ``push_interval``: firing alerts with their labels, severity and an expiry, then the
    resolution with an end time and no start (AUDIT_V3 I39: this path had no test)."""

    class Sink:
        def __init__(self) -> None:
            self.posts: list[list[dict[str, Any]]] = []

        async def h(self, request: web.Request) -> web.Response:
            self.posts.append(await request.json())
            return web.json_response({})

    async def go() -> None:
        sink = Sink()
        app = web.Application()
        app.router.add_post("/api/v2/alerts", sink.h)
        am = TestServer(app)
        await am.start_server()
        url = str(am.make_url("")).rstrip("/")
        svc = MonitorService(
            _write_config(tmp_path, alertmanager=f"{{url: '{url}', push_interval: 0.2s}}")
        )
        c = await _client(svc)
        auth = {"Authorization": f"Bearer {TOKEN}"}
        for _ in range(4):  # failing traffic: the availability burn-rate alert fires
            await c.post("/v1/events", json=_events(20, time.time(), fail=0.5), headers=auth)
            await asyncio.sleep(0.6)

        def pushed(resolved: bool) -> list[dict[str, Any]]:
            return [a for body in sink.posts for a in body
                    if a["labels"].get("stream") == "chat/a"
                    and ("startsAt" not in a) == resolved]  # fmt: skip

        for _ in range(50):
            if pushed(resolved=False):
                break
            await asyncio.sleep(0.2)
        firing = pushed(resolved=False)
        assert firing, "no firing alert was pushed"
        a = firing[0]
        assert a["labels"]["source"] == "sit-engine" and a["labels"]["severity"] in (
            "page",
            "ticket",
        )
        assert a["labels"]["alertname"] and a["endsAt"] > a["startsAt"]
        names = {x["labels"]["alertname"] for x in firing}
        for _ in range(100):  # no more traffic: the alerts resolve and the resolution is pushed
            if {x["labels"]["alertname"] for x in pushed(resolved=True)} >= names:
                break
            await asyncio.sleep(0.2)
        done = pushed(resolved=True)
        assert {x["labels"]["alertname"] for x in done} >= names
        assert all("endsAt" in x for x in done)
        m = await (await c.get("/metrics")).text()
        assert 'sit_alertmanager_pushes_total{result="ok"}' in m
        await svc.shutdown()
        await c.close()
        await am.close()

    arun(go())


def test_reload_refuses_an_unreadable_policy_and_keeps_a_removed_one_until_restart(
    tmp_path: Path,
) -> None:
    async def go() -> None:
        path = _write_config(tmp_path)
        svc = MonitorService(path)
        c = await _client(svc)
        oper = {"Authorization": f"Bearer {OPER}"}
        good = path.read_text()
        actions = tmp_path / "actions.yaml"
        policy = actions.read_text()
        actions.write_text("actions: [unclosed\n")  # not YAML: the whole reload is refused
        path.write_text(good.replace("revision: t1", "revision: t2"))
        r = await c.post("/v1/config/reload", headers=oper)
        body = await r.json()
        # the service configuration's own loader parses the policy it names, so the problem
        # comes back under that key
        assert r.status == 422 and any(p.startswith("actions_file") for p in body["problems"])
        assert svc.cfg.revision == "t1"
        actions.write_text(policy)
        path.write_text(good.replace("revision: t1", "revision: t3").replace(
            "actions_file: actions.yaml\n", ""))  # fmt: skip
        r = await c.post("/v1/config/reload", headers=oper)
        assert r.status == 200, await r.text()
        changes = (await r.json())["changes"]
        assert "actions_file removed: the running action policy stays until restart" in changes
        st = await (await c.get("/v1/status", headers=oper)).json()
        assert st["actions"]["actions"] == {"memo": "dry_run"} and svc.cfg.revision == "t3"
        await svc.shutdown()
        await c.close()

    arun(go())


class _Delayed:
    """A model server that answers only after ``delay`` seconds, response headers included (the
    way a server that sends headers with its first token behaves)."""

    def __init__(self, delay: float) -> None:
        self.delay = delay
        self.seen = 0

    def app(self) -> web.Application:
        async def h(request: web.Request) -> web.StreamResponse:
            body = await request.json()
            self.seen += 1
            await asyncio.sleep(self.delay)
            if not body.get("stream"):
                return web.json_response({"choices": [{"text": "ok", "finish_reason": "stop"}],
                                          "usage": {"completion_tokens": 1}})  # fmt: skip
            resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
            await resp.prepare(request)
            await resp.write(b'data: {"choices": [{"delta": {"content": "x"}}]}\n\n')
            await resp.write(b'data: {"choices": [{"delta": {}, "finish_reason": "stop"}]}\n\n'
                             b"data: [DONE]\n\n")  # fmt: skip
            await resp.write_eof()
            return resp

        a = web.Application()
        a.router.add_post("/v1/chat/completions", h)
        return a


def _phases(cap: Capture, rid: str) -> list[str]:
    return [e["phase"] for e in cap.events if e["id"] == rid]


def test_streams_that_break_off_or_report_an_error_are_failed_generations(tmp_path: Path) -> None:
    """Review 03, M1 and V1: after the response headers every ending used to be a clean 200
    counted ok. A stream that ends without a finish reason or [DONE], or that carries the server's
    error event, is now a failed generation, and the client's stream says so."""
    import json as _json

    def ev(obj: dict[str, Any]) -> bytes:
        return b"data: " + _json.dumps(obj).encode() + b"\n\n"

    content = {"choices": [{"delta": {"content": "x"}}]}
    finish = {
        "choices": [{"delta": {}, "finish_reason": "stop"}],
        "usage": {"completion_tokens": 1},
    }
    cases = {
        "broken": [(0.0, ev(content))] * 3,  # three tokens, then the connection closes
        "error": [(0.0, ev(content)), (0.0, ev({"error": {"message": "out of memory"}}))],
        "empty": [(0.0, b"data: [DONE]\n\n")],  # finished with no token (review 03, R2: open)
        "ok": [(0.0, ev(content)), (0.0, ev(finish)), (0.0, b"data: [DONE]\n\n")],
    }

    async def go() -> None:
        for name, chunks in cases.items():
            c, cap, servers = await _gateway(tmp_path, _Scripted(chunks))  # type: ignore[arg-type]
            r = await c.post("/v1/chat/completions", json={"stream": True, "messages": []},
                             headers={"X-Request-Id": f"v1-{name}"})  # fmt: skip
            body = await r.read()
            await asyncio.sleep(0.3)
            ph = _phases(cap, f"v1-{name}")
            done = next((e for e in cap.events if e["id"] == f"v1-{name}" and
                         e["phase"] == "completed"), None)  # fmt: skip
            m = await (await c.get("/metrics")).text()
            assert r.status == 200, name  # the headers were sent before the stream went wrong
            if name == "broken":
                assert ph[-1] == "failed" and b'"type": "upstream_incomplete"' in body
                assert 'sit_gateway_requests_total{backend="stable",outcome="error"} 1.0' in m
            elif name == "error":
                assert ph[-1] == "failed" and b"out of memory" in body
                assert b"upstream_incomplete" not in body  # the server's own error reached it
            elif name == "empty":
                assert ph[-1] == "completed" and done is not None and done["output_tokens"] == 0
                # counted, so EmptyCompletions can ticket (promtool scenario 14)
                assert 'sit_gateway_empty_completions_total{backend="stable"} 1.0' in m
            else:
                assert ph[-1] == "completed" and done is not None and done["output_tokens"] == 1
                assert b'"error"' not in body
            await c.close()
            for s in servers:
                await s.close()

    arun(go())


def test_deadlines_run_from_arrival_and_cover_the_wait_for_headers(tmp_path: Path) -> None:
    """Review 03, M2 and V2: the first-token deadline counts the admission wait and the wait for
    the server's response headers; a request that gets no headers in time is a 504 with nothing
    sent; a non-streaming request is held to the total budget, and a late one is a 504, never a
    truncated 200."""

    async def go() -> None:
        slow = _Delayed(0.2)
        c, cap, servers = await _gateway(tmp_path, slow, first_token_timeout_s=0.3,  # type: ignore[arg-type]
                                         total_timeout_s=2.0, max_concurrency=1)  # fmt: skip
        # A takes the only slot for 0.2 s; B waits for it, then the server needs 0.2 s more for
        # its headers: B's first-token deadline (0.3 s from its arrival) passes in between
        a = asyncio.ensure_future(c.post("/v1/chat/completions", json={"stream": False},
                                         headers={"X-Request-Id": "v2-a"}))  # fmt: skip
        await asyncio.sleep(0.02)
        t0 = time.monotonic()
        r = await c.post("/v1/chat/completions", json={"stream": True},
                         headers={"X-Request-Id": "v2-b"})  # fmt: skip
        took = time.monotonic() - t0
        assert r.status == 504 and 0.25 <= took < 0.48, took
        ra = await a
        assert ra.status == 200 and (await ra.json())["usage"]["completion_tokens"] == 1
        await asyncio.sleep(0.3)
        assert _phases(cap, "v2-b")[-1] == "timed_out" and _phases(cap, "v2-a")[-1] == "completed"
        await c.close()
        for s in servers:
            await s.close()
        # a non-streaming answer later than the total budget: 504, not a 200 cut short
        late = _Delayed(1.0)
        c, cap, servers = await _gateway(tmp_path, late, first_token_timeout_s=0.3,  # type: ignore[arg-type]
                                         total_timeout_s=0.6)  # fmt: skip
        r = await c.post("/v1/chat/completions", json={"stream": False},
                         headers={"X-Request-Id": "v2-c"})  # fmt: skip
        assert r.status == 504
        await asyncio.sleep(0.3)
        assert _phases(cap, "v2-c")[-1] == "timed_out"
        await c.close()
        for s in servers:
            await s.close()

    arun(go())


def test_a_client_that_leaves_while_queued_is_never_forwarded(tmp_path: Path) -> None:
    """Review 03, V4: the request is cancelled where it waits, recorded as cancelled, and the
    slot passes to the next request."""

    async def go() -> None:
        slow = _Delayed(0.4)
        c, cap, servers = await _gateway(tmp_path, slow, max_concurrency=1)  # type: ignore[arg-type]
        a = asyncio.ensure_future(c.post("/v1/chat/completions", json={"stream": False},
                                         headers={"X-Request-Id": "v4-a"}))  # fmt: skip
        await asyncio.sleep(0.05)
        b = asyncio.ensure_future(c.post("/v1/chat/completions", json={"stream": False},
                                         headers={"X-Request-Id": "v4-b"}))  # fmt: skip
        await asyncio.sleep(0.1)
        b.cancel()  # the client gives up while B waits for admission
        with contextlib.suppress(asyncio.CancelledError):
            await b
        assert (await a).status == 200
        r = await c.post("/v1/chat/completions", json={"stream": False},
                         headers={"X-Request-Id": "v4-c"})  # fmt: skip
        assert r.status == 200
        await asyncio.sleep(0.3)
        assert slow.seen == 2  # A and C; B never reached the server
        assert _phases(cap, "v4-b") == ["arrived", "cancelled"]
        await c.close()
        for s in servers:
            await s.close()

    arun(go())


def test_the_gateway_refuses_more_output_tokens_than_its_cap(tmp_path: Path) -> None:
    async def go() -> None:
        eng = FakeEngine(prefill_ms=1, decode_ms=1, slots=1, iters_per_ms=50)
        c, _cap, servers = await _gateway(tmp_path, eng, max_output_tokens=16)
        for mt, want in ((17, 400), (True, 400), (0, 400), ("8", 400), (8, 200)):
            r = await c.post("/v1/completions", json={"prompt": "hi", "max_tokens": mt})
            assert r.status == want, (mt, r.status)
        r = await c.post("/v1/completions", json={"prompt": "hi"})  # the server's own limit applies
        assert r.status == 200
        await c.close()
        for s in servers:
            await s.close()

    arun(go())


def test_every_series_a_rule_takes_a_rate_of_exists_before_its_first_event(tmp_path: Path) -> None:
    """Found by drill 12 (AUDIT_V3 I50): ``sit_config_reloads_total{result="invalid"}`` appeared
    at the first bad reload with the value 1, so ``increase()`` saw no increase and
    ConfigReloadFailed never fired. Every counter series a generated rule takes ``rate()`` or
    ``increase()`` of must exist at zero from start-up, on the monitor or on the gateway."""
    import re

    from prometheus_client import generate_latest
    from prometheus_client.parser import text_string_to_metric_families

    async def go() -> str:
        svc = MonitorService(_write_config(tmp_path))
        c = await _client(svc, background=False)
        text = await (await c.get("/metrics")).text()
        await svc.shutdown()
        await c.close()
        return text

    gw = Gateway(GatewayConfig({"stable": "http://127.0.0.1:9", "canary": "http://127.0.0.1:9"},
                               {"stable": 1, "canary": 0},
                               monitor_urls=["http://127.0.0.1:9"]))  # fmt: skip
    text = arun(go()) + generate_latest(gw.registry).decode()
    samples = [(s.name, s.labels) for fam in text_string_to_metric_families(text)
               for s in fam.samples]  # fmt: skip
    rules = (Path(__file__).resolve().parents[1]
             / "deploy/prometheus/rules/sit-rules.yaml").read_text()  # fmt: skip
    selectors = set(re.findall(r"\b(?:rate|increase)\((sit_\w+)(?:\{([^}]*)\})?\[", rules))
    assert len(selectors) >= 10, selectors

    def matches(labels: dict[str, str], matchers: list[tuple[str, str, str]]) -> bool:
        for name, op, value in matchers:
            v = labels.get(name, "")
            hit = re.fullmatch(value, v) is not None if "~" in op else v == value
            if hit != (op in ("=", "=~")):
                return False
        return True

    missing = []
    for metric, sel in sorted(selectors):
        matchers = re.findall(r'(\w+)\s*(=~|!~|!=|=)\s*"([^"]*)"', sel)
        wanted: list[list[tuple[str, str, str]]] = [matchers]
        for i, (name, op, value) in enumerate(matchers):  # each alternative of a =~ on its own
            if op == "=~":
                wanted = [[*m[:i], (name, "=", alt), *m[i + 1:]] for m in wanted
                          for alt in value.split("|")]  # fmt: skip
        for m in wanted:
            if not any(n == metric and matches(lab, m) for n, lab in samples):
                missing.append(f"{metric}{{{m}}}")
    assert not missing, missing
    # and they are zero: nothing has happened yet
    zero = {f'{n}{{{",".join(f"{k}={v}" for k, v in sorted(lab.items()))}}}'
            for fam in text_string_to_metric_families(text) for s in fam.samples
            for n, lab in [(s.name, s.labels)] if s.value == 0}  # fmt: skip
    assert "sit_config_reloads_total{result=invalid}" in zero
    assert "sit_actions_total{action=memo,result=rollback_failed}" in zero
    assert "sit_gateway_requests_total{backend=canary,outcome=error}" in zero
    assert "sit_gateway_empty_completions_total{backend=stable}" in zero


def test_the_service_syncs_an_interval_journal_on_its_own_timer(tmp_path: Path) -> None:
    """Final review 06, round 2: no test ran the service's timer. With no further input (ticks
    every 5 s), a record the append did not sync is synced by the timer within the interval."""

    async def go() -> None:
        path = _write_config(tmp_path)
        text = path.read_text()
        text = text.replace("fsync: always,", "fsync: interval, fsync_interval: 1s,")
        path.write_text(text.replace("tick: 0.1s,", "tick: 5s,"))
        svc = MonitorService(path)
        c = await _client(svc)
        assert svc.journal is not None and svc.journal.fsync == "interval"
        auth = {"Authorization": f"Bearer {TOKEN}"}
        for _ in range(2):  # the first append syncs (a second has passed); the second does not
            r = await c.post("/v1/events", json=_events(2, time.time()), headers=auth)
            assert r.status == 200
        last = svc.journal.last_seq
        assert svc.journal._dirty
        t0 = time.monotonic()
        while svc.journal._dirty and time.monotonic() - t0 < 3:
            await asyncio.sleep(0.02)
        assert not svc.journal._dirty and time.monotonic() - t0 <= 1.2
        assert svc.journal.last_seq == last  # synced without a further append
        await svc.shutdown()
        await c.close()

    arun(go())


def test_readiness_and_a_gauge_report_a_state_file_that_refuses_appends(tmp_path: Path) -> None:
    """Final review 05, round 2: a failed journal stayed ready and green, so nothing showed it."""

    async def go() -> None:
        svc = MonitorService(_write_config(tmp_path))
        c = await _client(svc)
        assert svc.journal is not None
        assert (await c.get("/readyz")).status == 200
        m = await (await c.get("/metrics")).text()
        assert 'sit_state_write_failed{file="journal"} 0.0' in m
        svc.journal._failed = "fsync failed (test)"
        r = await c.get("/readyz")
        assert r.status == 503
        assert (await r.json())["write_failed"] == {"journal": "fsync failed (test)"}
        m = await (await c.get("/metrics")).text()
        assert 'sit_state_write_failed{file="journal"} 1.0' in m
        assert 'sit_state_write_failed{file="audit"} 0.0' in m
        svc.journal._failed = None
        assert (await c.get("/readyz")).status == 200
        await svc.shutdown()
        await c.close()

    arun(go())
