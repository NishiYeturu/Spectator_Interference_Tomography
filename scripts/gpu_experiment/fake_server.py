"""A CPU-only stand-in for an OpenAI-compatible streaming completion server (harness dry runs).

    python scripts/gpu_experiment/fake_server.py --port 8000 [--prefill-ms-per-token 0.05]

It is **not** a serving engine and its latencies are not measurements of anything: it exists so
that the GPU harness (load generator, run driver, telemetry, output schema) can be exercised end
to end on a machine without a GPU, in tests and before renting one. ``POST /v1/completions``
with ``stream: true`` sleeps ``base + prefill * n_in`` milliseconds, then streams ``max_tokens``
chunks ``itl`` milliseconds apart and a final usage chunk. ``GET /health`` returns 200 and
``GET /metrics`` exposes ``fake:num_requests_running`` and ``fake:num_requests_waiting`` in the
Prometheus text format, like the real engines' queue gauges. ``--max-concurrency`` emulates a
batch limit: excess requests wait (and count as waiting) until a slot frees.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time


class FakeEngine:
    def __init__(self, base_ms: float, prefill_ms: float, itl_ms: float, max_conc: int) -> None:
        self.base_ms, self.prefill_ms, self.itl_ms = base_ms, prefill_ms, itl_ms
        self.slots = asyncio.Semaphore(max_conc)
        self.running = 0
        self.waiting = 0

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            head = await reader.readuntil(b"\r\n\r\n")
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError):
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
        elif method == "GET" and path == "/metrics":
            text = (
                f"fake:num_requests_running {self.running}\n"
                f"fake:num_requests_waiting {self.waiting}\n"
            ).encode()
            await self._reply(writer, 200, text, "text/plain")
        elif method == "POST" and path == "/v1/completions":
            await self._complete(writer, json.loads(body or b"{}"))
        else:
            await self._reply(writer, 404, b"not found", "text/plain")

    async def _reply(self, w: asyncio.StreamWriter, code: int, body: bytes, ctype: str) -> None:
        w.write(
            f"HTTP/1.1 {code} OK\r\nContent-Type: {ctype}\r\nContent-Length: {len(body)}\r\n"
            "Connection: close\r\n\r\n".encode()
            + body
        )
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
                await asyncio.sleep((self.base_ms + self.prefill_ms * n_in) / 1000.0)
                for i in range(n_out):
                    if i:
                        await asyncio.sleep(self.itl_ms / 1000.0)
                    chunk = {"choices": [{"index": 0, "text": " x"}], "created": int(time.time())}
                    w.write(f"data: {json.dumps(chunk)}\n\n".encode())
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
    a = ap.parse_args()
    eng = FakeEngine(a.base_ms, a.prefill_ms_per_token, a.itl_ms, a.max_concurrency)
    asyncio.run(serve(a.port, eng))


if __name__ == "__main__":
    main()
