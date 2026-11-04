"""Turn Prometheus histogram scrapes into SIT window summaries.

Inference servers export latency as cumulative Prometheus histograms (for example a
time-to-first-token histogram with ``_bucket{le=...}``, ``_sum`` and ``_count`` series). Two
consecutive scrapes give the requests that completed in between; :class:`HistogramWindower` turns
each pair into a :class:`~sit.windows.WindowSummary`, estimating quantiles with the same
linear-within-bucket rule as PromQL's ``histogram_quantile``.

Accuracy is limited by bucket boundaries: a quantile is only known to lie inside its bucket.
Choose bucket edges densely around the SLO for best results.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import numpy as np
from numpy.typing import ArrayLike, NDArray

from sit.windows import DEFAULT_PROBS, WindowSummary

__all__ = ["Histogram", "HistogramWindower", "histogram_quantile", "parse_histogram"]

_LINE = re.compile(r"^(?P<name>[a-zA-Z_:][a-zA-Z0-9_:]*)(?:\{(?P<labels>.*)\})?\s+(?P<value>\S+)")
_LABEL = re.compile(r'(?P<key>[a-zA-Z_][a-zA-Z0-9_]*)="(?P<val>(?:[^"\\]|\\.)*)"')


@dataclass(frozen=True)
class Histogram:
    upper: NDArray[np.float64]  #: bucket upper bounds, ascending, last is +inf
    cumulative: NDArray[np.float64]  #: cumulative counts per bucket
    total: float  #: _sum
    count: float  #: _count


def _labels(raw: str | None) -> dict[str, str]:
    if not raw:
        return {}
    return {m["key"]: m["val"] for m in _LABEL.finditer(raw)}


def parse_histogram(
    text: str, metric: str, select: Callable[[dict[str, str]], bool] | None = None
) -> Histogram:
    """Sum all series of histogram ``metric`` whose labels pass ``select``."""
    buckets: dict[float, float] = {}
    total = 0.0
    count = 0.0
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        m = _LINE.match(line.strip())
        if not m:
            continue
        name, labels, value = m["name"], _labels(m["labels"]), float(m["value"])
        if select is not None and not select({k: v for k, v in labels.items() if k != "le"}):
            continue
        if name == f"{metric}_bucket":
            le = labels.get("le")
            if le is None:
                continue
            edge = math.inf if le in ("+Inf", "Inf", "inf") else float(le)
            buckets[edge] = buckets.get(edge, 0.0) + value
        elif name == f"{metric}_sum":
            total += value
        elif name == f"{metric}_count":
            count += value
    if not buckets:
        raise KeyError(f"histogram {metric!r} not found")
    edges = np.asarray(sorted(buckets), dtype=float)
    cum = np.asarray([buckets[e] for e in edges], dtype=float)
    if not math.isinf(edges[-1]):
        raise ValueError("histogram has no +Inf bucket")
    return Histogram(edges, cum, total, count)


def histogram_quantile(q: float, upper: ArrayLike, cumulative: ArrayLike) -> float:
    """PromQL ``histogram_quantile`` semantics for one set of cumulative bucket counts."""
    up = np.asarray(upper, dtype=float)
    cum = np.asarray(cumulative, dtype=float)
    if not 0.0 <= q <= 1.0:
        raise ValueError("q must be in [0, 1]")
    n = cum[-1] if cum.size else 0.0
    if n <= 0:
        return math.nan
    rank = q * n
    b = int(np.searchsorted(cum, rank, side="left"))
    b = min(b, len(up) - 1)
    if math.isinf(up[b]):
        # PromQL returns the upper bound of the highest finite bucket.
        return float(up[-2]) if len(up) > 1 else math.nan
    lower = 0.0 if b == 0 else float(up[b - 1])
    below = 0.0 if b == 0 else float(cum[b - 1])
    in_bucket = float(cum[b]) - below
    if in_bucket <= 0:
        return float(up[b])
    return lower + (float(up[b]) - lower) * (rank - below) / in_bucket


class HistogramWindower:
    """Difference successive scrapes of one histogram into window summaries."""

    def __init__(
        self,
        metric: str,
        probs: Sequence[float] = DEFAULT_PROBS,
        select: Callable[[dict[str, str]], bool] | None = None,
    ) -> None:
        self.metric = metric
        self.probs = tuple(float(p) for p in probs)
        self.select = select
        self._prev: Histogram | None = None
        self._prev_t: float | None = None
        self._index = 0

    def scrape(self, t: float, text: str) -> WindowSummary | None:
        """Ingest a scrape taken at time ``t``; return the window since the previous scrape."""
        h = parse_histogram(text, self.metric, self.select)
        prev, prev_t = self._prev, self._prev_t
        self._prev, self._prev_t = h, t
        if prev is None or prev_t is None:
            return None
        if h.upper.shape != prev.upper.shape or not np.array_equal(h.upper, prev.upper):
            raise ValueError("bucket layout changed between scrapes")
        if h.count < prev.count:  # counter reset (server restart): this scrape is the delta
            cum, total, n = h.cumulative, h.total, h.count
        else:
            cum, total, n = (
                h.cumulative - prev.cumulative,
                h.total - prev.total,
                h.count - prev.count,
            )
        qs = tuple(histogram_quantile(p, h.upper, cum) for p in self.probs)
        summary = WindowSummary(
            index=self._index,
            t_start=prev_t,
            n=round(n),
            probs=self.probs,
            q=qs,
            mean=total / n if n > 0 else math.nan,
        )
        self._index += 1
        return summary
