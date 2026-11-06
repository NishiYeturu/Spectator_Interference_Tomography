"""Turn Prometheus histogram scrapes into SIT window summaries.

Inference servers export latency as cumulative Prometheus histograms (for example a
time-to-first-token histogram with ``_bucket{le=...}``, ``_sum`` and ``_count`` series). Two
consecutive scrapes give the requests that completed in between; :class:`HistogramWindower` turns
each pair into a :class:`~sit.windows.WindowSummary`, estimating quantiles with the same
linear-within-bucket rule as PromQL's ``histogram_quantile``.

Accuracy is limited by bucket boundaries: a quantile is only known to lie inside its bucket.
Choose bucket edges densely around the SLO for best results.

Scrapes are validated before they replace the previous one: cumulative bucket counts must not
decrease with the bucket bound, the ``+Inf`` bucket must equal ``_count``, scrape times must
increase, and the bucket layout must not change. A counter reset (a restarted server) is detected
when ``_count``, ``_sum`` or any bucket decreases, or when ``process_start_time_seconds`` changes;
a restart whose new counters all exceed the old ones cannot be told from the counters alone, so
export the start time. With ``width`` given, the window index follows the scrape time, and a
missed scrape yields empty (undetermined) windows for the intervals it skipped.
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
    if np.any(np.diff(cum) < 0):
        raise ValueError(
            "cumulative bucket counts decrease with the bound: series with different bucket "
            "layouts were summed, or the scrape is damaged (narrow the series with select)"
        )
    if not math.isclose(cum[-1], count, rel_tol=1e-9, abs_tol=1e-9):
        raise ValueError(f"the +Inf bucket ({cum[-1]:g}) differs from _count ({count:g})")
    return Histogram(edges, cum, total, count)


_START = re.compile(r"^process_start_time_seconds(?:\{[^}]*\})?\s+(\S+)", re.MULTILINE)


def _start_time(text: str) -> float | None:
    m = _START.search(text)
    return float(m.group(1)) if m else None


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
        width: float | None = None,
    ) -> None:
        if width is not None and not (math.isfinite(width) and width > 0):
            raise ValueError("width must be positive")
        self.metric = metric
        self.probs = tuple(float(p) for p in probs)
        self.select = select
        self.width = width
        self._prev: Histogram | None = None
        self._prev_t: float | None = None
        self._prev_start: float | None = None
        self._t0: float | None = None
        self._index = 0
        self.resets = 0
        self.missed_intervals = 0

    def scrape(self, t: float, text: str) -> WindowSummary | None:
        """Ingest a scrape taken at time ``t``; return the window since the previous scrape.

        Raises if the scrape covers several intervals (use :meth:`scrape_windows`)."""
        out = self.scrape_windows(t, text)
        if len(out) > 1:
            raise ValueError(
                f"the scrape at {t} covers {len(out)} intervals (a scrape was missed): use "
                "scrape_windows, which returns the empty windows too"
            )
        return out[0] if out else None

    def scrape_windows(self, t: float, text: str) -> list[WindowSummary]:
        """Ingest a scrape taken at time ``t``; return every window it closes, oldest first.

        Without ``width`` that is one window per scrape (none for the first). With ``width``,
        ``k`` intervals since the previous scrape give ``k - 1`` empty windows followed by one
        window holding every request completed since that scrape."""
        if not math.isfinite(t):
            raise ValueError("scrape time must be finite")
        h = parse_histogram(text, self.metric, self.select)  # validated before anything changes
        start = _start_time(text)
        prev, prev_t = self._prev, self._prev_t
        if prev is None or prev_t is None:
            self._prev, self._prev_t, self._prev_start, self._t0 = h, t, start, t
            return []
        if t <= prev_t:
            raise ValueError(f"scrape time {t} is not after the previous one ({prev_t})")
        if h.upper.shape != prev.upper.shape or not np.array_equal(h.upper, prev.upper):
            raise ValueError("bucket layout changed between scrapes")
        steps = 1
        if self.width is not None:
            steps = max(1, round((t - prev_t) / self.width))
        restarted = (start is not None and self._prev_start is not None
                     and start != self._prev_start)  # fmt: skip
        reset = (restarted or h.count < prev.count or h.total < prev.total
                 or bool(np.any(h.cumulative < prev.cumulative)))  # fmt: skip
        if reset:  # a restarted server: this scrape is everything since its start
            cum, total, n = h.cumulative, h.total, h.count
            self.resets += 1
        else:
            cum, total, n = (
                h.cumulative - prev.cumulative,
                h.total - prev.total,
                h.count - prev.count,
            )
        out: list[WindowSummary] = []
        nan_q = tuple(math.nan for _ in self.probs)
        step_t = (t - prev_t) / steps
        for j in range(steps - 1):  # intervals with no scrape: their requests cannot be placed
            out.append(WindowSummary(self._index, prev_t + j * step_t, 0, self.probs, nan_q,
                                     math.nan))  # fmt: skip
            self._index += 1
        self.missed_intervals += steps - 1
        qs = tuple(histogram_quantile(p, h.upper, cum) for p in self.probs)
        out.append(
            WindowSummary(
                index=self._index,
                t_start=prev_t + (steps - 1) * step_t,
                n=round(n),
                probs=self.probs,
                q=qs,
                mean=total / n if n > 0 else math.nan,
            )
        )
        self._index += 1
        self._prev, self._prev_t, self._prev_start = h, t, start
        return out
