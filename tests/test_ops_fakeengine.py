"""The stand-in model server: what it answers, and the fault hooks the demo and the Compose drills
use, which need the admin token (AUDIT_V3 I39: the hooks and the error paths had no test)."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

import aiohttp
from aiohttp.test_utils import TestClient, TestServer

from sit.ops.fakeengine import FakeEngine, calibrate

TOKEN = "a" * 32


def test_calibration_measures_this_machine() -> None:
    assert calibrate(target_ms=5.0) > 0


def test_answers_and_refuses_like_a_completions_server(tmp_path: Path) -> None:
    async def go() -> None:
        eng = FakeEngine(prefill_ms=1, decode_ms=1, slots=1, iters_per_ms=50, model="m", seed=1)
        c = TestClient(TestServer(eng.app()))
        await c.start_server()
        r = await c.post("/v1/completions", json={"prompt": "hi", "max_tokens": 3})
        body = await r.json()
        assert r.status == 200 and body["choices"][0]["text"] == "xxx"
        assert body["usage"]["completion_tokens"] == 3 and body["model"] == "m"
        r = await c.post(
            "/v1/completions", data=b"{not json", headers={"Content-Type": "application/json"}
        )
        assert r.status == 400
        r = await c.post("/v1/completions", json={"prompt": "hi", "max_tokens": 0})
        assert r.status == 400
        assert (await (await c.get("/v1/models")).json())["data"] == [{"id": "m"}]
        assert (await (await c.get("/health")).json())["ok"] is True
        m = await (await c.get("/metrics")).text()
        assert 'fake_engine_requests_total{result="ok"} 1.0' in m
        assert 'fake_engine_requests_total{result="bad_request"} 2.0' in m
        # without an admin token configured the hooks can be read but never changed
        assert (await c.put("/admin/faults", json={"error_rate": 1})).status == 401
        await c.close()

    asyncio.run(go())


def test_fault_hooks_need_the_token_and_change_what_the_server_does(tmp_path: Path) -> None:
    async def go() -> None:
        (tmp_path / "admin").write_text(TOKEN + "\n")
        eng = FakeEngine(prefill_ms=1, decode_ms=1, slots=1, iters_per_ms=50, seed=1,
                         admin_token_file=str(tmp_path / "admin"))  # fmt: skip
        c = TestClient(TestServer(eng.app()))
        await c.start_server()
        auth = {"Authorization": f"Bearer {TOKEN}"}
        assert (await c.put("/admin/faults", json={"error_rate": 1})).status == 401
        assert (await c.put("/admin/faults", json={"error_rate": 1},
                            headers={"Authorization": "Bearer wrong"})).status == 401  # fmt: skip
        assert (await c.put("/admin/faults", json={"error_rate": -1}, headers=auth)).status == 400
        assert (await c.put("/admin/faults", json={"nope": 1}, headers=auth)).status == 400
        r = await c.put("/admin/faults", json={"error_rate": 1}, headers=auth)
        assert (await r.json())["error_rate"] == 1.0
        r = await c.post("/v1/completions", json={"prompt": "hi", "max_tokens": 2})
        assert r.status == 500  # an injected server error

        await c.put("/admin/faults", json={"error_rate": 0, "stall_s": 0.3}, headers=auth)
        t0 = time.perf_counter()
        r = await c.post("/v1/completions", json={"prompt": "hi", "max_tokens": 1})
        assert r.status == 200 and time.perf_counter() - t0 >= 0.3  # a stall before prefill

        await c.put("/admin/faults", json={"stall_s": 0, "midstream_error_rate": 1}, headers=auth)
        r = await c.post("/v1/completions", json={"prompt": "hi", "max_tokens": 6, "stream": True})
        got = b""
        try:
            async for chunk in r.content.iter_any():
                got += chunk
        except aiohttp.ClientPayloadError:
            pass  # the server dropped the connection in the middle of the stream, as injected
        assert got.count(b"data: ") == 3 and b"[DONE]" not in got  # half of six tokens, no end
        faults = await (await c.get("/admin/faults")).json()
        assert faults["midstream_error_rate"] == 1.0 and faults["stall_s"] == 0.0
        m = await (await c.get("/metrics")).text()
        assert 'fake_engine_requests_total{result="injected_error"} 1.0' in m
        assert 'fake_engine_requests_total{result="injected_midstream_error"} 1.0' in m
        await c.close()

    asyncio.run(go())
