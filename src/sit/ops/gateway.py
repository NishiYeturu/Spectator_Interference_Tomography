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

Admission control: at most ``max_concurrency`` requests are forwarded at once; up to
``max_queue`` more wait at most ``queue_timeout``; the rest are rejected with HTTP 429 (load
shedding protects the requests already admitted). Routing picks a backend at random in proportion
to its weight. Both are changed at run time through the admin API (``GET``/``PUT
/admin/routing`` and ``/admin/admission``, bearer token), which is what the action controller's
``http_json`` actions call.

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

from aiohttp import ClientError, ClientSession, ClientTimeout, web
from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, generate_latest

from sit.ops.emitter import Emitter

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
                 health_path: str = "/health") -> None:  # fmt: skip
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
        self.max_concurrency = max_concurrency
        self.max_queue = max_queue
        self.queue_timeout_s = queue_timeout_s
        self.first_token_timeout_s = first_token_timeout_s
        self.total_timeout_s = total_timeout_s
        self.rng = random.Random(seed)
        self.health_interval_s = health_interval_s  #: 0 disables active health checks
        self.health_path = health_path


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
            except TimeoutError:
                return False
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


class Gateway:
    def __init__(self, cfg: GatewayConfig) -> None:
        self.cfg = cfg
        self.admission = _Admission(cfg.max_concurrency, cfg.max_queue)
        self.emitter = (Emitter(cfg.monitor_urls, cfg.monitor_token_file)
                        if cfg.monitor_urls else None)  # fmt: skip
        self.session: ClientSession | None = None
        r = self.registry = CollectorRegistry()
        self.m_req = Counter("sit_gateway_requests", "Finished requests by backend and outcome",
                             ["backend", "outcome"], registry=r)  # fmt: skip
        self.m_ttft = Histogram("sit_gateway_ttft_seconds", "Time to first token",
                                ["backend"], buckets=LATENCY_BUCKETS, registry=r)  # fmt: skip
        self.m_e2e = Histogram("sit_gateway_e2e_seconds", "End-to-end latency of completed requests",
                               ["backend"], buckets=LATENCY_BUCKETS, registry=r)  # fmt: skip
        self.m_queue_s = Histogram("sit_gateway_queue_seconds", "Time waiting for admission",
                                   buckets=LATENCY_BUCKETS, registry=r)  # fmt: skip
        self.m_inflight = Gauge("sit_gateway_inflight", "Admitted requests in flight", registry=r)
        self.m_waiting = Gauge("sit_gateway_waiting", "Requests waiting for admission", registry=r)
        self.m_weight = Gauge("sit_gateway_backend_weight", "Routing weight", ["backend"],
                              registry=r)  # fmt: skip
        self.m_limit = Gauge("sit_gateway_admission_limit", "Admission concurrency limit",
                             registry=r)  # fmt: skip
        self.m_tokens = Counter("sit_gateway_output_tokens", "Streamed output tokens",
                                ["backend"], registry=r)  # fmt: skip
        r.register(_TelemetryCollector(self))
        for b, w in cfg.weights.items():
            self.m_weight.labels(b).set(w)
        self.m_limit.set(cfg.max_concurrency)
        self._admin_token = (Path(cfg.admin_token_file).read_text().strip().encode()
                             if cfg.admin_token_file else None)  # fmt: skip
        self.healthy = dict.fromkeys(cfg.backends, True)
        self._fails = dict.fromkeys(cfg.backends, 0)
        self._health_task: asyncio.Task[None] | None = None
        self.m_healthy = Gauge("sit_gateway_backend_healthy", "1 when the backend passes health checks",
                               ["backend"], registry=r)  # fmt: skip
        for b in cfg.backends:
            self.m_healthy.labels(b).set(1)

    # -- telemetry ----------------------------------------------------------------------------------

    def _event(self, stream: str, rid: str, phase: str, t: float, **extra: Any) -> None:
        if self.emitter is not None:
            self.emitter.emit({"stream": stream, "id": rid, "phase": phase, "t": t,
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
        rid_in = request.headers.get("X-Request-Id", "")
        rid = rid_in if _ID.match(rid_in) else uuid.uuid4().hex
        try:
            raw = await request.read()
            body = json.loads(raw)
            streaming = bool(body.get("stream", False))
        except (json.JSONDecodeError, UnicodeDecodeError, AttributeError):
            return web.json_response({"error": "invalid JSON body"}, status=400)
        try:
            backend = self._choose()
        except RuntimeError as e:
            return web.json_response({"error": str(e)}, status=503)
        stream = f"{self.cfg.stream_prefix}/{backend}"
        self._event(stream, rid, "arrived", t_arr, streaming=streaming)
        self.m_waiting.set(self.admission.waiting + 1)
        ok = await self.admission.acquire(self.cfg.queue_timeout_s)
        self.m_waiting.set(self.admission.waiting)
        t_adm = time.time()
        self.m_queue_s.observe(t_adm - t_arr)
        if not ok:
            self._event(stream, rid, "rejected", t_adm)
            self.m_req.labels(backend, "rejected").inc()
            return web.json_response({"error": "overloaded, retry later"}, status=429,
                                     headers={"Retry-After": "1"})  # fmt: skip
        self.m_inflight.set(self.admission.active)
        self._event(stream, rid, "admitted", t_adm)
        outcome = "error"
        resp: web.StreamResponse | None = None
        tokens = 0
        t_first: float | None = None
        try:
            assert self.session is not None
            url = self.cfg.backends[backend] + request.path
            self._event(stream, rid, "started", time.time())
            deadline = t_arr + self.cfg.total_timeout_s
            async with self.session.post(url, data=raw, headers={"Content-Type": "application/json"},
                                         timeout=ClientTimeout(total=self.cfg.total_timeout_s,
                                                               sock_read=self.cfg.first_token_timeout_s)) as up:  # fmt: skip
                if up.status >= 400:
                    text = await up.read()
                    cls = "client" if up.status < 500 else "server"
                    outcome = "client_error" if cls == "client" else "error"
                    self._event(stream, rid, "failed", time.time(), error_class=cls)
                    return web.Response(body=text, status=up.status,
                                        content_type="application/json")  # fmt: skip
                resp = web.StreamResponse(status=200, headers={
                    "Content-Type": up.headers.get("Content-Type", "application/json"),
                    "X-Request-Id": rid, "X-Backend": backend})  # fmt: skip
                await resp.prepare(request)
                buf = b""
                async for chunk in up.content.iter_any():
                    now = time.time()
                    if now > deadline:
                        outcome = "timeout"
                        self._event(stream, rid, "timed_out", now)
                        break
                    buf += chunk
                    if streaming:
                        while b"\n\n" in buf:
                            evt, buf = buf.split(b"\n\n", 1)
                            if _has_token(evt):
                                tokens += 1
                                if t_first is None:
                                    t_first = now
                                    self._event(stream, rid, "first_token", now)
                    await resp.write(chunk)
                else:
                    t_end = time.time()
                    outcome = "ok"
                    if not streaming:
                        tokens = _usage_tokens(buf) or 0
                    self._event(stream, rid, "completed", t_end, output_tokens=tokens)
                    self.m_e2e.labels(backend).observe(t_end - t_arr)
                    if t_first is not None:
                        self.m_ttft.labels(backend).observe(t_first - t_arr)
                    self.m_tokens.labels(backend).inc(tokens)
                with contextlib.suppress(ConnectionResetError):
                    await resp.write_eof()
                return resp
        except asyncio.CancelledError:
            outcome = "cancelled"
            self._event(stream, rid, "cancelled", time.time())
            raise
        except ConnectionResetError:  # the client went away while we streamed
            outcome = "cancelled"
            self._event(stream, rid, "cancelled", time.time())
            return resp if resp is not None else web.Response(status=499)
        except TimeoutError:
            outcome = "timeout"
            self._event(stream, rid, "timed_out", time.time())
            if resp is None:
                return web.json_response({"error": "upstream timeout"}, status=504)
            return resp
        except ClientError as e:
            outcome = "error"
            self._event(stream, rid, "failed", time.time(), error_class="server")
            if resp is None:
                return web.json_response({"error": f"upstream error: {type(e).__name__}"},
                                         status=502)  # fmt: skip
            return resp
        finally:
            self.m_req.labels(backend, outcome).inc()
            await self.admission.release()
            self.m_inflight.set(self.admission.active)

    # -- admin and health ----------------------------------------------------------------------------

    def _admin_ok(self, request: web.Request) -> bool:
        if self._admin_token is None:
            return False  # no token configured: the admin API is closed
        got = request.headers.get("Authorization", "")
        return got.startswith("Bearer ") and hmac.compare_digest(got[7:].strip().encode(),
                                                                 self._admin_token)  # fmt: skip

    async def h_routing(self, request: web.Request) -> web.Response:
        if request.method == "PUT":
            if not self._admin_ok(request):
                return web.json_response({"error": "unauthorized"}, status=401)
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
        if request.method == "PUT":
            if not self._admin_ok(request):
                return web.json_response({"error": "unauthorized"}, status=401)
            body = await request.json()
            lim = body.get("max_concurrency", self.admission.limit)
            q = body.get("max_queue", self.admission.max_queue)
            if not (isinstance(lim, int) and 1 <= lim <= 4096 and isinstance(q, int)
                    and 0 <= q <= 65536):  # fmt: skip
                return web.json_response({"error": "max_concurrency 1..4096, max_queue 0..65536"},
                                         status=400)  # fmt: skip
            await self.admission.set_limit(lim, q)
            self.m_limit.set(lim)
        return web.json_response({"max_concurrency": self.admission.limit,
                                  "max_queue": self.admission.max_queue})  # fmt: skip

    async def h_metrics(self, request: web.Request) -> web.Response:
        return web.Response(body=generate_latest(self.registry),
                            headers={"Content-Type": "text/plain; version=0.0.4; charset=utf-8"})  # fmt: skip

    async def h_health(self, request: web.Request) -> web.Response:
        return web.json_response({"ok": True})

    def app(self) -> web.Application:
        a = web.Application(client_max_size=1 << 20)
        a.add_routes([
            web.post("/v1/completions", self.h_proxy),
            web.post("/v1/chat/completions", self.h_proxy),
            web.get("/admin/routing", self.h_routing),
            web.put("/admin/routing", self.h_routing),
            web.get("/admin/admission", self.h_admission),
            web.put("/admin/admission", self.h_admission),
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
        self.session = ClientSession()
        if self.emitter is not None:
            self.emitter.start()
        if self.cfg.health_interval_s > 0:
            self._health_task = asyncio.get_running_loop().create_task(self._health_loop())

    async def _cleanup(self, app: web.Application) -> None:
        if self._health_task is not None:
            self._health_task.cancel()
        if self.emitter is not None:
            await self.emitter.stop()
        if self.session is not None:
            await self.session.close()


class _TelemetryCollector:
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


def _has_token(evt: bytes) -> bool:
    """An SSE event carries output text (OpenAI ``choices[0].text`` or ``delta.content``)."""
    for line in evt.split(b"\n"):
        if not line.startswith(b"data:"):
            continue
        payload = line[5:].strip()
        if payload == b"[DONE]" or not payload:
            continue
        try:
            obj = json.loads(payload)
            ch = (obj.get("choices") or [{}])[0]
            text = ch.get("text") or (ch.get("delta") or {}).get("content")
            if text:
                return True
        except (json.JSONDecodeError, AttributeError, IndexError, TypeError):
            continue
    return False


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
    web.run_app(gw.app(), host=host or "0.0.0.0", port=int(port), access_log=None,
                print=None)  # fmt: skip
    return 0
