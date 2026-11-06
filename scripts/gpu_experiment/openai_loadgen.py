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
run cannot change a latency. It does move the other logs: the interferers, the host monitor and the
engine-gauge scraper stamp the wall clock at each event, so after a step of S seconds their events
sit S seconds off the request times (review C, finding 18). The generator therefore records the
wall and monotonic clocks at its start and end (``--meta``), and ``run_cell.py`` flags a run whose
wall clock moved more than 0.5 s against the monotonic one, and fails it on two hosts.

Open files. Every request in flight holds one connection (no pool cap, see ``drive``), so the
generator raises its open-file soft limit to the hard limit at start, and refuses to start, exit
code 4, when the plan could need more: the most requests sent within one client timeout, plus the
idle keep-alive pool and some headroom. A request that still cannot open a connection because the
client ran out of file descriptors is recorded as ``client_fd_limit`` and fails the run (exit code
5): it is the client's fault, not a server error (review C, finding 2).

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
``malformed`` (a data event that is not a JSON object, or whose ``choices``, ``text`` or
``usage.completion_tokens`` has the wrong type), ``client_fd_limit`` (see above), or
``error_<ExceptionName>`` (any other failure of one request; it never stops the others, and every
planned request gets a row; review C, finding 12).

``--meta PATH`` writes the generator's own record: the open-file limits, the bound on requests in
flight, the clock pairs, the counts, and why it failed if it did.
"""

from __future__ import annotations

import argparse
import asyncio
import bisect
import csv
import errno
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
FD_LIMIT_STATUS = "client_fd_limit"
KEEPALIVE = 128  #: idle connections the pool may keep open (``drive``)
FD_HEADROOM = 64  #: the process's own files: standard streams, the output, the event loop


class Clock:
    """Monotonic durations on a wall-clock timeline anchored once (see the module docstring)."""

    def __init__(self) -> None:
        self.wall0 = time.time()
        self.mono0 = time.perf_counter()

    def now(self) -> float:
        return self.wall0 + (time.perf_counter() - self.mono0)

    def record(self) -> dict[str, float]:
        """Both clocks at the anchor and now; ``step_s`` is how far the wall clock moved against
        the monotonic one in between (a clock step; review C, finding 18)."""
        wall, mono = time.time(), time.perf_counter()
        step = (wall - self.wall0) - (mono - self.mono0)
        return {"wall_start": self.wall0, "mono_start": self.mono0, "wall_end": wall,
                "mono_end": mono, "step_s": step}  # fmt: skip


def fd_exhausted(exc: BaseException) -> bool:
    """Whether ``exc``, or an exception it was raised from, says this process ran out of file
    descriptors. httpx reports it as a ConnectError a few exceptions above the OSError."""
    seen: set[int] = set()
    todo: list[BaseException | None] = [exc]
    while todo and len(seen) < 20:
        e = todo.pop()
        if e is None or id(e) in seen:
            continue
        seen.add(id(e))
        if isinstance(e, OSError) and e.errno in (errno.EMFILE, errno.ENFILE):
            return True
        if "Too many open files" in str(e):
            return True
        todo += [e.__cause__, e.__context__]
    return False


def peak_in_flight(offsets: list[float], timeout_s: float) -> int:
    """An upper bound on the requests in flight at once: no request outlives the client timeout,
    so at most the requests sent within one timeout are open together."""
    t = sorted(offsets)
    return max((i - bisect.bisect_right(t, x - timeout_s) + 1 for i, x in enumerate(t)), default=0)


def raise_fd_limit() -> dict[str, int | None]:
    """Raise the open-file soft limit to the hard limit; returns both, before and after (-1 means
    unlimited). The soft limit is often 1024 in interactive sessions (review C, finding 2)."""
    try:
        import resource
    except ImportError:  # not a POSIX system
        return {"soft_before": None, "hard": None, "soft": None}
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    rec: dict[str, int | None] = {"soft_before": soft, "hard": hard, "soft": soft}
    if soft == hard:
        return rec
    for target in (hard, 1 << 20, 1 << 16):  # some systems refuse an unlimited soft limit
        if hard != resource.RLIM_INFINITY and target > hard:
            continue
        try:
            resource.setrlimit(resource.RLIMIT_NOFILE, (target, hard))
        except (ValueError, OSError):
            continue
        rec["soft"] = resource.getrlimit(resource.RLIMIT_NOFILE)[0]
        break
    return rec


def fd_shortfall(limits: dict[str, int | None], peak: int) -> str | None:
    """Why the open-file limit is too low for ``peak`` requests in flight, or None."""
    soft = limits.get("soft")
    need = peak + KEEPALIVE + FD_HEADROOM
    if soft is None or soft < 0 or soft >= need:  # unknown (not POSIX) or unlimited
        return None
    return (f"the plan can have up to {peak} requests in flight (sends within one client timeout), "
            f"which with the keep-alive pool and headroom needs {need} open files, but the limit "
            f"is {soft} (hard {limits.get('hard')}); raise it (ulimit -n, LimitNOFILE) and "
            "re-run")  # fmt: skip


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
                n = usage["completion_tokens"]
                if isinstance(n, float) and n.is_integer():
                    n = int(n)
                if isinstance(n, bool) or not isinstance(n, int) or n < 0:
                    m["status"] = "malformed"  # a count that is not a count (review C, finding 12)
                    return
                m["n_out"] = n
            choices = ev.get("choices")
            if choices is None:
                choices = []
            if not isinstance(choices, list) or (choices and not isinstance(choices[0], dict)):
                m["status"] = "malformed"
                return
            if not choices:
                continue  # a usage-only event carries no token
            c0 = choices[0]
            if c0.get("text") is not None and not isinstance(c0.get("text"), str):
                m["status"] = "malformed"
                return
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
    except Exception as exc:  # one request's failure never stops the others (review C, 12)
        m["status"] = FD_LIMIT_STATUS if fd_exhausted(exc) else f"error_{type(exc).__name__}"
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
    clock: Clock | None = None,
) -> dict[str, int]:
    """Send every planned request at its time and write one row per request to ``out``.

    If this coroutine is cancelled (SIGINT/SIGTERM in ``main``), requests in flight are recorded as
    ``cancelled`` and the ones not yet sent as ``not_sent``, so the file accounts for the whole plan.
    A request whose task fails outside its measurement (a bug) still gets a row,
    ``error_<ExceptionName>``, after every other request has finished; ``task_errors`` counts them.
    """

    def prompt(req: dict[str, Any]) -> list[int]:
        # Drawn when the request is sent, from its own seed: holding every prompt of a long,
        # fast run in memory as Python ints would need gigabytes (remediation finding N31).
        rng = np.random.default_rng([seed, int(req["rid"])])
        return rng.integers(vocab_lo, vocab_hi, size=int(req["n_in"])).tolist()

    clock = clock or Clock()
    # No connection cap: a capped pool would queue requests inside the client after t_send was
    # taken, hiding overload from sched_delay_ms (remediation finding N32).
    limits = httpx.Limits(max_connections=None, max_keepalive_connections=128)
    counts = {"planned": len(requests), "sent": 0, "task_errors": 0, FD_LIMIT_STATUS: 0}
    async with httpx.AsyncClient(timeout=None, limits=limits, transport=transport) as client:
        with open(out, "w", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=FIELDS)
            writer.writeheader()

            written: set[int] = set()

            def emit(req: dict[str, Any], n_in: int, m: dict[str, Any]) -> None:
                writer.writerow(row(req, t0, n_in, m))
                fh.flush()
                written.add(int(req["rid"]))
                if m["status"] == FD_LIMIT_STATUS:
                    counts[FD_LIMIT_STATUS] += 1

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
                # One task's exception must not leave the others unrecorded (review C, 12).
                results = await asyncio.gather(*tasks, return_exceptions=True)
                for req, res in zip(requests, results, strict=False):
                    if isinstance(res, BaseException) and int(req["rid"]) not in written:
                        m = _new(NAN)
                        m.update(status=f"error_{type(res).__name__}", t_done=clock.now())
                        emit(req, int(req.get("n_in", 0) or 0), m)
                        counts["task_errors"] += 1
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


def outcome(counts: dict[str, int]) -> tuple[int, str | None]:
    """Exit code and failure of a run that sent its whole plan: requests that found no file
    descriptor (5) or failed inside the generator (1) fail the run; HTTP errors, timeouts and
    malformed streams are the engine's and are left to the exclusion rule."""
    if counts.get(FD_LIMIT_STATUS):
        return 5, (f"{counts[FD_LIMIT_STATUS]} requests could not open a connection: the client "
                   "ran out of file descriptors (EMFILE); raise the open-file limit and re-run")  # fmt: skip
    if counts.get("task_errors"):
        return 1, f"{counts['task_errors']} requests failed inside the generator"
    return 0, None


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
    ap.add_argument("--meta", help="write the generator's own record (JSON) here")
    a = ap.parse_args()
    clock = Clock()
    reqs = [json.loads(x) for x in Path(a.requests).read_text().splitlines() if x.strip()]
    peak = peak_in_flight([float(r["t_offset"]) for r in reqs], a.timeout)
    meta: dict[str, Any] = {"rlimit_nofile": raise_fd_limit(), "peak_in_flight_bound": peak,
                            "keepalive": KEEPALIVE, "fd_headroom": FD_HEADROOM, "failed": None}  # fmt: skip

    def finish(code: int) -> int:
        if a.meta:
            meta.update(clock=clock.record(), exit_code=code)
            Path(a.meta).write_text(json.dumps(meta, indent=1))
        return code

    shortfall = fd_shortfall(meta["rlimit_nofile"], peak)
    if shortfall:  # refuse before sending anything (review C, finding 2)
        meta["failed"] = shortfall
        print(json.dumps({"failed": shortfall}), file=sys.stderr)
        sys.exit(finish(4))

    async def run() -> int:
        task = asyncio.ensure_future(
            drive(reqs, a.url, a.model, a.t0, Path(a.out), a.seed, a.timeout, a.vocab_lo,
                  a.vocab_hi, a.logprobs, clock=clock)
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
            meta["interrupted_by_signal"] = stopped
            print(json.dumps({"interrupted_by_signal": stopped}), file=sys.stderr)
            return 128 + (stopped[0] if stopped else int(signal.SIGTERM))
        meta["counts"] = counts
        print(json.dumps(counts))
        code, meta["failed"] = outcome(counts)
        return code

    try:
        code = asyncio.run(run())
    except Exception as exc:  # recorded, then re-raised with its traceback
        meta["failed"] = f"{type(exc).__name__}: {exc}"
        finish(1)
        raise
    sys.exit(finish(code))


if __name__ == "__main__":
    main()
