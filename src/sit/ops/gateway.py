"""An LLM gateway that measures what users experience and emits lifecycle events.

    sit gateway --listen 0.0.0.0:8000 --backend stable=http://llm-stable:8080 \\
        --backend canary=http://llm-canary:8080 --weight stable=9 --weight canary=1 \\
        --monitor http://sit-monitor:8080 --stream-prefix chat

It sits in front of OpenAI-compatible inference servers (llama.cpp, vLLM, SGLang) and is the
measurement point of the platform (``docs/platform/SEMANTICS.md`` section 1): it records, for
every request, arrival, admission (or rejection by admission control), the hand-off to a backend
(``started``), the first streamed token, and how the request ended: completed, failed (``server``
for a 5xx or a broken connection, ``client`` for a 4xx), timed out (first-token or total
deadline) or cancelled (the client went away). Each backend is its own stream
(``<prefix>/<backend>``), so a bad canary is visible on its own.

Admission control is a **bulkhead per backend**: at most ``max_concurrency`` requests are
forwarded to each backend at once; up to ``max_queue`` more wait at most ``queue_timeout``; the
rest are rejected with HTTP 429. Shedding bounds the gateway's own queue; it does not protect the
requests already forwarded, which wait in the model server's queue when they outnumber its slots
(review 03, M3; the per-replica bound is not divided by the server's slots across gateway
replicas, AUDIT_V3 I45). One shared limit let a slow canary hold every slot and starve the stable
version in the first live run, which is why each backend has its own. Routing picks a healthy backend at random in
proportion to its weight; active health checks eject a backend after two failed checks. Weights,
limits and injected faults change at run time through the admin API (``GET``/``PUT``
``/admin/routing``, ``/admin/admission``, ``/admin/faults``; bearer token).

**Fault injection** (``/admin/faults``, for drills only; every value is 0 by default and exported
as ``sit_gateway_fault_injection``): per backend, ``error_rate`` (answer HTTP 503 as a server
failure), ``delay_ms`` (wait before forwarding), ``drop_telemetry`` and ``drop_terminal`` (drop
that share of all, or of terminal, lifecycle events) and ``clock_offset_s`` (shift event times,
a clock out of sync).

**Tracing**: with ``OTEL_EXPORTER_OTLP_ENDPOINT`` set (and the ``otel`` extra installed) every
request is an OpenTelemetry server span with the lifecycle phases as span events, exported over
OTLP/HTTP; the request id and trace id appear in the gateway's error logs.

Telemetry never blocks a request: events go to a bounded :class:`~sit.ops.emitter.Emitter`. The
gateway also exports Prometheus histograms and counters (``/metrics``), the independent path the
Prometheus SLO rules use, so the conventional alerts keep working if the monitor is down.
"""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import json
import logging
import random
import re
import time
import uuid
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from aiohttp import ClientError, ClientSession, ClientTimeout, TCPConnector, web
from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, generate_latest
from prometheus_client.registry import Collector

from sit.ops.emitter import Emitter
from sit.ops.runtime import GCTimer, LoopLagProbe
from sit.ops.telemetry import Tracer

__all__ = ["Gateway", "GatewayConfig", "main"]

log = logging.getLogger("sit.ops.gateway")
_ID = re.compile(r"^[A-Za-z0-9._:\-]{1,64}$")
LATENCY_BUCKETS = (0.05, 0.1, 0.2, 0.3, 0.5, 0.75, 1.0, 1.5, 2.0, 3.0, 5.0, 7.5, 10.0, 20.0,
                   30.0, 60.0)  # fmt: skip


class GatewayConfig:
    def __init__(self, backends: Mapping[str, str], weights: Mapping[str, float],
                 stream_prefix: str = "chat", monitor_urls: Sequence[str] = (),
                 monitor_token_file: str | None = None, admin_token_file: str | None = None,
                 max_concurrency: int = 8, max_queue: int = 32, queue_timeout_s: float = 10.0,
                 first_token_timeout_s: float = 30.0, total_timeout_s: float = 120.0,
                 seed: int | None = None, health_interval_s: float = 2.0,
                 health_path: str = "/health", max_body_bytes: int = 256 << 10,
                 max_inflight_body_bytes: int = 32 << 20,
                 max_output_tokens: int | None = None) -> None:  # fmt: skip
        if not backends:
            raise ValueError("at least one backend is needed")
        unknown = set(weights) - set(backends)
        if unknown:
            raise ValueError(f"weights for unknown backends {sorted(unknown)}")
        self.backends = dict(backends)
        self.weights = {b: float(weights.get(b, 1.0)) for b in backends}
        self.stream_prefix = stream_prefix
        self.monitor_urls = list(monitor_urls)
        self.monitor_token_file = monitor_token_file
        self.admin_token_file = admin_token_file
        self.max_concurrency = max_concurrency  #: per backend (bulkhead)
        self.max_queue = max_queue  #: per backend
        self.queue_timeout_s = queue_timeout_s
        self.first_token_timeout_s = first_token_timeout_s
        self.total_timeout_s = total_timeout_s
        self.rng = random.Random(seed)
        self.health_interval_s = health_interval_s  #: 0 disables active health checks
        self.health_path = health_path
        #: one request body at most; all request bodies held at once at most (a request keeps
        #: its body while it waits for admission, so without this cap clients could exhaust the
        #: gateway's memory with large queued bodies: review 10, R1)
        self.max_body_bytes = max_body_bytes
        self.max_inflight_body_bytes = max_inflight_body_bytes
        #: requests asking for more output tokens are refused (400), so one client cannot hold a
        #: model server's slot for the whole request budget (review 03, R4)
        self.max_output_tokens = max_output_tokens


class _Admission:
    """A counting semaphore whose limit can change at run time, with a bounded wait queue."""

    def __init__(self, limit: int, max_queue: int) -> None:
        self.limit = limit
        self.max_queue = max_queue
        self.active = 0
        self.waiting = 0
        self._cond = asyncio.Condition()

    async def acquire(self, timeout: float) -> bool:
        async with self._cond:
            if self.active < self.limit and self.waiting == 0:
                self.active += 1
                return True
            if self.waiting >= self.max_queue:
                return False
            self.waiting += 1
            try:
                await asyncio.wait_for(self._cond.wait_for(lambda: self.active < self.limit),
                                       timeout)  # fmt: skip
            except asyncio.TimeoutError:  # not the builtin TimeoutError on Python 3.10
                return False
            except asyncio.CancelledError:  # the client left while queued (review 03, R4)
                self._cond.notify(1)  # a wakeup this waiter may have taken passes to the next
                raise
            finally:
                self.waiting -= 1
            self.active += 1
            return True

    async def release(self) -> None:
        async with self._cond:
            self.active -= 1
            self._cond.notify(1)

    async def set_limit(self, limit: int, max_queue: int) -> None:
        async with self._cond:
            self.limit, self.max_queue = limit, max_queue
            self._cond.notify_all()


FAULT_KINDS = ("error_rate", "delay_ms", "drop_telemetry", "drop_terminal", "clock_offset_s")
#: values of the ``outcome`` label of ``sit_gateway_requests_total``
OUTCOMES = ("ok", "error", "timeout", "rejected", "client_error", "cancelled")
_FAULT_LIMITS = {"error_rate": (0.0, 1.0), "delay_ms": (0.0, 60_000.0),
                 "drop_telemetry": (0.0, 1.0), "drop_terminal": (0.0, 1.0),
                 "clock_offset_s": (-3600.0, 3600.0)}  # fmt: skip
_TERMINAL_PHASES = ("completed", "failed", "timed_out", "cancelled", "rejected")


class Gateway:
    def __init__(self, cfg: GatewayConfig) -> None:
        self.cfg = cfg
        self._body_bytes = 0  #: request bytes held by requests in progress
        self.admission = {b: _Admission(cfg.max_concurrency, cfg.max_queue) for b in cfg.backends}
        self.faults = {b: dict.fromkeys(FAULT_KINDS, 0.0) for b in cfg.backends}
        self.emitter = (Emitter(cfg.monitor_urls, cfg.monitor_token_file)
                        if cfg.monitor_urls else None)  # fmt: skip
        self.session: ClientSession | None = None
        self.tracer = Tracer("sit-gateway")
        r = self.registry = CollectorRegistry()
        self.m_req = Counter("sit_gateway_requests", "Finished requests by backend and outcome",
                             ["backend", "outcome"], registry=r)  # fmt: skip
        self.m_ttft = Histogram("sit_gateway_ttft_seconds", "Time to first token",
                                ["backend"], buckets=LATENCY_BUCKETS, registry=r)  # fmt: skip
        self.m_e2e = Histogram("sit_gateway_e2e_seconds", "End-to-end latency of completed requests",
                               ["backend"], buckets=LATENCY_BUCKETS, registry=r)  # fmt: skip
        self.m_tpot = Histogram("sit_gateway_tpot_seconds", "Time per output token after the first",
                                ["backend"], registry=r,
                                buckets=(0.005, 0.01, 0.02, 0.03, 0.05, 0.075, 0.1, 0.15, 0.2,
                                         0.3, 0.5, 1.0))  # fmt: skip
        self.m_empty = Counter("sit_gateway_empty_completions",
                               "Streams that finished properly without one generated token",
                               ["backend"], registry=r)  # fmt: skip
        self.m_queue_s = Histogram("sit_gateway_queue_seconds", "Time waiting for admission",
                                   ["backend"], buckets=LATENCY_BUCKETS, registry=r)  # fmt: skip
        self.m_inflight = Gauge("sit_gateway_inflight", "Admitted requests in flight",
                                ["backend"], registry=r)  # fmt: skip
        self.m_waiting = Gauge("sit_gateway_waiting", "Requests waiting for admission",
                               ["backend"], registry=r)  # fmt: skip
        self.m_weight = Gauge("sit_gateway_backend_weight", "Routing weight", ["backend"],
                              registry=r)  # fmt: skip
        self.m_limit = Gauge("sit_gateway_admission_limit", "Admission concurrency limit",
                             ["backend"], registry=r)  # fmt: skip
        self.m_tokens = Counter("sit_gateway_output_tokens", "Streamed output tokens",
                                ["backend"], registry=r)  # fmt: skip
        self.m_fault = Gauge("sit_gateway_fault_injection", "Injected fault settings (drills)",
                             ["backend", "kind"], registry=r)  # fmt: skip
        self.m_healthy = Gauge("sit_gateway_backend_healthy", "1 when the backend passes health checks",
                               ["backend"], registry=r)  # fmt: skip
        r.register(_TelemetryCollector(self))
        # the gateway timestamps first tokens in its event loop: its lag is the instrument's error
        # (review 04, M5 and R4)
        self.gc_timer = GCTimer(r, "sit_gateway")
        self.lag_probe = LoopLagProbe(r, "sit_gateway", 0.1, self.gc_timer)
        self._lag_task: asyncio.Task[None] | None = None
        for b, w in cfg.weights.items():
            self.m_weight.labels(b).set(w)
            self.m_limit.labels(b).set(cfg.max_concurrency)
            self.m_inflight.labels(b).set(0)
            self.m_waiting.labels(b).set(0)
            self.m_healthy.labels(b).set(1)
            for k in FAULT_KINDS:
                self.m_fault.labels(b, k).set(0)
            # Create every series the rules take a rate of now, at zero: a labelled series that
            # first appears at its first increment shows Prometheus no increase, so the first
            # failure would be invisible to rate() and increase() (drill 12, AUDIT_V3 I50).
            for o in OUTCOMES:
                self.m_req.labels(b, o)
            for m in (self.m_empty, self.m_ttft, self.m_e2e, self.m_tpot, self.m_queue_s,
                      self.m_tokens):  # fmt: skip
                m.labels(b)
        self._admin_token =(Path(cfg.admin_token_file).read_text().strip().encode()
                             if cfg.admin_token_file else None)  # fmt: skip
        self.healthy = dict.fromkeys(cfg.backends, True)
        self._fails = dict.fromkeys(cfg.backends, 0)
        self._health_task: asyncio.Task[None] | None = None

    # -- telemetry ----------------------------------------------------------------------------------

    def _event(self, backend: str, stream: str, rid: str, phase: str, t: float,
               **extra: Any) -> None:  # fmt: skip
        if self.emitter is None:
            return
        f = self.faults[backend]
        if f["drop_telemetry"] and self.cfg.rng.random() < f["drop_telemetry"]:
            return
        if (f["drop_terminal"] and phase in _TERMINAL_PHASES
                and self.cfg.rng.random() < f["drop_terminal"]):  # fmt: skip
            return
        self.emitter.emit({"stream": stream, "id": rid, "phase": phase,
                           "t": t + f["clock_offset_s"],
                           **{k: v for k, v in extra.items() if v is not None}})  # fmt: skip

    def _choose(self) -> str:
        """A backend at random by weight, among healthy ones (all of them if none is healthy:
        failing open sends traffic somewhere rather than nowhere, and the errors are measured)."""
        items = [(b, w) for b, w in self.cfg.weights.items() if w > 0]
        if not items:
            raise RuntimeError("every backend has weight 0")
        healthy = [(b, w) for b, w in items if self.healthy.get(b, True)]
        items = healthy or items
        total = sum(w for _, w in items)
        x = self.cfg.rng.random() * total
        for b, w in items:
            x -= w
            if x < 0:
                return b
        return items[-1][0]

    # -- the request path ----------------------------------------------------------------------------

    async def h_proxy(self, request: web.Request) -> web.StreamResponse:
        t_arr = time.time()
        m_arr = time.monotonic()  # every later time of this request is t_arr + elapsed monotonic
        rid_in = request.headers.get("X-Request-Id", "")
        rid = rid_in if _ID.match(rid_in) else uuid.uuid4().hex
        size = request.content_length or 0
        if self._body_bytes + max(size, 0) > self.cfg.max_inflight_body_bytes:
            return web.json_response({"error": "too many request bytes in flight"}, status=503,
                                     headers={"Retry-After": "1"})  # fmt: skip
        try:
            raw = await request.read()
        except web.HTTPRequestEntityTooLarge:
            return web.json_response({"error": "request body too large"}, status=413)
        self._body_bytes += len(raw)
        try:
            try:
                body = json.loads(raw)
                streaming = bool(body.get("stream", False))
                max_tokens = body.get("max_tokens")
            except (json.JSONDecodeError, UnicodeDecodeError, AttributeError):
                return web.json_response({"error": "invalid JSON body"}, status=400)
            del body  # only the raw bytes are forwarded; the parsed copy must not wait in the queue
            cap = self.cfg.max_output_tokens
            if cap is not None and (isinstance(max_tokens, bool) or (
                    max_tokens is not None and not (isinstance(max_tokens, int) and 0 < max_tokens <= cap))):  # fmt: skip
                return web.json_response({"error": f"max_tokens must be an integer from 1 to {cap}"},
                                         status=400)  # fmt: skip
            try:
                backend = self._choose()
            except RuntimeError as e:
                return web.json_response({"error": str(e)}, status=503)
            with self.tracer.span(f"{request.method} {request.path}", request.headers, {
                    "http.request.method": request.method, "url.path": request.path,
                    "sit.request_id": rid, "sit.backend": backend, "sit.streaming": streaming,
                    "gen_ai.request.max_tokens": max_tokens}) as span:  # fmt: skip
                resp = await self._proxy(request, raw, streaming, backend, rid, t_arr, span,
                                         m_arr)  # fmt: skip
                span.set("http.response.status_code", resp.status)
                return resp
        finally:
            self._body_bytes -= len(raw)

    async def _proxy(self, request: web.Request, raw: bytes, streaming: bool, backend: str,
                     rid: str, t_arr: float, span: Any,
                     m_arr: float | None = None) -> web.StreamResponse:  # fmt: skip
        m0 = time.monotonic() if m_arr is None else m_arr

        def clock() -> float:
            """Wall time of arrival plus monotonic elapsed time: a step of the system clock
            during the request cannot distort its intervals (review 06)."""
            return t_arr + (time.monotonic() - m0)

        stream = f"{self.cfg.stream_prefix}/{backend}"
        adm = self.admission[backend]
        faults = self.faults[backend]
        self._event(backend, stream, rid, "arrived", t_arr, streaming=streaming)
        self.m_waiting.labels(backend).set(adm.waiting + 1)
        try:
            ok = await adm.acquire(self.cfg.queue_timeout_s)
        except asyncio.CancelledError:  # the client left while queued: nothing was forwarded
            self._event(backend, stream, rid, "cancelled", clock())
            self.m_req.labels(backend, "cancelled").inc()
            self.m_waiting.labels(backend).set(adm.waiting)
            raise
        self.m_waiting.labels(backend).set(adm.waiting)
        t_adm = clock()
        self.m_queue_s.labels(backend).observe(t_adm - t_arr)
        if not ok:
            self._event(backend, stream, rid, "rejected", t_adm)
            self.m_req.labels(backend, "rejected").inc()
            span.event("rejected")
            span.set("sit.outcome", "rejected")
            return web.json_response({"error": "overloaded, retry later"}, status=429,
                                     headers={"Retry-After": "1"})  # fmt: skip
        self.m_inflight.labels(backend).set(adm.active)
        self._event(backend, stream, rid, "admitted", t_adm)
        span.event("admitted")
        outcome = "error"
        resp: web.StreamResponse | None = None
        tokens = 0
        t_first: float | None = None
        # Both deadlines run from arrival, admission wait and the wait for the server's response
        # headers included (SEMANTICS.md; review 03, M2): the first token's for a stream, the
        # total budget for everything.
        deadline = t_arr + self.cfg.total_timeout_s
        ft_deadline = t_arr + self.cfg.first_token_timeout_s
        try:
            assert self.session is not None
            if faults["delay_ms"]:
                await asyncio.sleep(faults["delay_ms"] / 1000.0)
            if faults["error_rate"] and self.cfg.rng.random() < faults["error_rate"]:
                self._event(backend, stream, rid, "failed", clock(), error_class="server")
                span.event("injected_fault")
                return web.json_response({"error": "injected fault (drill)"}, status=503)
            url = self.cfg.backends[backend] + request.path
            self._event(backend, stream, rid, "started", clock())
            span.event("started")
            headers = {"Content-Type": "application/json", **self.tracer.inject()}
            header_by = min(ft_deadline if streaming else deadline, deadline)
            try:
                up = await asyncio.wait_for(
                    self.session.post(url, data=raw, headers=headers,
                                      timeout=ClientTimeout(total=max(0.001, deadline - clock()))),
                    max(0.0, header_by - clock()))  # fmt: skip
            except asyncio.TimeoutError:  # no response headers by the deadline: nothing was sent
                outcome = "timeout"
                self._event(backend, stream, rid, "timed_out", clock())
                span.event("first_token_timeout" if streaming else "timeout")
                return web.json_response({"error": "upstream timeout"}, status=504)
            try:
                if up.status >= 400:
                    text = await up.read()
                    cls = "client" if up.status < 500 else "server"
                    outcome = "client_error" if cls == "client" else "error"
                    self._event(backend, stream, rid, "failed", clock(), error_class=cls)
                    return web.Response(body=text, status=up.status,
                                        content_type="application/json")  # fmt: skip
                if not streaming:
                    # buffered: a non-streaming answer is sent only once it is complete, so a
                    # deadline or a broken upstream becomes a 504 or 502, never a truncated 200
                    buf = b""
                    while True:
                        try:
                            chunk = await asyncio.wait_for(up.content.readany(),
                                                           max(0.0, deadline - clock()))  # fmt: skip
                        except asyncio.TimeoutError:
                            outcome = "timeout"
                            self._event(backend, stream, rid, "timed_out", clock())
                            span.event("timeout")
                            return web.json_response({"error": "upstream timeout"}, status=504)
                        if not chunk:
                            break
                        buf += chunk
                    t_end = clock()
                    outcome = "ok"
                    tokens = _usage_tokens(buf) or 0
                    self._complete(backend, stream, rid, t_arr, t_end, None, tokens, span)
                    return web.Response(body=buf, status=200, headers={
                        "Content-Type": up.headers.get("Content-Type", "application/json"),
                        "X-Request-Id": rid, "X-Backend": backend})  # fmt: skip
                resp = web.StreamResponse(status=200, headers={
                    "Content-Type": up.headers.get("Content-Type", "text/event-stream"),
                    "X-Request-Id": rid, "X-Backend": backend})  # fmt: skip
                await resp.prepare(request)
                sse = _SSESplitter()
                usage: int | None = None
                finished = False  #: a finish reason or [DONE] arrived
                upstream_error: str | None = None  #: the server's own SSE error event
                now = t_arr
                chunks = up.content.iter_any().__aiter__()

                def scan(events: list[bytes]) -> None:
                    nonlocal usage, finished, upstream_error, tokens, t_first
                    for evt in events:
                        has_output, used, fin, err = _sse_scan(evt)
                        finished |= fin
                        if err is not None and upstream_error is None:
                            upstream_error = err
                        if used is not None:
                            usage = used
                        if has_output:
                            tokens += 1
                            if t_first is None:
                                t_first = now
                                self._event(backend, stream, rid, "first_token", now)
                                span.event("first_token")

                timed_out = False
                while True:
                    # a real first-token deadline: keep-alive or role-only chunks do not extend
                    # it (sock_read alone is an idle timeout; review 06)
                    limit = ft_deadline if t_first is None else deadline
                    try:
                        chunk = await asyncio.wait_for(chunks.__anext__(),
                                                       max(0.0, min(limit, deadline) - clock()))  # fmt: skip
                    except StopAsyncIteration:
                        break
                    except asyncio.TimeoutError:
                        timed_out = True
                        break
                    now = clock()
                    scan(sse.feed(chunk))
                    await resp.write(chunk)
                if timed_out:
                    outcome = "timeout"
                    self._event(backend, stream, rid, "timed_out", clock())
                    first = t_first is None
                    span.event("first_token_timeout" if first else "timeout")
                    await _sse_error(resp, "no first token within the deadline" if first
                                     else "the request's time budget ran out", "timeout")  # fmt: skip
                else:
                    # an event the server did not end with a blank line still reached the client:
                    # count it (it often carries the final usage; review 04, R7)
                    scan(sse.close())
                    t_end = clock()
                    if upstream_error is not None or not finished:
                        # a stream that broke off or reported an error is a failed generation,
                        # whatever the HTTP status said (review 03, M1)
                        outcome = "error"
                        self._event(backend, stream, rid, "failed", t_end, error_class="server")
                        span.event("incomplete_stream")
                        if (
                            upstream_error is None
                        ):  # the server's own error already reached the client
                            await _sse_error(resp, "the stream ended without a finish reason",
                                             "upstream_incomplete")  # fmt: skip
                    else:
                        outcome = "ok"
                        if usage is not None:
                            tokens = usage  # the server's own count, when it reports one
                        if t_first is None:  # finished, but nothing generated (review 03, R2)
                            self.m_empty.labels(backend).inc()
                        self._complete(backend, stream, rid, t_arr, t_end, t_first, tokens, span)
                with contextlib.suppress(ConnectionResetError):
                    await resp.write_eof()
                return resp
            finally:
                up.release()
        except asyncio.CancelledError:
            outcome = "cancelled"
            self._event(backend, stream, rid, "cancelled", clock())
            raise
        except ConnectionResetError:  # the client went away while we streamed
            outcome = "cancelled"
            self._event(backend, stream, rid, "cancelled", clock())
            return resp if resp is not None else web.Response(status=499)
        except asyncio.TimeoutError:  # aiohttp's timeouts; not the builtin one on Python 3.10
            outcome = "timeout"
            self._event(backend, stream, rid, "timed_out", clock())
            if resp is None:
                return web.json_response({"error": "upstream timeout"}, status=504)
            await _sse_error(resp, "the request's time budget ran out", "timeout")
            return resp
        except ClientError as e:
            outcome = "error"
            self._event(backend, stream, rid, "failed", clock(), error_class="server")
            log.warning("upstream error", extra={"fields": {
                "request_id": rid, "backend": backend, "error": type(e).__name__,
                "trace_id": span.trace_id}})  # fmt: skip
            if resp is None:
                return web.json_response({"error": f"upstream error: {type(e).__name__}"},
                                         status=502)  # fmt: skip
            await _sse_error(resp, f"upstream error: {type(e).__name__}", "upstream_error")
            return resp
        finally:
            self.m_req.labels(backend, outcome).inc()
            span.set("sit.outcome", outcome)
            await adm.release()
            self.m_inflight.labels(backend).set(adm.active)

    def _complete(self, backend: str, stream: str, rid: str, t_arr: float, t_end: float,
                  t_first: float | None, tokens: int, span: Any) -> None:  # fmt: skip
        self._event(backend, stream, rid, "completed", t_end, output_tokens=tokens)
        self.m_e2e.labels(backend).observe(t_end - t_arr)
        if t_first is not None:
            self.m_ttft.labels(backend).observe(t_first - t_arr)
            if tokens > 1:
                self.m_tpot.labels(backend).observe((t_end - t_first) / (tokens - 1))
        self.m_tokens.labels(backend).inc(tokens)
        span.set("gen_ai.usage.output_tokens", tokens)

    # -- admin and health ----------------------------------------------------------------------------

    def _admin_ok(self, request: web.Request) -> bool:
        if self._admin_token is None:
            return False  # no token configured: the admin API is closed
        got = request.headers.get("Authorization", "")
        return got.startswith("Bearer ") and hmac.compare_digest(got[7:].strip().encode(),
                                                                 self._admin_token)  # fmt: skip

    async def h_routing(self, request: web.Request) -> web.Response:
        if not self._admin_ok(request):  # reads too: they reveal routing and drill state
            return web.json_response({"error": "unauthorized"}, status=401)
        if request.method == "PUT":
            body = await request.json()
            w = body.get("weights", {})
            if (not isinstance(w, dict) or set(w) - set(self.cfg.backends)
                    or not all(isinstance(v, (int, float)) and 0 <= v <= 1000 for v in w.values())):  # fmt: skip
                return web.json_response({"error": "weights must map known backends to 0..1000"},
                                         status=400)  # fmt: skip
            new = {**self.cfg.weights, **{k: float(v) for k, v in w.items()}}
            if sum(new.values()) <= 0:
                return web.json_response({"error": "at least one weight must be positive"},
                                         status=400)  # fmt: skip
            self.cfg.weights = new
            for b, v in new.items():
                self.m_weight.labels(b).set(v)
            log.info("routing weights changed: %s", new)
        return web.json_response({"weights": self.cfg.weights})

    async def h_admission(self, request: web.Request) -> web.Response:
        if not self._admin_ok(request):  # reads too: they reveal routing and drill state
            return web.json_response({"error": "unauthorized"}, status=401)
        if request.method == "PUT":
            body = await request.json()
            targets = [body["backend"]] if "backend" in body else list(self.admission)
            if any(t not in self.admission for t in targets):
                return web.json_response({"error": "unknown backend"}, status=400)
            for t in targets:
                adm = self.admission[t]
                lim = body.get("max_concurrency", adm.limit)
                q = body.get("max_queue", adm.max_queue)
                if not (isinstance(lim, int) and 1 <= lim <= 4096 and isinstance(q, int)
                        and 0 <= q <= 65536):  # fmt: skip
                    return web.json_response(
                        {"error": "max_concurrency 1..4096, max_queue 0..65536"}, status=400)  # fmt: skip
                await adm.set_limit(lim, q)
                self.m_limit.labels(t).set(lim)
        return web.json_response({b: {"max_concurrency": a.limit, "max_queue": a.max_queue}
                                  for b, a in self.admission.items()})  # fmt: skip

    async def h_faults(self, request: web.Request) -> web.Response:
        if not self._admin_ok(request):  # reads too: they reveal routing and drill state
            return web.json_response({"error": "unauthorized"}, status=401)
        if request.method == "PUT":
            body = await request.json()
            b = body.get("backend")
            if b not in self.faults:
                return web.json_response({"error": "name a known backend"}, status=400)
            for k, v in body.items():
                if k == "backend":
                    continue
                limits = _FAULT_LIMITS.get(k)
                ok = (limits is not None and isinstance(v, (int, float))
                      and not isinstance(v, bool) and limits[0] <= v <= limits[1])  # fmt: skip
                if not ok:
                    return web.json_response({"error": f"bad fault {k!r}"}, status=400)
            for k, v in body.items():
                if k != "backend":
                    self.faults[b][k] = float(v)
                    self.m_fault.labels(b, k).set(float(v))
            log.warning("fault injection changed", extra={"fields": {"backend": b,
                                                                     "faults": self.faults[b]}})  # fmt: skip
        return web.json_response(self.faults)

    async def h_metrics(self, request: web.Request) -> web.Response:
        return web.Response(body=generate_latest(self.registry),
                            headers={"Content-Type": "text/plain; version=0.0.4; charset=utf-8"})  # fmt: skip

    async def h_health(self, request: web.Request) -> web.Response:
        return web.json_response({"ok": True})

    def app(self) -> web.Application:
        a = web.Application(client_max_size=self.cfg.max_body_bytes)
        a.add_routes([
            web.post("/v1/completions", self.h_proxy),
            web.post("/v1/chat/completions", self.h_proxy),
            web.get("/admin/routing", self.h_routing),
            web.put("/admin/routing", self.h_routing),
            web.get("/admin/admission", self.h_admission),
            web.put("/admin/admission", self.h_admission),
            web.get("/admin/faults", self.h_faults),
            web.put("/admin/faults", self.h_faults),
            web.get("/metrics", self.h_metrics),
            web.get("/healthz", self.h_health),
            web.get("/readyz", self.h_health),
        ])  # fmt: skip
        a.on_startup.append(self._startup)
        a.on_cleanup.append(self._cleanup)
        return a

    async def _health_loop(self) -> None:
        """Active health checks: two failures in a row eject a backend, one success restores it.
        A canary scaled to zero replicas is ejected within two intervals."""
        assert self.session is not None
        while True:
            for b, url in self.cfg.backends.items():
                ok = False
                try:
                    async with self.session.get(url + self.cfg.health_path,
                                                timeout=ClientTimeout(total=1.5)) as r:  # fmt: skip
                        ok = r.status == 200
                except Exception:
                    ok = False
                self._fails[b] = 0 if ok else self._fails[b] + 1
                was = self.healthy[b]
                self.healthy[b] = ok or (was and self._fails[b] < 2)
                if self.healthy[b] != was:
                    log.warning("backend %s is now %s", b,
                                "healthy" if self.healthy[b] else "ejected")  # fmt: skip
                self.m_healthy.labels(b).set(1 if self.healthy[b] else 0)
            await asyncio.sleep(self.cfg.health_interval_s)

    async def _startup(self, app: web.Application) -> None:
        # no connection-pool limit: the per-backend bulkheads bound concurrency, and a pool
        # smaller than them (aiohttp's default is 100, max_concurrency allows 4,096) would queue
        # requests invisibly, inside what is measured as the backend's TTFT (review 04)
        self.session = ClientSession(connector=TCPConnector(limit=0))
        self.gc_timer.install()
        self._lag_task = asyncio.get_running_loop().create_task(self.lag_probe.run())
        if self.emitter is not None:
            self.emitter.start()
        if self.cfg.health_interval_s > 0:
            self._health_task = asyncio.get_running_loop().create_task(self._health_loop())

    async def _cleanup(self, app: web.Application) -> None:
        if self._health_task is not None:
            self._health_task.cancel()
        if self._lag_task is not None:
            self._lag_task.cancel()
        self.gc_timer.uninstall()
        if self.emitter is not None:
            await self.emitter.stop()
        if self.session is not None:
            await self.session.close()
        self.tracer.shutdown()


class _TelemetryCollector(Collector):
    def __init__(self, gw: Gateway) -> None:
        self.gw = gw

    def collect(self) -> Any:
        from prometheus_client.core import CounterMetricFamily, GaugeMetricFamily

        em = self.gw.emitter
        if em is None:
            return
        c = CounterMetricFamily("sit_gateway_telemetry_records", "Telemetry records by fate",
                                labels=["fate"])  # fmt: skip
        c.add_metric(["sent"], em.sent)
        c.add_metric(["dropped"], em.dropped)
        c.add_metric(["rejected"], em.rejected)
        g = GaugeMetricFamily("sit_gateway_telemetry_pending", "Telemetry records buffered")
        g.add_metric([], em.pending())
        f = CounterMetricFamily("sit_gateway_telemetry_send_failures", "Failed telemetry sends")
        f.add_metric([], em.failures)
        yield from (c, g, f)


class _SSESplitter:
    """Splits a server-sent-events byte stream into events (blank-line separated). Lines may end
    with CRLF, LF or CR. A CR that ends a chunk ends its line at once; an LF that starts the next
    chunk is then the rest of that CRLF and is dropped. (Holding a trailing CR until the next
    chunk, as before, recognised every event of a CR-only stream one chunk late: review 04, R7.)"""

    def __init__(self) -> None:
        self.buf = b""
        self._skip_lf = False

    def feed(self, chunk: bytes) -> list[bytes]:
        if self._skip_lf and chunk.startswith(b"\n"):
            chunk = chunk[1:]
        if chunk:
            self._skip_lf = chunk.endswith(b"\r")
        if b"\r" in chunk:
            chunk = chunk.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
        self.buf += chunk
        *events, self.buf = self.buf.split(b"\n\n")
        return events

    def close(self) -> list[bytes]:
        """The last event if the stream ended without its blank line."""
        rest, self.buf = self.buf, b""
        return [rest] if rest.strip() else []


def _sse_scan(evt: bytes) -> tuple[bool, int | None, bool, str | None]:
    """What an SSE event says: whether it carries generated output (text, content, reasoning or
    a tool call: each is a generated token for TTFT), the server's ``usage.completion_tokens`` if
    it reports one, whether the generation finished (``[DONE]`` or a ``finish_reason``), and the
    message of an ``error`` object if the server sent one."""
    has_output, usage, finished, error = False, None, False, None
    for line in evt.split(b"\n"):
        if not line.startswith(b"data:"):
            continue
        payload = line[5:].strip()
        if payload == b"[DONE]":
            finished = True
            continue
        if not payload:
            continue
        try:
            obj = json.loads(payload)
            if obj.get("error"):
                e = obj["error"]
                error = str(e.get("message") if isinstance(e, dict) else e)[:200] or "error"
            u = obj.get("usage") or {}
            if isinstance(u.get("completion_tokens"), int):
                usage = u["completion_tokens"]
            choices = obj.get("choices") or [{}]
            if any(isinstance(c, dict) and c.get("finish_reason") for c in choices):
                finished = True
            ch = choices[0]
            delta = ch.get("delta") or {}
            if (ch.get("text") or delta.get("content") or delta.get("reasoning_content")
                    or delta.get("tool_calls")):  # fmt: skip
                has_output = True
        except (json.JSONDecodeError, AttributeError, IndexError, TypeError):
            continue
    return has_output, usage, finished, error


def _sse_info(evt: bytes) -> tuple[bool, int | None]:
    """Whether an SSE event carries generated output, and the server's token count."""
    has_output, usage, _, _ = _sse_scan(evt)
    return has_output, usage


async def _sse_error(resp: web.StreamResponse, message: str, kind: str) -> None:
    """End a stream the client can tell failed: an SSE error event in the format OpenAI-compatible
    servers use, instead of a clean end that reads as a short answer (review 03, R1)."""
    body = json.dumps({"error": {"message": message, "type": kind}})
    with contextlib.suppress(ConnectionResetError, RuntimeError):
        await resp.write(f"data: {body}\n\n".encode())


def _has_token(evt: bytes) -> bool:
    """An SSE event carries generated output (kept for callers of the earlier name)."""
    return _sse_info(evt)[0]


def _usage_tokens(body: bytes) -> int | None:
    with contextlib.suppress(json.JSONDecodeError, AttributeError, TypeError):
        u = json.loads(body).get("usage") or {}
        v = u.get("completion_tokens")
        return int(v) if isinstance(v, int) else None
    return None


def main(listen: str, backends: list[str], weights: list[str], **kw: Any) -> int:
    from sit.ops.service import setup_logging

    setup_logging(kw.pop("log_level", "INFO"))
    bk = dict(b.split("=", 1) for b in backends)
    wt = {k: float(v) for k, v in (w.split("=", 1) for w in weights)}
    gw = Gateway(GatewayConfig(bk, wt, **kw))
    host, _, port = listen.rpartition(":")
    # all interfaces: a container service; NetworkPolicies limit clients
    bind = host or "0.0.0.0"  # nosec B104
    # on SIGTERM, wait for in-flight streams for the whole request budget (aiohttp's default is
    # 60 s, which cut 60-120 s streams on every rollout although the pod's grace is 130 s:
    # review 09); the pod's terminationGracePeriodSeconds must stay above this
    # handler_cancellation: a client that leaves (while queued or streaming) cancels its request,
    # so it releases its admission slot and its model-server slot (review 03, R4)
    web.run_app(gw.app(), host=bind, port=int(port), access_log=None, print=None,
                shutdown_timeout=gw.cfg.total_timeout_s + 5.0, handler_cancellation=True)  # fmt: skip
    return 0
