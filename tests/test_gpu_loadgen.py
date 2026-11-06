"""Measurement boundaries of the GPU study's load generator (audit F05), on scripted streams.

Every stream is served by ``httpx.MockTransport``, so each fixture fixes exactly which events arrive
and when: empty and usage-only events, fragmented lines, several tokens per event, missing usage,
interruptions, timeouts, HTTP errors, malformed events, cancellation, and a wall-clock step.
"""

from __future__ import annotations

import asyncio
import csv
import json
import math
import time
from collections.abc import AsyncIterator, Callable
from pathlib import Path

import pytest

httpx = pytest.importorskip("httpx")

from scripts.gpu_experiment import openai_loadgen as lg  # noqa: E402

URL = "http://engine.test/v1/completions"


def ev(text: str | None = None, finish: str | None = None, usage: int | None = None) -> bytes:
    body: dict = {"choices": [] if text is None else [{"index": 0, "text": text,
                                                       "finish_reason": finish}]}  # fmt: skip
    if usage is not None:
        body["usage"] = {"prompt_tokens": 3, "completion_tokens": usage}
    return f"data: {json.dumps(body)}\n\n".encode()


DONE = b"data: [DONE]\n\n"


def transport(script: list[tuple[float, bytes]], status: int = 200) -> httpx.MockTransport:
    """Serve ``script``: (seconds to wait, bytes to send) pairs, in order."""

    async def body() -> AsyncIterator[bytes]:
        for wait, chunk in script:
            if wait:
                await asyncio.sleep(wait)
            yield chunk

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, headers={"content-type": "text/event-stream"}, content=body())

    return httpx.MockTransport(handler)


def measure(script: list[tuple[float, bytes]], status: int = 200, timeout: float = 5.0) -> dict:
    async def go() -> dict:
        async with httpx.AsyncClient(transport=transport(script, status)) as client:
            return await lg.measure(client, URL, {"model": "m"}, timeout, lg.Clock())

    return asyncio.run(go())


def test_empty_first_event_is_not_the_first_token():
    m = measure([(0.05, ev("")), (0.15, ev(" a")), (0.01, ev(" b", "length")), (0, ev(usage=2)),
                 (0, DONE)])  # fmt: skip
    assert m["status"] == "ok" and m["n_empty_events"] == 1 and m["n_text_events"] == 2
    assert m["t_first"] - m["t_first_chunk"] >= 0.14  # TTFT waits for real text
    assert m["n_out"] == 2


def test_usage_only_event_counts_tokens_but_is_not_a_token_event():
    m = measure([(0, ev(" a")), (0, ev(" b", "stop")), (0.05, ev(usage=7)), (0, DONE)])
    assert m["n_out"] == 7 and m["n_text_events"] == 2
    row = lg.row({"rid": 0, "t_offset": 0.0, "n_out": 7}, m["t_send"], 3, m)
    assert row["n_out_source"] == "server_usage"
    assert math.isclose(row["tpot_ms"], (m["t_last"] - m["t_first"]) / 6 * 1000)


def test_fragmented_lines_are_reassembled():
    whole = ev(" a", "length")
    m = measure([(0, whole[:9]), (0.02, whole[9:20]), (0.02, whole[20:]), (0, ev(usage=1)),
                 (0, DONE)])  # fmt: skip
    assert m["status"] == "ok" and m["n_text_events"] == 1 and m["n_out"] == 1


def test_several_tokens_per_event_use_the_server_count():
    m = measure([(0, ev(" a b c")), (0.05, ev(" d e f", "length")), (0, ev(usage=6)), (0, DONE)])
    row = lg.row({"rid": 0, "t_offset": 0.0, "n_out": 6}, m["t_send"], 3, m)
    assert row["n_text_events"] == 2 and row["n_out"] == 6
    # One gap between two events: reported as a chunk gap, never as a per-token latency.
    assert row["chunk_gap_max_ms"] >= 40 and "itl_p95_ms" not in row
    assert math.isclose(row["tpot_ms"], (m["t_last"] - m["t_first"]) / 5 * 1000)


def test_missing_usage_leaves_the_token_count_empty():
    m = measure([(0, ev(" a")), (0, ev(" b", "length")), (0, DONE)])
    row = lg.row({"rid": 0, "t_offset": 0.0, "n_out": 2}, m["t_send"], 3, m)
    assert row["n_out"] == "" and row["n_out_source"] == "missing" and math.isnan(row["tpot_ms"])


def test_stream_that_stops_without_a_finish_is_truncated():
    m = measure([(0, ev(" a")), (0, ev(" b"))])
    assert m["status"] == "truncated" and m["n_text_events"] == 2


def test_connection_failure_mid_stream():
    async def body() -> AsyncIterator[bytes]:
        yield ev(" a")
        raise httpx.ReadError("connection reset")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=body())

    async def go() -> dict:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await lg.measure(client, URL, {}, 5.0, lg.Clock())

    m = asyncio.run(go())
    assert m["status"] == "error_ReadError" and math.isfinite(m["t_first"])


def test_timeout_keeps_partial_measurements():
    m = measure([(0.05, ev(" a")), (2.0, ev(" b", "length"))], timeout=0.3)
    assert m["status"] == "timeout" and math.isfinite(m["t_first"]) and m["n_text_events"] == 1


@pytest.mark.parametrize("code", [429, 500, 503])
def test_http_errors_and_overload_are_statuses(code: int):
    m = measure([(0, b'{"error": "busy"}')], status=code)
    assert m["status"] == f"http_{code}" and math.isnan(m["t_first"])


@pytest.mark.parametrize("payload", [b"data: {not json\n\n", b"data: [1, 2]\n\n"])
def test_malformed_events(payload: bytes):
    m = measure([(0, ev(" a")), (0, payload), (0, DONE)])
    assert m["status"] == "malformed"


def test_wall_clock_step_does_not_change_latencies(monkeypatch: pytest.MonkeyPatch):
    clock = lg.Clock()
    real = time.time
    monkeypatch.setattr(lg.time, "time", lambda: real() - 3600.0)  # the wall clock jumps back

    async def go() -> dict:
        tr = transport([(0.1, ev(" a", "length")), (0, ev(usage=1)), (0, DONE)])
        async with httpx.AsyncClient(transport=tr) as client:
            return await lg.measure(client, URL, {}, 5.0, clock)

    m = asyncio.run(go())
    assert 0.09 <= m["t_first"] - m["t_send"] < 1.0


def _plan(n: int, gap: float) -> list[dict]:
    return [{"rid": k, "t_offset": k * gap, "n_in": 4, "n_out": 2} for k in range(n)]


def _drive(tmp: Path, script: Callable[[], list[tuple[float, bytes]]], plan: list[dict],
           cancel_after: float | None = None) -> tuple[list[dict], BaseException | None]:  # fmt: skip
    def handler(request: httpx.Request) -> httpx.Response:
        async def body() -> AsyncIterator[bytes]:
            for wait, chunk in script():
                if wait:
                    await asyncio.sleep(wait)
                yield chunk

        return httpx.Response(200, content=body())

    out = tmp / "requests.csv"

    async def go() -> BaseException | None:
        task = asyncio.ensure_future(
            lg.drive(plan, URL, "m", time.time() + 0.05, out, 0, 10.0,
                     transport=httpx.MockTransport(handler))
        )  # fmt: skip
        if cancel_after is not None:
            await asyncio.sleep(cancel_after)
            task.cancel()
        try:
            await task
        except asyncio.CancelledError as exc:
            return exc
        return None

    err = asyncio.run(go())
    return list(csv.DictReader(out.open())), err


def test_drive_records_every_planned_request(tmp_path: Path):
    rows, err = _drive(tmp_path, lambda: [(0.01, ev(" a")), (0.01, ev(" b", "length")),
                                          (0, ev(usage=2)), (0, DONE)], _plan(6, 0.02))  # fmt: skip
    assert err is None and len(rows) == 6 and {r["status"] for r in rows} == {"ok"}
    for r in rows:
        assert float(r["t_send"]) >= float(r["t_sched"]) - 1e-3  # open loop: never early
        assert float(r["t_send"]) <= float(r["t_headers"]) <= float(r["t_first"])
        assert float(r["t_first"]) <= float(r["t_last"]) <= float(r["t_done"])


def test_cancellation_accounts_for_the_whole_plan(tmp_path: Path):
    rows, err = _drive(tmp_path, lambda: [(5.0, ev(" a", "length")), (0, DONE)], _plan(10, 0.1),
                       cancel_after=0.45)  # fmt: skip
    assert isinstance(err, asyncio.CancelledError)
    statuses = [r["status"] for r in rows]
    assert len(rows) == 10 and len({r["rid"] for r in rows}) == 10
    assert set(statuses) <= {"cancelled", "not_sent"}
    assert "cancelled" in statuses and "not_sent" in statuses
    sent = [r for r in rows if r["status"] == "cancelled"]
    assert all(math.isfinite(float(r["t_send"])) for r in sent)
