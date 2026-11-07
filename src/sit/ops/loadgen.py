"""Open-loop load generator with client-side ground truth.

    sit loadgen --target http://gateway:8000 --rate 2 --duration 600 --out client.csv

Requests arrive as a Poisson process (open loop: the generator does not wait for responses, so a
slow server faces a growing backlog, as with real users). ``--schedule 0:2,300:6,600:2`` changes
the rate at the given offsets (seconds). Every request is recorded from the client's side —
send time, first streamed token, end, HTTP status, outcome and tokens — which is the ground truth
the experiments compare the monitor against (the monitor itself only sees what the gateway saw).
``--max-outstanding`` bounds open requests; arrivals beyond it are counted as ``not_sent`` (the
generator's own overload), never silently skipped. ``--no-keepalive`` opens a new connection for
every request (for measurements through a proxy that hides the server's closing of idle
connections, such as ``kubectl port-forward``).
"""

from __future__ import annotations

import asyncio
import csv
import json
import math
import random
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

__all__ = ["main", "parse_schedule", "run_load"]


@dataclass
class Result:
    rid: str
    t_send: float
    t_first: float | None = None
    t_end: float | None = None
    status: int = 0
    outcome: str = "pending"
    tokens: int = 0
    error: str = ""


#: Short, ordinary prompts (a degenerate prompt such as "yyyy..." makes a small model stop at once,
#: which says nothing about serving; found in the first live run).
PROMPTS = (
    "Explain in two sentences why the sky is blue.",
    "Write a short poem about a lighthouse in winter.",
    "List three tips for writing clear technical documentation.",
    "Summarize the plot of a heist movie in one paragraph.",
    "What are the main differences between a list and a tuple in Python?",
    "Describe a sunrise over the mountains for a travel brochure.",
    "Give a recipe idea that uses rice, beans and peppers.",
    "Why do programmers use version control? Answer briefly.",
    "Write a friendly reminder email about a team meeting on Friday.",
    "Explain what a hash table is to a beginner.",
    "Suggest names for a small coffee shop near a library.",
    "What should someone pack for a three-day hiking trip?",
)


def prompt_of(rng: random.Random, chars: int) -> str:
    """A prompt of about ``chars`` characters: ordinary instructions, repeated as context."""
    text = rng.choice(PROMPTS)
    while len(text) < chars:
        text = rng.choice(PROMPTS) + " " + text
    return text[-max(1, chars) :]


def parse_schedule(text: str | None, rate: float) -> list[tuple[float, float]]:
    if not text:
        return [(0.0, rate)]
    out = []
    for part in text.split(","):
        at, r = part.split(":")
        out.append((float(at), float(r)))
    out.sort()
    if out[0][0] > 0:
        out.insert(0, (0.0, rate))
    return out


def _rate_at(schedule: list[tuple[float, float]], t: float) -> float:
    r = schedule[0][1]
    for at, rr in schedule:
        if t >= at:
            r = rr
    return r


async def _one(session: Any, url: str, body: dict[str, Any], res: Result,
               timeout_s: float) -> None:  # fmt: skip
    import aiohttp

    from sit.ops.gateway import _sse_scan

    try:
        async with session.post(url, json=body, headers={"X-Request-Id": res.rid},
                                timeout=aiohttp.ClientTimeout(total=timeout_s)) as r:  # fmt: skip
            res.status = r.status
            if r.status != 200:
                await r.read()
                res.t_end = time.time()
                res.outcome = {429: "rejected", 504: "timeout"}.get(
                    r.status, "client_error" if r.status < 500 else "error"
                )
                return
            buf = b""
            finished, sse_error = False, None
            async for chunk in r.content.iter_any():
                buf += chunk
                while b"\n\n" in buf:
                    evt, buf = buf.split(b"\n\n", 1)
                    _, _, fin, err = _sse_scan(evt)
                    finished, sse_error = finished or fin, sse_error or err
                    if b'"text": "x"' in evt or b'"text":"x"' in evt or _content(evt):
                        res.tokens += 1
                        if res.t_first is None:
                            res.t_first = time.time()
            if buf.strip():  # a last event without its blank line
                _, _, fin, err = _sse_scan(buf)
                finished, sse_error = finished or fin, sse_error or err
            res.t_end = time.time()
            # a 200 is not a success by itself: the stream must finish and carry no error event
            # (review 03, M1: the ground truth counted every 200 that ended as ok)
            if sse_error is not None:
                res.outcome, res.error = "error", "sse_error"
            elif not finished:
                res.outcome, res.error = "error", "incomplete_stream"
            else:
                res.outcome = "ok"
    except asyncio.TimeoutError:  # aiohttp's timeouts; not the builtin TimeoutError on 3.10
        res.t_end, res.outcome = time.time(), "timeout"
    except Exception as e:
        res.t_end, res.outcome, res.error = time.time(), "error", type(e).__name__


def _content(evt: bytes) -> bool:
    for line in evt.split(b"\n"):
        if line.startswith(b"data:") and line[5:].strip() not in (b"", b"[DONE]"):
            try:
                ch = (json.loads(line[5:]).get("choices") or [{}])[0]
                if ch.get("text") or (ch.get("delta") or {}).get("content"):
                    return True
            except (json.JSONDecodeError, AttributeError, TypeError, IndexError):
                continue
    return False


async def run_load(target: str, duration_s: float, schedule: list[tuple[float, float]],
                   max_tokens: int = 32, prompt_chars: int = 200, seed: int = 1,
                   max_outstanding: int = 256, timeout_s: float = 150.0,
                   path: str = "/v1/completions", ignore_eos: bool = False,
                   keepalive: bool = True) -> tuple[list[Result], int]:  # fmt: skip
    import aiohttp

    rng = random.Random(seed)
    url = target.rstrip("/") + path
    results: list[Result] = []
    not_sent = 0
    tasks: set[asyncio.Task[None]] = set()
    # keepalive=False opens a connection per request: through `kubectl port-forward`, reused
    # keep-alive connections that the server had closed failed as ServerDisconnectedError with no
    # response (the first inference-knee run, OPERATING_RECORD 14:15-14:22)
    conn = aiohttp.TCPConnector(limit=max_outstanding, force_close=not keepalive)
    async with aiohttp.ClientSession(connector=conn) as session:
        t0 = time.time()
        t_next = 0.0
        while True:
            rate = _rate_at(schedule, t_next)
            t_next += rng.expovariate(rate) if rate > 0 else 1.0
            if t_next >= duration_s:
                break
            delay = t0 + t_next - time.time()
            if delay > 0:
                await asyncio.sleep(delay)
            if rate <= 0:
                continue
            if len(tasks) >= max_outstanding:
                not_sent += 1
                continue
            res = Result(rid=uuid.uuid4().hex, t_send=time.time())
            body: dict[str, Any] = {"prompt": prompt_of(rng, prompt_chars),
                                    "max_tokens": max_tokens, "stream": True}  # fmt: skip
            if ignore_eos:
                # about a third of the plain completions ended at once with no token, so they had
                # no time to first token and most windows had too few TTFT samples to judge
                body["ignore_eos"] = True
            results.append(res)
            task = asyncio.get_running_loop().create_task(_one(session, url, body, res, timeout_s))
            tasks.add(task)
            task.add_done_callback(tasks.discard)
        if tasks:
            await asyncio.wait(tasks, timeout=timeout_s + 5)
    return results, not_sent


def summarize(results: list[Result], not_sent: int) -> dict[str, Any]:
    out: dict[str, Any] = {"requests": len(results), "not_sent": not_sent, "outcomes": {}}
    for r in results:
        out["outcomes"][r.outcome] = out["outcomes"].get(r.outcome, 0) + 1
    ttft = sorted(r.t_first - r.t_send for r in results if r.t_first is not None)
    e2e = sorted(r.t_end - r.t_send for r in results if r.outcome == "ok" and r.t_end)

    def q(xs: list[float], p: float) -> float | None:
        return xs[min(len(xs) - 1, math.ceil(p * len(xs)) - 1)] if xs else None

    out["ttft_s"] = {f"p{int(p * 100)}": q(ttft, p) for p in (0.5, 0.9, 0.95, 0.99)}
    out["e2e_s"] = {f"p{int(p * 100)}": q(e2e, p) for p in (0.5, 0.9, 0.95, 0.99)}
    return out


def write_csv(results: list[Result], path: str | Path) -> None:
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["id", "t_send", "t_first", "t_end", "status", "outcome", "tokens", "error"])
        for r in results:
            w.writerow([r.rid, f"{r.t_send:.6f}", "" if r.t_first is None else f"{r.t_first:.6f}",
                        "" if r.t_end is None else f"{r.t_end:.6f}", r.status, r.outcome,
                        r.tokens, r.error])  # fmt: skip


def main(target: str, rate: float, duration: float, out: str | None, schedule: str | None,
         **kw: Any) -> int:  # fmt: skip
    results, not_sent = asyncio.run(
        run_load(target, duration, parse_schedule(schedule, rate), **kw)
    )
    if out:
        write_csv(results, out)
    print(json.dumps(summarize(results, not_sent), indent=2))
    return 0
