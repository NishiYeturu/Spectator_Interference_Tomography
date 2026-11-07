"""A stand-in inference server that does real CPU work, for tests, demos and drills without a model.

    sit fake-engine --listen 0.0.0.0:8080 --prefill-ms 20 --decode-ms 8 --slots 2

It answers the OpenAI-compatible ``POST /v1/completions`` (streamed or not) like an inference
server: a prefill step, then one token at a time. **It is not a model** and its latencies measure
nothing about LLM serving. What it does have is *real* contention behaviour: each step hashes
memory for a fixed amount of work, calibrated at start-up to take the configured milliseconds on
an idle core, in a pool of ``slots`` threads. On a busy machine the same work takes longer, so
co-located load, CPU limits and too much concurrency slow it down the way they slow a real server,
and mitigation (shedding load, removing a noisy neighbour, scaling out) has a real effect.

Faults for drills (``PUT /admin/faults``, or ``--fault-*`` flags for a deliberately bad canary):
``slowdown`` multiplies the work, ``error_rate`` fails requests with HTTP 500 before streaming,
``stall_s`` sleeps before the first token, ``midstream_error_rate`` breaks streams half-way.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import random
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from aiohttp import web
from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, generate_latest

__all__ = ["FakeEngine", "main"]

log = logging.getLogger("sit.ops.fakeengine")
_BLOCK = bytes(range(256)) * 256  # 64 KiB: hashlib releases the GIL for inputs this large


def _work(iterations: int) -> None:
    h = hashlib.sha256()
    for _ in range(iterations):
        h.update(_BLOCK)


def calibrate(target_ms: float = 50.0) -> float:
    """Hash iterations per millisecond on this machine, now (median of five measurements)."""
    rates = []
    n = 64
    for _ in range(5):
        t0 = time.perf_counter()
        _work(n)
        dt = (time.perf_counter() - t0) * 1000
        rates.append(n / max(dt, 1e-6))
        n = max(16, int(rates[-1] * target_ms / 5))
    rates.sort()
    return rates[len(rates) // 2]


class FakeEngine:
    def __init__(self, prefill_ms: float = 20.0, prefill_ms_per_char: float = 0.02,
                 decode_ms: float = 8.0, slots: int = 2, max_tokens_cap: int = 512,
                 faults: dict[str, float] | None = None, admin_token_file: str | None = None,
                 model: str = "fake", iters_per_ms: float | None = None, seed: int | None = None) -> None:  # fmt: skip
        self.prefill_ms, self.prefill_ms_per_char = prefill_ms, prefill_ms_per_char
        self.decode_ms = decode_ms
        self.pool = ThreadPoolExecutor(max_workers=slots, thread_name_prefix="fake-engine")
        self.slots = asyncio.Semaphore(slots)
        self.n_slots = slots
        self.max_tokens_cap = max_tokens_cap
        self.faults = {"slowdown": 1.0, "error_rate": 0.0, "stall_s": 0.0,
                       "midstream_error_rate": 0.0, **(faults or {})}  # fmt: skip
        self.model = model
        self.iters_per_ms = iters_per_ms or calibrate()
        self.rng = random.Random(seed)
        self._admin = (Path(admin_token_file).read_text().strip().encode()
                       if admin_token_file else None)  # fmt: skip
        r = self.registry = CollectorRegistry()
        self.m_req = Counter("fake_engine_requests", "Requests by result", ["result"], registry=r)
        self.m_running = Gauge("fake_engine_running", "Requests holding a slot", registry=r)
        self.m_waiting = Gauge("fake_engine_waiting", "Requests waiting for a slot", registry=r)
        self.m_step = Histogram("fake_engine_step_seconds", "Wall time of one compute step",
                                ["step"], registry=r,
                                buckets=(0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5,
                                         1, 2.5))  # fmt: skip
        self.running = self.waiting = 0

    async def _compute(self, ms: float, step: str) -> None:
        iters = max(1, int(ms * self.faults["slowdown"] * self.iters_per_ms))
        t0 = time.perf_counter()
        await asyncio.get_running_loop().run_in_executor(self.pool, _work, iters)
        self.m_step.labels(step).observe(time.perf_counter() - t0)

    async def h_complete(self, request: web.Request) -> web.StreamResponse:
        try:
            body = await request.json()
            prompt = body.get("prompt") or json.dumps(body.get("messages", ""))
            max_tokens = int(body.get("max_tokens", 16))
            stream = bool(body.get("stream", False))
        except (json.JSONDecodeError, ValueError, TypeError, AttributeError):
            self.m_req.labels("bad_request").inc()
            return web.json_response({"error": "invalid request"}, status=400)
        if not 1 <= max_tokens <= self.max_tokens_cap:
            self.m_req.labels("bad_request").inc()
            return web.json_response({"error": f"max_tokens must be 1..{self.max_tokens_cap}"},
                                     status=400)  # fmt: skip
        if self.rng.random() < self.faults["error_rate"]:
            self.m_req.labels("injected_error").inc()
            return web.json_response({"error": "injected server error"}, status=500)
        self.waiting += 1
        self.m_waiting.set(self.waiting)
        async with self.slots:
            self.waiting -= 1
            self.running += 1
            self.m_waiting.set(self.waiting)
            self.m_running.set(self.running)
            try:
                return await self._serve(request, str(prompt), max_tokens, stream)
            finally:
                self.running -= 1
                self.m_running.set(self.running)

    async def _serve(self, request: web.Request, prompt: str, max_tokens: int,
                     stream: bool) -> web.StreamResponse:  # fmt: skip
        if self.faults["stall_s"] > 0:
            await asyncio.sleep(self.faults["stall_s"])
        await self._compute(self.prefill_ms + self.prefill_ms_per_char * len(prompt), "prefill")
        rid = f"cmpl-{self.rng.getrandbits(48):012x}"
        if not stream:
            for _ in range(max_tokens):
                await self._compute(self.decode_ms, "decode")
            self.m_req.labels("ok").inc()
            return web.json_response({"id": rid, "object": "text_completion", "model": self.model,
                                      "choices": [{"index": 0, "text": "x" * max_tokens,
                                                   "finish_reason": "length"}],
                                      "usage": {"prompt_tokens": len(prompt) // 4,
                                                "completion_tokens": max_tokens}})  # fmt: skip
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(request)
        break_at = (max_tokens // 2 if self.rng.random() < self.faults["midstream_error_rate"]
                    else None)  # fmt: skip
        for i in range(max_tokens):
            if i == break_at:
                self.m_req.labels("injected_midstream_error").inc()
                request.transport.close() if request.transport else None
                return resp
            if i > 0:
                await self._compute(self.decode_ms, "decode")
            chunk = {"id": rid, "object": "text_completion", "model": self.model,
                     "choices": [{"index": 0, "text": "x", "finish_reason": None}]}  # fmt: skip
            await resp.write(f"data: {json.dumps(chunk)}\n\n".encode())
        final = {"id": rid, "object": "text_completion", "model": self.model,
                 "choices": [{"index": 0, "text": "", "finish_reason": "length"}],
                 "usage": {"prompt_tokens": len(prompt) // 4, "completion_tokens": max_tokens}}  # fmt: skip
        await resp.write(f"data: {json.dumps(final)}\n\ndata: [DONE]\n\n".encode())
        await resp.write_eof()
        self.m_req.labels("ok").inc()
        return resp

    async def h_faults(self, request: web.Request) -> web.Response:
        if request.method == "PUT":
            got = request.headers.get("Authorization", "")
            if self._admin is None or not (got.startswith("Bearer ") and hmac.compare_digest(
                    got[7:].strip().encode(), self._admin)):  # fmt: skip
                return web.json_response({"error": "unauthorized"}, status=401)
            body = await request.json()
            for k, v in body.items():
                if k not in self.faults or not isinstance(v, (int, float)) or v < 0:
                    return web.json_response({"error": f"bad fault {k!r}"}, status=400)
            self.faults.update({k: float(v) for k, v in body.items()})
            log.info("faults set: %s", self.faults)
        return web.json_response(self.faults)

    async def h_metrics(self, request: web.Request) -> web.Response:
        return web.Response(body=generate_latest(self.registry),
                            headers={"Content-Type": "text/plain; version=0.0.4; charset=utf-8"})  # fmt: skip

    async def h_health(self, request: web.Request) -> web.Response:
        return web.json_response({"ok": True, "iters_per_ms": round(self.iters_per_ms, 2)})

    async def h_models(self, request: web.Request) -> web.Response:
        return web.json_response({"object": "list", "data": [{"id": self.model}]})

    def app(self) -> web.Application:
        a = web.Application()
        a.add_routes([
            web.post("/v1/completions", self.h_complete),
            web.get("/v1/models", self.h_models),
            web.get("/admin/faults", self.h_faults),
            web.put("/admin/faults", self.h_faults),
            web.get("/metrics", self.h_metrics),
            web.get("/health", self.h_health),
            web.get("/healthz", self.h_health),
        ])  # fmt: skip
        return a


def main(listen: str, **kw: Any) -> int:
    from sit.ops.service import setup_logging

    setup_logging(kw.pop("log_level", "INFO"))
    eng = FakeEngine(**kw)
    log.info("calibrated: %.1f hash iterations per ms", eng.iters_per_ms)
    host, _, port = listen.rpartition(":")
    web.run_app(eng.app(), host=host or "0.0.0.0", port=int(port), access_log=None, print=None)  # nosec B104
    return 0
