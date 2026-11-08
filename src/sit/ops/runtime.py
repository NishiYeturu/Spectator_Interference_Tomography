"""Event-loop lag and garbage-collection pauses, as Prometheus metrics (review 04, R4).

The monitor and the gateway each run everything on one asyncio event loop: a window close, a
checkpoint, a large batch or a garbage collection delays every other task, including the HTTP
handlers and the probes. The published engine timings measure parts of that work in isolation;
these metrics measure what the loop actually did.

* :class:`LoopLagProbe` wakes every ``interval`` seconds and records how late it woke (the time
  the loop spent on other work when the timer was due): ``<prefix>_event_loop_lag_seconds`` (a
  histogram) and ``<prefix>_event_loop_lag_max_seconds`` (the largest lag in the last one to two
  minutes).
* :class:`GCTimer` times every collection through ``gc.callbacks``:
  ``<prefix>_gc_pause_seconds{generation}``. The callback only appends to a list (taking a
  metric's lock inside a collection could deadlock); the probe moves the values into the
  histogram.
"""

from __future__ import annotations

import asyncio
import contextlib
import gc
import time
from typing import Any

from prometheus_client import CollectorRegistry, Gauge, Histogram

__all__ = ["GCTimer", "LoopLagProbe"]

LAG_BUCKETS = (0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0)
GC_BUCKETS = (0.0001, 0.0005, 0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0)


class GCTimer:
    def __init__(self, registry: CollectorRegistry, prefix: str) -> None:
        self.hist = Histogram(f"{prefix}_gc_pause_seconds",
                              "Garbage-collection pauses, by generation", ["generation"],
                              registry=registry, buckets=GC_BUCKETS)  # fmt: skip
        self._start: float | None = None
        self._done: list[tuple[int, float]] = []
        self.installed = False

    def _callback(self, phase: str, info: dict[str, Any]) -> None:
        if phase == "start":
            self._start = time.perf_counter()
        elif self._start is not None:
            if len(self._done) < 10_000:  # bounded if nothing drains it (a stopped probe)
                self._done.append((int(info.get("generation", -1)),
                                   time.perf_counter() - self._start))  # fmt: skip
            self._start = None

    def install(self) -> None:
        if not self.installed:
            gc.callbacks.append(self._callback)
            self.installed = True

    def uninstall(self) -> None:
        if self.installed:
            with contextlib.suppress(ValueError):
                gc.callbacks.remove(self._callback)
            self.installed = False

    def drain(self) -> None:
        done, self._done = self._done, []
        for gen, dt in done:
            self.hist.labels(str(gen)).observe(dt)


class LoopLagProbe:
    def __init__(self, registry: CollectorRegistry, prefix: str, interval_s: float = 0.1,
                 gc_timer: GCTimer | None = None) -> None:  # fmt: skip
        self.interval_s = interval_s
        self.gc_timer = gc_timer
        self.hist = Histogram(f"{prefix}_event_loop_lag_seconds",
                              "How late the event loop ran a timer that was due (time spent on "
                              "other work, garbage collection included)",
                              registry=registry, buckets=LAG_BUCKETS)  # fmt: skip
        self.max_gauge = Gauge(f"{prefix}_event_loop_lag_max_seconds",
                               "Largest event-loop lag in the last one to two minutes",
                               registry=registry)  # fmt: skip
        self.worst = 0.0  #: largest lag since the probe started (tests and benchmarks)

    async def run(self) -> None:
        loop = asyncio.get_running_loop()
        prev = cur = 0.0
        window_end = loop.time() + 60.0
        while True:
            t = loop.time()
            await asyncio.sleep(self.interval_s)
            now = loop.time()
            lag = max(0.0, now - t - self.interval_s)
            self.hist.observe(lag)
            cur = max(cur, lag)
            self.worst = max(self.worst, lag)
            if now >= window_end:
                prev, cur, window_end = cur, 0.0, now + 60.0
            self.max_gauge.set(max(prev, cur))
            if self.gc_timer is not None:
                self.gc_timer.drain()
