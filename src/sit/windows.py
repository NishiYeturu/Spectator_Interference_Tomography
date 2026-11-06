"""Aggregate request-level latencies into fixed-length windows.

A window holds the requests that *completed* inside it, which is what a metrics pipeline observes
at the end of the window. Quantiles are computed either exactly (offline evaluation) or from a
:class:`~sit.sketch.DDSketch` (streaming, bounded memory).
"""

from __future__ import annotations

import math
import threading
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field

import numpy as np
from numpy.typing import ArrayLike, NDArray

from sit.sketch import DDSketch

__all__ = [
    "DEFAULT_PROBS",
    "StreamingWindower",
    "WindowSeries",
    "WindowSummary",
    "windows_from_requests",
]

DEFAULT_PROBS: tuple[float, ...] = (0.5, 0.75, 0.9, 0.95, 0.99)
MAX_WINDOWS = 10_000_000  #: default bound on the windows an offline series may have

FloatArray = NDArray[np.float64]
IntArray = NDArray[np.int64]


@dataclass(frozen=True)
class WindowSummary:
    """Statistics of one window, as seen by a streaming detector."""

    index: int
    t_start: float
    n: int
    probs: tuple[float, ...]
    q: tuple[float, ...]
    mean: float

    def quantile(self, p: float) -> float:
        try:
            return self.q[self.probs.index(p)]
        except ValueError:
            raise KeyError(f"quantile level {p} not tracked; have {self.probs}") from None


@dataclass(frozen=True)
class WindowSeries:
    """Per-window statistics of one run: arrays indexed by window."""

    t_start: FloatArray
    width: float
    n: IntArray
    probs: tuple[float, ...]
    q: FloatArray  # shape (num_windows, len(probs)); NaN where n == 0
    mean: FloatArray
    run_id: str = ""
    meta: dict[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        t = len(self.t_start)
        if self.q.shape != (t, len(self.probs)):
            raise ValueError("q must have shape (num_windows, len(probs))")
        if len(self.n) != t or len(self.mean) != t:
            raise ValueError("n and mean must have one entry per window")

    def __len__(self) -> int:
        return len(self.t_start)

    def quantile(self, p: float) -> FloatArray:
        try:
            j = self.probs.index(p)
        except ValueError:
            raise KeyError(f"quantile level {p} not tracked; have {self.probs}") from None
        col: FloatArray = self.q[:, j]
        return col

    def summary(self, i: int) -> WindowSummary:
        return WindowSummary(
            index=i,
            t_start=float(self.t_start[i]),
            n=int(self.n[i]),
            probs=self.probs,
            q=tuple(float(v) for v in self.q[i]),
            mean=float(self.mean[i]),
        )

    def summaries(self) -> Iterator[WindowSummary]:
        for i in range(len(self)):
            yield self.summary(i)

    def slice(self, start: int, stop: int) -> WindowSeries:
        return WindowSeries(
            t_start=self.t_start[start:stop],
            width=self.width,
            n=self.n[start:stop],
            probs=self.probs,
            q=self.q[start:stop],
            mean=self.mean[start:stop],
            run_id=self.run_id,
            meta=dict(self.meta),
        )


def windows_from_requests(
    t_complete: ArrayLike,
    latency: ArrayLike,
    width: float,
    *,
    t0: float | None = None,
    t1: float | None = None,
    probs: Sequence[float] = DEFAULT_PROBS,
    method: str = "exact",
    eps: float = 0.01,
    run_id: str = "",
    max_windows: int = MAX_WINDOWS,
) -> WindowSeries:
    """Bucket requests by completion time into windows ``[t0 + k*width, t0 + (k+1)*width)``.

    ``method="exact"`` uses linear-interpolation quantiles (NumPy ``"linear"``, Hyndman-Fan type
    7). ``method="lower"`` uses the order statistic of zero-based rank ``floor(q * (n - 1))``, the
    quantity a DDSketch estimates (so exact-versus-sketch comparisons can separate the quantile
    definition from the sketch's approximation). ``method="sketch"`` uses a DDSketch per window with
    relative accuracy ``eps``.

    More than ``max_windows`` windows raise ``ValueError`` before anything is allocated: one wrong
    timestamp (0 for "unknown", or milliseconds) would otherwise make ~10^8 windows.
    """
    if not (math.isfinite(width) and width > 0):
        raise ValueError(f"width must be positive and finite, got {width!r}")
    tc: FloatArray = np.asarray(t_complete, dtype=float).ravel()
    lat: FloatArray = np.asarray(latency, dtype=float).ravel()
    if tc.shape != lat.shape:
        raise ValueError("t_complete and latency must have the same length")
    if np.any(~np.isfinite(lat)) or np.any(lat < 0):
        raise ValueError("latencies must be finite and non-negative")
    probs_t = tuple(float(p) for p in probs)
    if t0 is None:
        start = float(np.min(tc)) if tc.size else 0.0
    else:
        start = float(t0)
    last = (float(np.max(tc)) if tc.size else start) if t1 is None else float(t1)
    if not (math.isfinite(start) and math.isfinite(last)):
        raise ValueError(f"the window range must be finite, got {start!r} to {last!r}")
    span = (last - start) / width
    num = max(1, math.floor(span) + 1 if t1 is None else math.ceil(span))
    if num > max_windows:
        lo, hi = (float(np.min(tc)), float(np.max(tc))) if tc.size else (start, last)
        raise ValueError(
            f"{start!r} to {last!r} spans {num} windows of {width} s, more than "
            f"max_windows={max_windows}: is a timestamp wrong (0, or in milliseconds)? The "
            f"earliest completion time is {lo!r} and the latest {hi!r}"
        )
    keep = (tc >= start) & (tc < start + num * width)
    tc, lat = tc[keep], lat[keep]
    idx: IntArray = np.floor((tc - start) / width).astype(np.int64)
    order = np.argsort(idx, kind="stable")
    idx, lat = idx[order], lat[order]
    counts = np.bincount(idx, minlength=num).astype(np.int64)
    q = np.full((num, len(probs_t)), np.nan)
    mean = np.full(num, np.nan)
    bounds = np.concatenate(([0], np.cumsum(counts)))
    for k in np.flatnonzero(counts):
        vals = lat[bounds[k] : bounds[k + 1]]
        mean[k] = float(vals.mean())
        if method == "exact":
            q[k] = np.quantile(vals, probs_t, method="linear")
        elif method == "lower":
            q[k] = np.quantile(vals, probs_t, method="lower")
        elif method == "sketch":
            sk = DDSketch(eps)
            sk.add_many(vals)
            q[k] = sk.quantiles(probs_t)
        else:
            raise ValueError(f"unknown method {method!r}")
    t_start = start + width * np.arange(num, dtype=float)
    return WindowSeries(
        t_start=t_start,
        width=float(width),
        n=counts,
        probs=probs_t,
        q=q,
        mean=mean,
        run_id=run_id,
    )


class StreamingWindower:
    """Turn a stream of (completion time, latency) pairs into window summaries.

    Memory per open window is bounded by the sketch size, independent of the request rate.
    Requests must arrive in non-decreasing completion time up to a reordering tolerance of one
    window: a request older than the oldest open window is counted as late and dropped.

    Two guards catch a clock in the wrong unit (milliseconds for seconds, say), which would
    otherwise open billions of windows: a request may land at most ``max_ahead`` windows after the
    oldest open one, and one ``flush_until`` may emit at most ``max_flush`` windows. Both raise
    ``ValueError``; a stream that is silent for longer than ``max_ahead`` windows should call
    ``flush_until`` as time passes, or start a new windower.

    Threads: ``add`` and ``flush_until`` hold the windower's lock, so request-handler threads may
    call ``add`` while a timer thread calls ``flush_until``. A ``flush_until`` that raises leaves
    every window in place. (A :class:`~sit.sketch.DDSketch` on its own is not thread-safe.)
    """

    def __init__(
        self,
        width: float,
        t0: float,
        probs: Sequence[float] = DEFAULT_PROBS,
        eps: float = 0.01,
        max_ahead: int = 100_000,
        max_flush: int = 1_000_000,
    ) -> None:
        if not (math.isfinite(width) and width > 0):
            raise ValueError("width must be positive and finite")
        if not math.isfinite(t0):
            raise ValueError("t0 must be finite")
        if max_ahead < 1 or max_flush < 1:
            raise ValueError("max_ahead and max_flush must be at least 1")
        self.max_ahead, self.max_flush = int(max_ahead), int(max_flush)
        self.width = float(width)
        self.t0 = float(t0)
        self.probs = tuple(float(p) for p in probs)
        self.eps = eps
        self._open: dict[int, tuple[DDSketch, float]] = {}
        self._next_emit = 0
        self.dropped_late = 0
        self._lock = threading.Lock()

    # The lock is not pickled; a windower restored from a pickle gets a fresh one.
    def __getstate__(self) -> dict[str, object]:
        state = self.__dict__.copy()
        state.pop("_lock", None)
        return state

    def __setstate__(self, state: dict[str, object]) -> None:
        self.__dict__.update(state)
        self._lock = threading.Lock()

    def _mutex(self) -> threading.Lock:
        lock = self.__dict__.get("_lock")
        if lock is None:
            lock = self.__dict__.setdefault("_lock", threading.Lock())
        return lock  # type: ignore[no-any-return]

    def add(self, t_complete: float, latency: float) -> None:
        if not (math.isfinite(t_complete) and math.isfinite(latency)):
            raise ValueError(f"time and latency must be finite, got {t_complete!r}, {latency!r}")
        k = math.floor((t_complete - self.t0) / self.width)
        with self._mutex():
            if k < self._next_emit:
                self.dropped_late += 1
                return
            if k - self._next_emit > getattr(self, "max_ahead", 100_000):
                raise ValueError(
                    f"a request lands {k - self._next_emit} windows after the oldest open window; "
                    "is the clock in the right unit? (call flush_until as time passes)"
                )
            entry = self._open.get(k)
            if entry is None:
                entry = (DDSketch(self.eps), 0.0)
            sk, total = entry
            sk.add(latency)
            self._open[k] = (sk, total + latency)

    def flush_until(self, t_now: float) -> list[WindowSummary]:
        """Emit every window that ended at or before ``t_now``, in order, including empty ones.

        Every window is summarized before any is removed, so an exception leaves them all in
        place."""
        if not math.isfinite(t_now):
            raise ValueError(f"t_now must be finite, got {t_now!r}")
        with self._mutex():
            first = self._next_emit
            last_closed = math.floor((t_now - self.t0) / self.width) - 1
            if last_closed - first + 1 > getattr(self, "max_flush", 1_000_000):
                raise ValueError(
                    f"flushing to {t_now} would emit {last_closed - first + 1} windows; "
                    "is the clock in the right unit? (start a new windower after a long gap)"
                )
            out: list[WindowSummary] = []
            nan_q = tuple(math.nan for _ in self.probs)
            for k in range(first, last_closed + 1):
                entry = self._open.get(k)
                n = entry[0].count if entry is not None else 0
                if entry is not None and n:
                    q, mean = tuple(entry[0].quantiles(self.probs)), entry[1] / n
                else:
                    q, mean = nan_q, math.nan
                out.append(WindowSummary(index=k, t_start=self.t0 + k * self.width, n=n,
                                         probs=self.probs, q=q, mean=mean))  # fmt: skip
            for k in range(first, last_closed + 1):  # nothing raised: remove them
                self._open.pop(k, None)
            self._next_emit = max(first, last_closed + 1)
            return out
