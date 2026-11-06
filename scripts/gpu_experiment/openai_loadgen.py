"""Open-loop load generator for OpenAI-compatible streaming completion servers (vLLM, SGLang, fake).

Same request plan as ``scripts/cpu_testbed/loadgen.py``, so the analysis code runs unchanged on GPU
results: prompts are token-id lists (``/v1/completions`` accepts them), generation ignores
end-of-sequence and is capped at the planned number of tokens, and requests are sent at their
planned times whether or not earlier ones have finished.

Measurement boundaries. Every time is taken in this client process, so all of them include the
network path and the client's own scheduling (client-observed, never server-internal):

==================  =======================================================================
``t_sched``         planned send time, ``t0 + t_offset``
``t_send``          just before the request is handed to the HTTP client
``t_headers``       response status line and headers received (first measurable response byte)
``t_first_chunk``   first ``data:`` event with a ``choices`` entry, even if its text is empty
``t_first``         first event whose text is non-empty: the first generated token (TTFT)
``t_last``          last event with non-empty text
``t_done``          the stream ended, failed, timed out or was cancelled
==================  =======================================================================

Durations come from the monotonic clock (``time.perf_counter``); timestamps are reported on a
wall-clock timeline anchored once per process (``wall0 + (perf - perf0)``), so a clock step during a
run cannot change a latency while the timestamps still line up with the other logs.

Token counts and per-token times. ``n_out`` is the server's ``usage.completion_tokens`` (asked for
with ``stream_options.include_usage``); without usage it is left empty and ``n_out_source`` says so,
rather than guessing from the number of events. Engines may put several tokens in one event, so
gaps between text events are reported as ``chunk_gap_*`` and are not inter-token latencies; with
``--logprobs`` each event's token count is read from its ``logprobs.tokens`` and
``max_tokens_per_event`` tells whether chunk gaps are token gaps (value 1). ``tpot_ms`` is
``(t_last - t_first) / (n_out - 1)`` with the server's count.

Status: ``ok`` (a finish reason or ``[DONE]`` arrived), ``http_<code>``, ``timeout``,
``cancelled`` (in flight when the generator was stopped), ``not_sent`` (planned but never sent
because the generator was stopped), ``truncated`` (the stream ended without a finish),
``malformed`` (a data event that is not a JSON object), or ``error_<ExceptionName>``.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import math
import signal
import sys
import time
from pathlib import Path
from typing import Any

import httpx
import numpy as np

FIELDS = [
    "rid", "t_sched", "t_send", "t_headers", "t_first_chunk", "t_first", "t_last", "t_done",
    "sched_delay_ms", "ttft_ms", "e2e_ms", "tpot_ms", "n_in", "n_out_req", "n_out",
    "n_out_source", "n_text_events", "n_empty_events", "max_tokens_per_event",
    "chunk_gap_p50_ms", "chunk_gap_p95_ms", "chunk_gap_max_ms", "finish_reason", "status",
    "prompt_ms", "predicted_ms",
]  # fmt: skip
NAN = float("nan")


class Clock:
    """Monotonic durations on a wall-clock timeline anchored once (see the module docstring)."""

    def __init__(self) -> None:
        self.wall0 = time.time()
        self.mono0 = time.perf_counter()

    def now(self) -> float:
        return self.wall0 + (time.perf_counter() - self.mono0)


def request_body(model: str, ids: list[int], n_out: int, logprobs: bool = False) -> dict[str, Any]:
    body: dict[str, Any] = {
        "model": model,
        "prompt": ids,
        "max_tokens": n_out,
        "min_tokens": n_out,
        "ignore_eos": True,
        "temperature": 0.0,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    if logprobs:
        body["logprobs"] = 1
    return body


def _new(t_send: float) -> dict[str, Any]:
    return {
        "t_send": t_send, "t_headers": NAN, "t_first_chunk": NAN, "t_first": NAN, "t_last": NAN,
        "t_done": NAN, "n_out": None, "n_text_events": 0, "n_empty_events": 0,
        "max_tokens_per_event": None, "finish_reason": "", "status": "ok", "_gaps": [],
        "_finished": False,
    }  # fmt: skip


async def _stream(client: httpx.AsyncClient, url: str, body: dict, m: dict, clock: Clock) -> None:
    async with client.stream("POST", url, json=body) as resp:
        m["t_headers"] = clock.now()
        if resp.status_code != 200:
            m["status"] = f"http_{resp.status_code}"
            await resp.aread()
            return
        async for line in resp.aiter_lines():
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                m["_finished"] = True
                return
            try:
                ev = json.loads(payload)
            except json.JSONDecodeError:
                m["status"] = "malformed"
                return
            if not isinstance(ev, dict):
                m["status"] = "malformed"
                return
            now = clock.now()
            usage = ev.get("usage")
            if isinstance(usage, dict) and usage.get("completion_tokens") is not None:
                m["n_out"] = int(usage["completion_tokens"])
            choices = ev.get("choices") or []
            if not choices:
                continue  # a usage-only event carries no token
            c0 = choices[0]
            if math.isnan(m["t_first_chunk"]):
                m["t_first_chunk"] = now
            lp = c0.get("logprobs")
            if isinstance(lp, dict) and isinstance(lp.get("tokens"), list):
                k = len(lp["tokens"])
                m["max_tokens_per_event"] = max(m["max_tokens_per_event"] or 0, k)
            if c0.get("text"):
                if math.isnan(m["t_first"]):
                    m["t_first"] = now
                else:
                    m["_gaps"].append(now - m["t_last"])
                m["t_last"] = now
                m["n_text_events"] += 1
            else:
                m["n_empty_events"] += 1
            if c0.get("finish_reason"):
                m["finish_reason"] = str(c0["finish_reason"])
                m["_finished"] = True
    if m["status"] == "ok" and not m["_finished"]:
        m["status"] = "truncated"


async def measure(
    client: httpx.AsyncClient, url: str, body: dict, timeout_s: float, clock: Clock
) -> dict[str, Any]:
    """One request's measurements. A cancellation is recorded (status ``cancelled``) and the
    partial measurements are returned in the exception's ``args[1]`` before it propagates."""
    m = _new(clock.now())
    try:
        # asyncio.wait_for rather than asyncio.timeout (Python 3.11+); on 3.10 a timeout raises
        # asyncio.TimeoutError, which is not yet the builtin TimeoutError.
        await asyncio.wait_for(_stream(client, url, body, m, clock), timeout_s)
    except (asyncio.TimeoutError, TimeoutError):
        m["status"] = "timeout"
    except asyncio.CancelledError:
        m["status"] = "cancelled"
        m["t_done"] = clock.now()
        raise asyncio.CancelledError("request cancelled", m) from None
    except httpx.HTTPError as exc:
        m["status"] = f"error_{type(exc).__name__}"
    m["t_done"] = clock.now()
    return m


def row(req: dict[str, Any], t0: float, n_in: int, m: dict[str, Any]) -> dict[str, Any]:
    """A ``requests.csv`` row: raw times plus the durations derived from them."""
    t_sched = t0 + float(req["t_offset"])
    gaps = np.asarray(m.get("_gaps", []), dtype=float) * 1000.0
    n_out = m.get("n_out")
    tpot = NAN
    if n_out is not None and n_out >= 2 and math.isfinite(m["t_first"]):
        tpot = (m["t_last"] - m["t_first"]) / (n_out - 1) * 1000.0
    return {
        "rid": req["rid"],
        "t_sched": t_sched,
        "t_send": m["t_send"],
        "t_headers": m["t_headers"],
        "t_first_chunk": m["t_first_chunk"],
        "t_first": m["t_first"],
        "t_last": m["t_last"],
        "t_done": m["t_done"],
        "sched_delay_ms": (m["t_send"] - t_sched) * 1000.0,
        "ttft_ms": (m["t_first"] - m["t_send"]) * 1000.0,
        "e2e_ms": (m["t_done"] - m["t_send"]) * 1000.0,
        "tpot_ms": tpot,
        "n_in": n_in,
        "n_out_req": req["n_out"],
        "n_out": "" if n_out is None else n_out,
        "n_out_source": "missing" if n_out is None else "server_usage",
        "n_text_events": m["n_text_events"],
        "n_empty_events": m["n_empty_events"],
        "max_tokens_per_event": m["max_tokens_per_event"] or "",
        "chunk_gap_p50_ms": float(np.percentile(gaps, 50)) if gaps.size else NAN,
        "chunk_gap_p95_ms": float(np.percentile(gaps, 95)) if gaps.size else NAN,
        "chunk_gap_max_ms": float(gaps.max()) if gaps.size else NAN,
        "finish_reason": m["finish_reason"],
        "status": m["status"],
        "prompt_ms": "",
        "predicted_ms": "",
    }


async def drive(
    requests: list[dict[str, Any]],
    url: str,
    model: str,
    t0: float,
    out: Path,
    seed: int,
    timeout_s: float,
    vocab_lo: int = 1000,
    vocab_hi: int = 20000,
    logprobs: bool = False,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, int]:
    """Send every planned request at its time and write one row per request to ``out``.

    If this coroutine is cancelled (SIGINT/SIGTERM in ``main``), requests in flight are recorded as
    ``cancelled`` and the ones not yet sent as ``not_sent``, so the file accounts for the whole plan.
    """

    def prompt(req: dict[str, Any]) -> list[int]:
        # Drawn when the request is sent, from its own seed: holding every prompt of a long,
        # fast run in memory as Python ints would need gigabytes (remediation finding N31).
        rng = np.random.default_rng([seed, int(req["rid"])])
        return rng.integers(vocab_lo, vocab_hi, size=int(req["n_in"])).tolist()

    clock = Clock()
    # No connection cap: a capped pool would queue requests inside the client after t_send was
    # taken, hiding overload from sched_delay_ms (remediation finding N32).
    limits = httpx.Limits(max_connections=None, max_keepalive_connections=128)
    counts = {"planned": len(requests), "sent": 0}
    async with httpx.AsyncClient(timeout=None, limits=limits, transport=transport) as client:
        with open(out, "w", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=FIELDS)
            writer.writeheader()

            written: set[int] = set()

            def emit(req: dict[str, Any], n_in: int, m: dict[str, Any]) -> None:
                writer.writerow(row(req, t0, n_in, m))
                fh.flush()
                written.add(int(req["rid"]))

            async def one(req: dict[str, Any]) -> None:
                ids = prompt(req)
                body = request_body(model, ids, int(req["n_out"]), logprobs)
                try:
                    m = await measure(client, url, body, timeout_s, clock)
                except asyncio.CancelledError as exc:
                    if len(exc.args) > 1:
                        emit(req, len(ids), exc.args[1])
                    raise
                emit(req, len(ids), m)

            tasks: list[asyncio.Task[None]] = []
            try:
                for req in requests:
                    delay = t0 + float(req["t_offset"]) - clock.now()
                    if delay > 0:
                        await asyncio.sleep(delay)
                    tasks.append(asyncio.create_task(one(req)))
                    counts["sent"] += 1
                await asyncio.gather(*tasks)
            except asyncio.CancelledError:
                for t in tasks:
                    t.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                now = clock.now()
                for i, req in enumerate(requests):
                    if int(req["rid"]) in written:
                        continue
                    m = _new(NAN)  # a task cancelled before it sent anything, or never created
                    m.update(status="cancelled" if i < counts["sent"] else "not_sent", t_done=now)
                    emit(req, int(req["n_in"]), m)
                raise
    return counts


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--requests", required=True)
    ap.add_argument("--url", default="http://127.0.0.1:8000/v1/completions")
    ap.add_argument("--model", required=True, help="model name as served")
    ap.add_argument("--t0", type=float, required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--timeout", type=float, default=120.0)
    ap.add_argument("--vocab-lo", type=int, default=1000)
    ap.add_argument("--vocab-hi", type=int, default=20000)
    ap.add_argument("--logprobs", action="store_true", help="read token boundaries per event")
    a = ap.parse_args()
    reqs = [json.loads(x) for x in Path(a.requests).read_text().splitlines() if x.strip()]

    async def run() -> int:
        task = asyncio.ensure_future(
            drive(reqs, a.url, a.model, a.t0, Path(a.out), a.seed, a.timeout, a.vocab_lo,
                  a.vocab_hi, a.logprobs)
        )  # fmt: skip
        loop = asyncio.get_running_loop()
        stopped: list[int] = []

        def on_signal(sig: int) -> None:
            # Only the first signal cancels: a second one would interrupt the cleanup that
            # writes a row for every planned request (remediation finding N30).
            if not stopped:
                stopped.append(sig)
                task.cancel()

        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, on_signal, int(sig))
        try:
            counts = await task
        except asyncio.CancelledError:
            print(json.dumps({"interrupted_by_signal": stopped}), file=sys.stderr)
            return 128 + (stopped[0] if stopped else int(signal.SIGTERM))
        print(json.dumps(counts))
        return 0

    sys.exit(asyncio.run(run()))


if __name__ == "__main__":
    main()
