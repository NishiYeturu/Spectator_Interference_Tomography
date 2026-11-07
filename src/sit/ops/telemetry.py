"""OpenTelemetry tracing, optional and off unless configured.

Tracing is enabled when ``OTEL_EXPORTER_OTLP_ENDPOINT`` is set and the ``otel`` extra
(``opentelemetry-sdk``, ``opentelemetry-exporter-otlp-proto-http``) is installed. Spans are
exported over OTLP/HTTP in batches by a background thread; if the collector is down the batch
queue fills and spans are dropped, never the requests (the chaos drill "loss of the collector"
checks this). The resource carries the standard attributes ``service.name``,
``service.version``, ``k8s.pod.name``, ``k8s.namespace.name`` (from the Downward API variables
``POD_NAME`` and ``POD_NAMESPACE``) and anything in ``OTEL_RESOURCE_ATTRIBUTES``.

Without OpenTelemetry the same calls are no-ops, so the gateway has one code path.
"""

from __future__ import annotations

import contextlib
import logging
import os
from collections.abc import Iterator, Mapping
from typing import Any

__all__ = ["Tracer"]

log = logging.getLogger("sit.ops.telemetry")


class _NoSpan:
    trace_id = ""

    def set(self, key: str, value: Any) -> None:
        pass

    def event(self, name: str) -> None:
        pass


class _Span:
    def __init__(self, span: Any) -> None:
        self._span = span
        ctx = span.get_span_context()
        self.trace_id = f"{ctx.trace_id:032x}"

    def set(self, key: str, value: Any) -> None:
        if value is not None:
            self._span.set_attribute(key, value)

    def event(self, name: str) -> None:
        self._span.add_event(name)


class Tracer:
    def __init__(self, service: str) -> None:
        self._tracer: Any = None
        self._provider: Any = None
        if not os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
            return
        try:
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
            from opentelemetry.sdk.resources import Resource
            from opentelemetry.sdk.trace import TracerProvider
            from opentelemetry.sdk.trace.export import BatchSpanProcessor
        except ImportError:
            log.warning("OTEL_EXPORTER_OTLP_ENDPOINT is set but OpenTelemetry is not installed")
            return
        from sit import __version__

        attrs = {"service.name": service, "service.version": __version__}
        for env, key in (("POD_NAME", "k8s.pod.name"), ("POD_NAMESPACE", "k8s.namespace.name")):
            if os.environ.get(env):
                attrs[key] = os.environ[env]
        self._provider = TracerProvider(resource=Resource.create(attrs))
        self._provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
        self._tracer = self._provider.get_tracer("sit.ops")
        log.info("tracing enabled, exporting to %s", os.environ["OTEL_EXPORTER_OTLP_ENDPOINT"])

    @property
    def enabled(self) -> bool:
        return self._tracer is not None

    @contextlib.contextmanager
    def span(self, name: str, headers: Mapping[str, str],
             attributes: Mapping[str, Any]) -> Iterator[_Span | _NoSpan]:  # fmt: skip
        """A server span, continuing the caller's trace when ``headers`` carry one."""
        if self._tracer is None:
            yield _NoSpan()
            return
        from opentelemetry import propagate
        from opentelemetry.trace import SpanKind

        ctx = propagate.extract(dict(headers))
        attrs = {k: v for k, v in attributes.items() if v is not None}
        with self._tracer.start_as_current_span(name, context=ctx, kind=SpanKind.SERVER,
                                                attributes=attrs) as s:  # fmt: skip
            yield _Span(s)

    def inject(self) -> dict[str, str]:
        """W3C trace-context headers for an outgoing request from the current span."""
        if self._tracer is None:
            return {}
        from opentelemetry import propagate

        carrier: dict[str, str] = {}
        propagate.inject(carrier)
        return carrier

    def shutdown(self) -> None:
        if self._provider is not None:
            with contextlib.suppress(Exception):
                self._provider.shutdown()
