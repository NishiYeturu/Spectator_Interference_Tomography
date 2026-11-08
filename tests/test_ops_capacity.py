"""Reviews 02 (infrastructure and capacity) and 04 (low latency): bounded memory for checkpoints
and backups, a bounded deduplication map, back-pressure before parsing, a consumer that yields,
rotated outputs, loop-lag and GC metrics, and SSE framing that does not delay first tokens."""

from __future__ import annotations

import asyncio
import gc
import hashlib
import hmac
import io
import json
import time
import tracemalloc
from pathlib import Path
from typing import Any

import pytest
from aiohttp import web
from test_ops_service import OPER, TOKEN, _client, _events, _gateway, _write_config, arun

from sit.checkpoint import _mac
from sit.ops.backup import BackupError, build_backup, restore_backup, verify_backup, write_backup
from sit.ops.engine import Engine, EngineConfig
from sit.ops.events import Event, Phase
from sit.ops.gateway import _SSESplitter
from sit.ops.service import MonitorService, RotatingOutputs
from sit.ops.state import FORMAT, read_header


def test_the_mac_is_unchanged_and_the_header_is_read_as_one_line(tmp_path: Path) -> None:
    key, header, payload = b"k" * 32, {"format": FORMAT, "seq": 3}, b"\x00\x01" * 1000
    head = json.dumps(header, sort_keys=True).encode()
    assert _mac(key, header, payload) == hmac.new(key, head + b"\n" + payload,
                                                  hashlib.sha256).hexdigest()  # fmt: skip
    p = tmp_path / "state-000000000003.ckpt"
    with open(p, "wb") as f:
        f.write(json.dumps(header).encode() + b"\n")
        f.write(b"x" * (16 << 20))
    tracemalloc.start()
    try:
        assert read_header(p)["seq"] == 3
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert peak < 1 << 20  # V3: it used to read the whole file (twice its size in copies)
    (tmp_path / "nohead.ckpt").write_bytes(b"y" * (2 << 20))
    with pytest.raises(Exception, match="not an engine checkpoint"):
        read_header(tmp_path / "nohead.ckpt")


def _req(rid: str, t: float) -> list[Event]:
    return [Event("chat/a", rid, Phase.ARRIVED, t, streaming=False),
            Event("chat/a", rid, Phase.COMPLETED, t + 0.1, output_tokens=1)]  # fmt: skip


def test_the_deduplication_map_is_bounded_and_counted() -> None:
    cfg = EngineConfig(width_s=1.0, allowed_lateness_s=0.0, request_timeout_s=5.0,
                       dedup_retention_s=10.0, max_dedup_total=10)  # fmt: skip
    eng = Engine(cfg)
    t0 = 1_700_000_000.0
    eng.advance(t0)
    eng.ingest([e for i in range(10) for e in _req(f"a{i}", t0 + 0.2)])
    eng.advance(t0 + 2.5)  # the window closes: ten ids move to the deduplication map
    assert eng.stats()["dedup_entries"] == 10 and eng._dedup() == 10
    out = eng.ingest(_req("b0", t0 + 2.6))
    assert (
        out["inflight_full"] == 2 and out["applied"] == 0
    )  # refused, counted, not dropped silently
    eng.advance(t0 + 15.0)  # past the retention: the ids are forgotten
    assert eng.stats()["dedup_entries"] == 0 and eng._dedup() == 0
    assert eng.ingest(_req("b1", t0 + 15.1))["applied"] == 2
    # the running count survives a restore that predates it (recounted when unknown)
    eng._dedup_total = None
    assert eng._dedup() == sum(len(s.retired) for s in eng.streams.values())


def test_outputs_rotate_by_size_and_keep_the_newest(tmp_path: Path) -> None:
    out = RotatingOutputs(tmp_path / "o" / "windows.ndjson", max_bytes=100, keep=2)
    for i in range(30):
        out.write(json.dumps({"i": i, "pad": "x" * 10}) + "\n")
    out.close()
    files = out.files()
    assert [f.name for f in files] == ["windows.ndjson.2", "windows.ndjson.1", "windows.ndjson"]
    assert all(f.stat().st_size <= 100 for f in files) and out.rotations > 2
    seen = [json.loads(line)["i"] for f in files for line in f.read_text().splitlines()]
    assert seen == sorted(seen) and seen[-1] == 29  # oldest first, the newest kept


def test_ingest_is_refused_before_parsing_when_the_queue_is_full(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review 04, V6: with the queue full, a batch of 10,000 records gets 429 and no record is
    parsed (refused batches used to be parsed first, in the loop that drains the queue)."""
    import sit.ops.service as service

    async def go() -> None:
        path = _write_config(tmp_path)
        path.write_text(path.read_text().replace("startup_grace: 0s}", "startup_grace: 0s, "
                                                 "queue_events: 5, ack: queued}"))  # fmt: skip
        svc = MonitorService(path)
        assert svc.cfg.queue_events == 5
        c = await _client(svc, background=False)  # no consumer: the queue fills
        auth = {"Authorization": f"Bearer {TOKEN}"}
        r = await c.post("/v1/events", json=_events(1, time.time()), headers=auth)
        assert r.status == 202 and svc._queued_events == 3  # one summary: three events
        calls = 0
        real = service.parse_record

        def counting(obj: Any) -> Any:
            nonlocal calls
            calls += 1
            return real(obj)

        monkeypatch.setattr(service, "parse_record", counting)
        r = await c.post("/v1/events", json=_events(10_000, time.time()), headers=auth)
        assert r.status == 429 and calls == 0
        # a queue already at its bound refuses before the body is even read
        svc._queued_events = 5
        r = await c.post("/v1/events", json=_events(1, time.time()), headers=auth)
        assert r.status == 429 and calls == 0
        await c.close()

    arun(go())


def test_the_consumer_yields_between_queued_inputs(tmp_path: Path) -> None:
    """Review 04, M4: ``Queue.get`` returns at once while items wait, so the consumer ran a whole
    backlog as one step; other tasks (handlers, probes) now run between inputs."""

    async def go() -> None:
        svc = MonitorService(_write_config(tmp_path))
        c = await _client(svc, background=False)
        now = time.time()
        for i in range(50):
            svc.queue.put_nowait(("tick", now + i * 0.001, None))
        seen: list[int] = []
        consumer = asyncio.get_running_loop().create_task(svc._consumer())

        async def probe() -> None:
            seen.append(svc.queue.qsize())

        await asyncio.get_running_loop().create_task(probe())
        await asyncio.sleep(0.3)
        consumer.cancel()
        assert seen and seen[0] > 0  # ran while inputs were still queued
        await c.close()

    arun(go())


def test_loop_lag_gc_and_volume_metrics_are_exported(tmp_path: Path) -> None:
    async def go() -> None:
        svc = MonitorService(_write_config(tmp_path, outputs_file="outputs/windows.ndjson"))
        c = await _client(svc)
        gc.collect()
        await asyncio.sleep(0.35)
        m = await (await c.get("/metrics")).text()
        for name in ("sit_event_loop_lag_seconds_bucket", "sit_event_loop_lag_max_seconds",
                     "sit_gc_pause_seconds_count", "sit_state_volume_free_bytes",
                     "sit_state_volume_size_bytes", "sit_outputs_bytes"):  # fmt: skip
            assert name in m, name
        await svc.shutdown()
        await c.close()

    arun(go())


def test_backups_stream_and_a_failed_restore_leaves_the_state_untouched(tmp_path: Path) -> None:
    async def go() -> bytes:
        svc = MonitorService(_write_config(tmp_path / "src"))
        c = await _client(svc)
        auth = {"Authorization": f"Bearer {TOKEN}"}
        for _ in range(3):
            await c.post("/v1/events", json=_events(10, time.time()), headers=auth)
            await asyncio.sleep(0.5)
        r = await c.get("/v1/backup", headers={"Authorization": f"Bearer {OPER}"})
        assert r.status == 200 and r.content_length and r.content_length > 0
        data = await r.read()
        assert not any((tmp_path / "src" / "state" / ".backup-tmp").iterdir())  # cleaned up
        await svc.shutdown()
        await c.close()
        return data

    (tmp_path / "src").mkdir()
    data = arun(go())
    # streamed into place and verified before it replaces anything; a truncated download is not
    # kept (and does not rotate a good backup away)
    good = write_backup(io.BytesIO(data), tmp_path / "b", keep=1)
    assert verify_backup(good)["checkpoint"]["seq"] >= 1
    with pytest.raises(BackupError):
        write_backup(io.BytesIO(data[: len(data) // 2]), tmp_path / "b", keep=1)
    assert sorted(p.name for p in (tmp_path / "b").iterdir()) == [good.name]
    # a restore that fails half-way (a member does not match) moves nothing aside
    state = tmp_path / "src" / "state"
    before = sorted(str(p.relative_to(state)) for p in state.rglob("*") if p.is_file())
    import tarfile

    bad = tmp_path / "bad.tar.gz"
    with tarfile.open(good, "r:gz") as tin, tarfile.open(bad, "w:gz") as tout:
        for m in tin:
            f = tin.extractfile(m)
            b = f.read() if f else b""
            if m.name.startswith("journal/"):
                b = b[:-2] + b"X\n"
            tout.addfile(m, io.BytesIO(b))
    with pytest.raises(BackupError, match="SHA-256"):
        restore_backup(bad, state, force=True)
    after = sorted(str(p.relative_to(state)) for p in state.rglob("*") if p.is_file())
    assert after == before and not list(state.glob("pre-restore-*"))
    assert not list(state.glob(".restore-*"))
    assert build_backup(state)  # the in-memory variant still works


def test_sse_splitter_handles_cr_only_and_split_crlf() -> None:
    sp = _SSESplitter()
    assert sp.feed(b"data: 1\r\r") == [b"data: 1"]  # CR-only: recognised at once
    assert sp.feed(b"data: 2\r") == []
    assert sp.feed(b"\r") == [b"data: 2"]
    assert sp.feed(b"data: 3\r") == []  # a CRLF split across chunks counts once
    assert sp.feed(b"\n\r\n") == [b"data: 3"]
    assert sp.feed(b"data: 4\n\ndata: 5") == [b"data: 4"]
    assert sp.close() == [b"data: 5"] and sp.close() == []


class _Timed:
    """A model server that streams CR-only SSE events and records when it sent each one."""

    def __init__(self, chunks: list[tuple[float, bytes]]) -> None:
        self.chunks = chunks
        self.sent: list[float] = []

    def app(self) -> web.Application:
        async def h(request: web.Request) -> web.StreamResponse:
            await request.read()
            resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
            await resp.prepare(request)
            for pause, data in self.chunks:
                await asyncio.sleep(pause)
                self.sent.append(time.time())
                await resp.write(data)
            await resp.write_eof()
            return resp

        a = web.Application()
        a.router.add_post("/v1/chat/completions", h)
        return a


def test_cr_only_events_are_timed_on_arrival_and_the_final_usage_counts(tmp_path: Path) -> None:
    """Review 04, V8: CR-only events 100 ms apart; the first token is recorded when its chunk
    arrives (it was recorded a chunk later), and a final usage event without its blank line is
    counted."""

    def ev(obj: dict[str, Any]) -> bytes:
        return b"data: " + json.dumps(obj).encode() + b"\r\r"

    content = {"choices": [{"delta": {"content": "x"}}]}
    # the last event finishes the generation (a stream without a finish_reason or [DONE] is
    # incomplete since review 03, V1) and has no blank line after it
    final = b"data: " + json.dumps({"choices": [{"delta": {}, "finish_reason": "stop"}],
                                    "usage": {"completion_tokens": 9}}).encode() + b"\r"  # fmt: skip

    async def go() -> None:
        srv = _Timed([(0.1, ev(content)), (0.1, ev(content)), (0.1, final)])
        c, cap, servers = await _gateway(tmp_path, srv)  # type: ignore[arg-type]
        r = await c.post("/v1/chat/completions", json={"stream": True, "messages": []},
                         headers={"X-Request-Id": "cr-1"})  # fmt: skip
        assert r.status == 200
        await r.read()
        await asyncio.sleep(0.3)
        mine = {e["phase"]: e for e in cap.events if e["id"] == "cr-1"}
        assert abs(mine["first_token"]["t"] - srv.sent[0]) < 0.03  # was about 0.1 s late
        assert mine["completed"]["output_tokens"] == 9
        await c.close()
        for s in servers:
            await s.close()

    arun(go())


def test_the_gateway_pool_does_not_cap_concurrency() -> None:
    """Review 04: aiohttp's default pool (100 connections) was smaller than the bulkheads allow
    (max_concurrency up to 4,096), so requests could queue invisibly inside the measured TTFT."""
    from sit.ops.gateway import Gateway, GatewayConfig

    async def go() -> None:
        gw = Gateway(GatewayConfig({"stable": "http://127.0.0.1:9"}, {"stable": 1},
                                   health_interval_s=0))  # fmt: skip
        app = web.Application()
        await gw._startup(app)
        assert gw.session is not None and gw.session.connector is not None
        assert gw.session.connector.limit == 0
        await gw._cleanup(app)

    arun(go())
