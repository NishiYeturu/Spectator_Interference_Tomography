"""A CPU-only stand-in for an OpenAI-compatible streaming completion server (harness dry runs).

    python scripts/gpu_experiment/fake_server.py --port 8000 [--prefill-ms-per-token 0.05]

It is **not** a serving engine and its latencies are not measurements of anything: it exists so
that the GPU harness (load generator, run driver, telemetry, campaign index, analysis) can be
exercised end to end on a machine without a GPU, in tests and before renting one.

- ``POST /v1/completions`` with ``stream: true`` waits ``(base + prefill * n_in)`` milliseconds,
  then streams ``max_tokens`` tokens ``itl`` milliseconds apart, ``--tokens-per-chunk`` tokens per
  event, then a usage event and ``[DONE]``. ``--empty-first-chunk`` sends one event with empty text
  first, as some engines do. A request for a model other than ``--served-model`` gets HTTP 404.
- ``GET /v1/models`` lists ``--served-model``; ``GET /health`` returns 200; ``GET /metrics``
  exposes ``fake:num_requests_running`` and ``fake:num_requests_waiting`` in the Prometheus text
  format (404 with ``--no-metrics``, to test a missing telemetry endpoint).
- ``--max-concurrency`` emulates a batch limit: excess requests wait (and count as waiting).
- ``POST /admin/slowdown`` with ``{"t0": wall, "episodes": [...], "max_factor": f}`` installs a
  schedule of simulated interference: during an episode of level L in [0, 1] (the CPU
  interferer's ramp and plateau shape) every wait is multiplied by ``1 + f * L``. Only dry runs
  use it; it stands in for contention so the detection pipeline sees breaches.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import time
from typing import Any


def level(ep: dict[str, float], rel: float) -> float:
    """The CPU interferer's episode shape (``scripts/cpu_testbed/interferer.py``)."""
    start, ramp, plateau, peak = ep["start_s"], ep["ramp_s"], ep["plateau_s"], ep["intensity"]
    if rel < start or rel >= start + 2 * ramp + plateau:
        return 0.0
    x = rel - start
    if ramp > 0 and x < ramp:
        return peak * x / ramp
    if x < ramp + plateau:
        return peak
    return peak * (1.0 - (x - ramp - plateau) / ramp)


class FakeEngine:
    def __init__(self, a: argparse.Namespace) -> None:
        self.base_ms, self.prefill_ms, self.itl_ms = a.base_ms, a.prefill_ms_per_token, a.itl_ms
        self.slots = asyncio.Semaphore(a.max_concurrency)
        self.model = a.served_model
        self.metrics = not a.no_metrics
        self.empty_first = a.empty_first_chunk
        self.per_chunk = max(1, a.tokens_per_chunk)
        self.running = 0
        self.waiting = 0
        self.slowdown: dict[str, Any] = {"t0": 0.0, "episodes": [], "max_factor": 0.0}

    def factor(self) -> float:
        rel = time.time() - float(self.slowdown["t0"])
        lv = max((level(e, rel) for e in self.slowdown["episodes"]), default=0.0)
        return 1.0 + float(self.slowdown["max_factor"]) * lv

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            head = await reader.readuntil(b"\r\n\r\n")
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, ConnectionError):
            writer.close()
            return
        lines = head.decode("latin-1").split("\r\n")
        method, path, _ = lines[0].split(" ", 2)
        headers = {
            k.lower(): v.strip() for k, v in (h.split(":", 1) for h in lines[1:] if ":" in h)
        }
        body = b""
        if "content-length" in headers:
            body = await reader.readexactly(int(headers["content-length"]))
        if method == "GET" and path == "/health":
            await self._reply(writer, 200, b"ok", "text/plain")
        elif method == "GET" and path == "/metrics" and self.metrics:
            text = (
                f"fake:num_requests_running {self.running}\n"
                f"fake:num_requests_waiting {self.waiting}\n"
            ).encode()
            await self._reply(writer, 200, text, "text/plain")
        elif method == "GET" and path == "/v1/models":
            data = {"object": "list", "data": [{"id": self.model, "object": "model"}]}
            await self._reply(writer, 200, json.dumps(data).encode(), "application/json")
        elif method == "POST" and path == "/admin/slowdown":
            self.slowdown = json.loads(body or b"{}")
            await self._reply(writer, 200, b"ok", "text/plain")
        elif method == "POST" and path == "/v1/completions":
            req = json.loads(body or b"{}")
            if req.get("model") != self.model:
                msg = json.dumps({"error": f"model {req.get('model')!r} is not served"})
                await self._reply(writer, 404, msg.encode(), "application/json")
            else:
                await self._complete(writer, req)
        else:
            await self._reply(writer, 404, b"not found", "text/plain")

    async def _reply(self, w: asyncio.StreamWriter, code: int, body: bytes, ctype: str) -> None:
        w.write(
            f"HTTP/1.1 {code} X\r\nContent-Type: {ctype}\r\nContent-Length: {len(body)}\r\n"
            "Connection: close\r\n\r\n".encode()
            + body
        )
        with contextlib.suppress(ConnectionError):
            await w.drain()
        w.close()

    async def _complete(self, w: asyncio.StreamWriter, req: dict) -> None:
        prompt = req.get("prompt", [])
        n_in = len(prompt) if isinstance(prompt, list) else len(str(prompt).split())
        n_out = int(req.get("max_tokens", 16))
        self.waiting += 1
        async with self.slots:
            self.waiting -= 1
            self.running += 1
            try:
                w.write(
                    b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n"
                    b"Cache-Control: no-cache\r\nConnection: close\r\n\r\n"
                )
                await asyncio.sleep(self.factor() * (self.base_ms + self.prefill_ms * n_in) / 1e3)
                if self.empty_first:
                    ev = {"choices": [{"index": 0, "text": "", "finish_reason": None}]}
                    w.write(f"data: {json.dumps(ev)}\n\n".encode())
                sent = 0
                while sent < n_out:
                    k = min(self.per_chunk, n_out - sent)
                    if sent:
                        await asyncio.sleep(self.factor() * k * self.itl_ms / 1e3)
                    sent += k
                    done = "length" if sent == n_out else None
                    ev = {"choices": [{"index": 0, "text": " x" * k, "finish_reason": done}]}
                    if req.get("logprobs") is not None:  # one entry per token, as engines send
                        ev["choices"][0]["logprobs"] = {"tokens": [" x"] * k,
                                                        "token_logprobs": [-0.5] * k}  # fmt: skip
                    w.write(f"data: {json.dumps(ev)}\n\n".encode())
                    await w.drain()
                usage = {
                    "choices": [],
                    "usage": {"prompt_tokens": n_in, "completion_tokens": n_out},
                }
                w.write(f"data: {json.dumps(usage)}\n\ndata: [DONE]\n\n".encode())
                await w.drain()
            except ConnectionError:
                pass
            finally:
                self.running -= 1
                w.close()


async def serve(port: int, engine: FakeEngine) -> None:
    server = await asyncio.start_server(engine.handle, "127.0.0.1", port, limit=1 << 24)
    async with server:
        await server.serve_forever()


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--base-ms", type=float, default=20.0)
    ap.add_argument("--prefill-ms-per-token", type=float, default=0.05)
    ap.add_argument("--itl-ms", type=float, default=10.0)
    ap.add_argument("--max-concurrency", type=int, default=64)
    ap.add_argument("--served-model", default="fake")
    ap.add_argument("--no-metrics", action="store_true")
    ap.add_argument("--empty-first-chunk", action="store_true")
    ap.add_argument("--tokens-per-chunk", type=int, default=1)
    a = ap.parse_args()
    asyncio.run(serve(a.port, FakeEngine(a)))


if __name__ == "__main__":
    main()
