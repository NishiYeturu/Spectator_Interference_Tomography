"""The gateway's lifecycle emitter over HTTP against stand-in monitors: delivery with the token,
retries with back-off after a 503 or a refused connection, batches the monitor refuses dropped
and counted, and records routed to their stream's shard (AUDIT_V3 I39: only the buffer logic
had a test, in tests/test_ops_units.py)."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from sit.ops.emitter import Emitter
from sit.ops.sharding import shard_of


async def _until(check: Callable[[], bool], timeout: float = 10.0) -> None:
    for _ in range(int(timeout / 0.02)):
        if check():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("condition not met in time")


class Monitor:
    """Answers each POST with the next status in ``answers`` (then 200), recording what came."""

    def __init__(self, answers: list[int] | None = None) -> None:
        self.answers = list(answers or [])
        self.batches: list[list[dict[str, Any]]] = []
        self.auth: list[str] = []

    async def h(self, request: web.Request) -> web.Response:
        batch = await request.json()
        self.auth.append(request.headers.get("Authorization", ""))
        code = self.answers.pop(0) if self.answers else 200
        if code != 200:
            return web.json_response({"error": "no"}, status=code, headers={"Retry-After": "0"})
        self.batches.append(batch)
        return web.json_response({"accepted": len(batch), "rejected": 1})

    async def serve(self) -> TestServer:
        app = web.Application()
        app.router.add_post("/v1/events", self.h)
        srv = TestServer(app)
        await srv.start_server()
        return srv


def _rec(k: int, stream: str = "chat/a") -> dict[str, Any]:
    return {"stream": stream, "id": f"r{k}", "phase": "arrived", "t": 1.0 + k}


def test_the_emitter_needs_a_monitor() -> None:
    with pytest.raises(ValueError, match="at least one monitor URL"):
        Emitter([])


def test_delivery_retry_after_a_503_and_a_refused_batch_dropped(tmp_path: Path) -> None:
    async def go() -> None:
        mon = Monitor(answers=[503, 200, 401])
        srv = await mon.serve()
        token = tmp_path / "token"
        token.write_text("t" * 32 + "\n")
        em = Emitter([str(srv.make_url("")).rstrip("/")], token_file=str(token), batch_size=2,
                     flush_interval_s=0.02)  # fmt: skip
        em.start()
        em.emit(_rec(0))
        em.emit(_rec(1))  # a full batch: sent at once, refused with 503, retried, delivered
        await _until(lambda: em.sent == 2)
        assert em.failures == 1 and mon.batches == [[_rec(0), _rec(1)]]
        em.emit(_rec(2))
        em.emit(_rec(3))  # 401: retrying cannot help, so the batch is dropped and counted
        await _until(lambda: em.dropped == 2)
        em.emit(_rec(4))  # less than a batch: sent at the next flush interval
        await _until(lambda: em.sent == 3)
        assert mon.batches[-1] == [_rec(4)] and em.pending() == 0
        assert em.rejected == 2  # the monitor's count of invalid records, summed over batches
        assert set(mon.auth) == {"Bearer " + "t" * 32}
        await em.stop()
        await srv.close()

    asyncio.run(go())


def test_an_unreachable_monitor_keeps_the_records_and_stop_does_not_hang() -> None:
    async def go() -> None:
        srv = await Monitor().serve()
        url = str(srv.make_url("")).rstrip("/")
        await srv.close()  # nothing listens there any more
        em = Emitter([url], batch_size=1, flush_interval_s=0.02, max_backoff_s=0.2)
        em.start()
        em.emit(_rec(0))
        await _until(lambda: em.failures >= 2)
        await asyncio.wait_for(em.stop(), 3.0)
        assert em.sent == 0 and em.pending() == 1 and em.dropped == 0

    asyncio.run(go())


def test_records_go_to_their_streams_shard() -> None:
    async def go() -> None:
        mons = [Monitor(), Monitor()]
        srvs = [await m.serve() for m in mons]
        em = Emitter([str(s.make_url("")).rstrip("/") for s in srvs], batch_size=50,
                     flush_interval_s=0.02)  # fmt: skip
        em.start()
        streams = [f"chat/s{i}" for i in range(12)]
        for k, s in enumerate(streams):
            em.emit(_rec(k, s))
        await _until(lambda: em.sent == len(streams))
        for i, m in enumerate(mons):
            got = {r["stream"] for b in m.batches for r in b}
            assert got == {s for s in streams if shard_of(s, 2) == i}
        assert all(m.batches for m in mons)  # twelve streams use both shards
        await em.stop()
        for s in srvs:
            await s.close()

    asyncio.run(go())
