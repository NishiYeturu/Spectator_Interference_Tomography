"""Turn Prometheus histogram scrapes into SIT window summaries.

Inference servers export latency as cumulative Prometheus histograms (for example a
time-to-first-token histogram with ``_bucket{le=...}``, ``_sum`` and ``_count`` series). Two
consecutive scrapes give the requests that completed in between; :class:`HistogramWindower` turns
each pair into a :class:`~sit.windows.WindowSummary`, estimating quantiles with the same
linear-within-bucket rule as PromQL's ``histogram_quantile``.

Accuracy is limited by bucket boundaries: a quantile is only known to lie inside its bucket.
Choose bucket edges densely around the SLO for best results.

**Validation.** Every selected series is checked before a scrape replaces the previous one: its
values (buckets, ``_sum``, ``_count``) must be finite and non-negative (a latency histogram), its
cumulative bucket counts must not decrease with the bucket bound, and its ``+Inf`` bucket must
equal its ``_count``. All selected series must share one bucket layout, and a scrape whose
increase over the previous one is not itself a valid histogram is refused. A refused scrape
raises ``ValueError`` and leaves the windower exactly as it was, so the next good scrape pairs
with the last good one.

**Several series** (pods, models) are differenced one by one and their increases summed, as
PromQL's ``sum(rate(...))`` does: a counter reset (a restarted server) is detected per series,
when its ``_count``, ``_sum`` or any bucket decreases, or when its ``process_start_time_seconds``
changes. A start-time line belongs to a series when its labels are a subset of the series' labels
(an unlabelled line, as a single server exports it, belongs to every series); export the start
time, because a restart whose new counters all exceed the old ones cannot be told from the
counters alone. After a reset the series' new counts are all since the restart, so they form its
increase. A restart that changes the bucket layout (an upgrade) is adopted; a layout change
without a detectable restart is refused (:meth:`HistogramWindower.rebaseline` adopts it). A series
seen for the first time contributes from its second scrape on: its earlier counts cannot be
placed in time.

**Time.** Pass scrape times from a clock that does not step (``time.monotonic()``, or a wall
clock that NTP only slews). A scrape whose time does not increase (the clock stepped back, or the
same scrape was fed twice) re-baselines: it is adopted as the new previous scrape and no window is
emitted (counted in ``rebaselines``), so a step back never produces a run of refusals followed by
one window holding the whole step. With ``width`` given, scrapes are placed in slots of that
width anchored to the first scrape, ``k = round((t - t0) / width)``: a scrape that lands in the
slot of the previous one (jitter) is skipped and the old baseline kept (``skipped_scrapes``), so
the window index never runs ahead of time; a scrape ``k`` slots after the previous one yields
``k - 1`` empty (undetermined) windows for the intervals it skipped, then one window. More than
``max_missed`` skipped intervals (a forward clock step, or times in milliseconds) raise with the
state unchanged; call :meth:`HistogramWindower.rebaseline` or start a new windower and detector.

A windower is not thread-safe: feed it from one scraping loop.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

import numpy as np
from numpy.typing import ArrayLike, NDArray

from sit.windows import DEFAULT_PROBS, WindowSummary

__all__ = ["Histogram", "HistogramWindower", "histogram_quantile", "parse_histogram"]

_LINE = re.compile(r"^(?P<name>[a-zA-Z_:][a-zA-Z0-9_:]*)(?:\{(?P<labels>.*)\})?\s+(?P<value>\S+)")
_LABEL = re.compile(r'(?P<key>[a-zA-Z_][a-zA-Z0-9_]*)="(?P<val>(?:[^"\\]|\\.)*)"')
_START_METRIC = "process_start_time_seconds"

#: A series is identified by its labels other than ``le``, sorted.
SeriesKey = tuple[tuple[str, str], ...]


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


def _fmt(key: SeriesKey) -> str:
    return "{" + ",".join(f'{k}="{v}"' for k, v in key) + "}"


@dataclass
class _Raw:
    buckets: dict[float, float] = field(default_factory=dict)
    total: float = 0.0
    count: float = 0.0


def _parse_series(
    text: str, metric: str, select: Callable[[dict[str, str]], bool] | None
) -> dict[SeriesKey, Histogram]:
    """Every series of histogram ``metric`` whose labels pass ``select``, each validated."""
    raw: dict[SeriesKey, _Raw] = {}
    names = {f"{metric}_bucket", f"{metric}_sum", f"{metric}_count"}
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        m = _LINE.match(line.strip())
        if not m or m["name"] not in names:
            continue
        name, labels = m["name"], _labels(m["labels"])
        series_labels = {k: v for k, v in labels.items() if k != "le"}
        if select is not None and not select(series_labels):
            continue
        value = float(m["value"])
        if not (math.isfinite(value) and value >= 0):
            raise ValueError(
                f"{name}{_fmt(tuple(sorted(labels.items())))} is {m['value']}: histogram values "
                "must be finite and non-negative (damaged scrape)"
            )
        s = raw.setdefault(tuple(sorted(series_labels.items())), _Raw())
        if name == f"{metric}_bucket":
            le = labels.get("le")
            if le is None:
                continue
            edge = math.inf if le in ("+Inf", "Inf", "inf") else float(le)
            if math.isnan(edge):
                raise ValueError(f"bucket bound le={le!r} is not a number")
            s.buckets[edge] = s.buckets.get(edge, 0.0) + value
        elif name == f"{metric}_sum":
            s.total += value
        else:
            s.count += value
    if not any(s.buckets for s in raw.values()):
        raise KeyError(f"histogram {metric!r} not found")
    out: dict[SeriesKey, Histogram] = {}
    for key, s in raw.items():
        if not s.buckets:
            raise ValueError(f"series {_fmt(key)} of {metric!r} has no buckets")
        edges = np.asarray(sorted(s.buckets), dtype=float)
        cum = np.asarray([s.buckets[e] for e in edges], dtype=float)
        if not math.isinf(edges[-1]):
            raise ValueError(f"histogram series {_fmt(key)} has no +Inf bucket")
        if np.any(np.diff(cum) < 0):
            raise ValueError(
                f"cumulative bucket counts of series {_fmt(key)} decrease with the bound: the "
                "scrape is damaged"
            )
        if not math.isclose(cum[-1], s.count, rel_tol=1e-9, abs_tol=1e-9):
            raise ValueError(
                f"the +Inf bucket ({cum[-1]:g}) differs from _count ({s.count:g}) in series "
                f"{_fmt(key)}"
            )
        out[key] = Histogram(edges, cum, s.total, s.count)
    return out


def _check_layouts(series: dict[SeriesKey, Histogram]) -> None:
    layouts = {tuple(h.upper.tolist()) for h in series.values()}
    if len(layouts) > 1:
        raise ValueError(
            "series with different bucket layouts cannot be summed (their summed cumulative "
            "counts can decrease with the bound): narrow the series with select"
        )


def parse_histogram(
    text: str, metric: str, select: Callable[[dict[str, str]], bool] | None = None
) -> Histogram:
    """Sum all series of histogram ``metric`` whose labels pass ``select``.

    Every series is validated first (see the module documentation), and all must share one bucket
    layout."""
    series = _parse_series(text, metric, select)
    _check_layouts(series)
    hs = list(series.values())
    cum = np.sum([h.cumulative for h in hs], axis=0)
    return Histogram(hs[0].upper, cum, float(sum(h.total for h in hs)),
                     float(sum(h.count for h in hs)))  # fmt: skip


def _start_lines(text: str) -> list[tuple[dict[str, str], float]]:
    out = []
    for line in text.splitlines():
        if not line.startswith(_START_METRIC):
            continue
        m = _LINE.match(line.strip())
        if not m or m["name"] != _START_METRIC:
            continue
        try:
            v = float(m["value"])
        except ValueError:
            continue
        if math.isfinite(v):
            out.append((_labels(m["labels"]), v))
    return out


def _start_for(key: SeriesKey, lines: list[tuple[dict[str, str], float]]) -> float | None:
    """The start time of the process behind a series: the most specific start-time line whose
    labels are a subset of the series' labels; None if there is none, or if it is ambiguous."""
    labels = dict(key)
    match = [(len(lab), v) for lab, v in lines if all(labels.get(k) == x for k, x in lab.items())]
    if not match:
        return None
    best = max(n for n, _ in match)
    values = {v for n, v in match if n == best}
    return values.pop() if len(values) == 1 else None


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


@dataclass
class _Plan:
    """What one scrape changes, computed before anything is changed."""

    windows: list[WindowSummary]
    baseline: dict[SeriesKey, Histogram] | None  #: None: keep the old baseline (skipped scrape)
    starts: dict[SeriesKey, float | None]
    t: float
    t0: float | None
    slot: int
    resets: int = 0
    missed: int = 0
    new_series: int = 0
    layout_changes: int = 0
    rebaseline: bool = False


class HistogramWindower:
    """Difference successive scrapes of one histogram into window summaries.

    Counters for monitoring the monitor: ``resets`` (series resets detected), ``missed_intervals``
    (empty windows emitted for skipped intervals), ``rebaselines`` (scrapes adopted without a
    window: a non-increasing time, or :meth:`rebaseline`), ``skipped_scrapes`` (scrapes in the slot
    of the previous one), ``new_series`` (series first seen after the first scrape) and
    ``layout_changes`` (restarts that changed a series' bucket layout).
    """

    def __init__(
        self,
        metric: str,
        probs: Sequence[float] = DEFAULT_PROBS,
        select: Callable[[dict[str, str]], bool] | None = None,
        width: float | None = None,
        max_missed: int = 100_000,
    ) -> None:
        if width is not None and not (math.isfinite(width) and width > 0):
            raise ValueError("width must be positive")
        if isinstance(max_missed, bool) or not isinstance(max_missed, int) or max_missed < 0:
            raise ValueError("max_missed must be a non-negative integer")
        self.metric = metric
        self.probs = tuple(float(p) for p in probs)
        self.select = select
        self.width = width
        self.max_missed = max_missed
        self._baseline: dict[SeriesKey, Histogram] | None = None
        self._starts: dict[SeriesKey, float | None] = {}
        self._prev_t: float | None = None
        self._t0: float | None = None
        self._slot = 0  #: slot of the baseline scrape (with ``width``)
        self._index = 0
        self.resets = 0
        self.missed_intervals = 0
        self.rebaselines = 0
        self.skipped_scrapes = 0
        self.new_series = 0
        self.layout_changes = 0

    def scrape(self, t: float, text: str) -> WindowSummary | None:
        """Ingest a scrape taken at time ``t``; return the window since the previous scrape.

        A scrape that covers several intervals is refused before anything changes: pass the same
        scrape to :meth:`scrape_windows`, which returns the empty windows too."""
        plan = self._plan(t, text)
        if len(plan.windows) > 1:
            raise ValueError(
                f"the scrape at {t} covers {len(plan.windows)} intervals (a scrape was missed): "
                "pass it to scrape_windows, which returns the empty windows too (nothing was "
                "changed)"
            )
        self._commit(plan)
        return plan.windows[0] if plan.windows else None

    def scrape_windows(self, t: float, text: str) -> list[WindowSummary]:
        """Ingest a scrape taken at time ``t``; return every window it closes, oldest first.

        Without ``width`` that is one window per scrape (none for the first). With ``width``,
        ``k`` slots since the previous scrape give ``k - 1`` empty windows followed by one
        window holding every request completed since that scrape; a scrape in the same slot as
        the previous one gives none."""
        plan = self._plan(t, text)
        self._commit(plan)
        return plan.windows

    def rebaseline(self, t: float, text: str) -> None:
        """Adopt a scrape as the new previous scrape without emitting a window: after a forward
        clock step or an outage longer than ``max_missed`` intervals, or to accept a bucket layout
        that changed without a detectable restart. Window indices continue."""
        series = _parse_series(text, self.metric, self.select)
        _check_layouts(series)
        self._commit(self._rebaseline_plan(t, series, _start_lines(text)))

    # -- internals -----------------------------------------------------------------------------

    def _rebaseline_plan(
        self,
        t: float,
        series: dict[SeriesKey, Histogram],
        lines: list[tuple[dict[str, str], float]],
    ) -> _Plan:
        if not math.isfinite(t):
            raise ValueError("scrape time must be finite")
        first = self._baseline is None
        t0 = None if self.width is None else t - self._slot * self.width
        return _Plan([], series, {k: _start_for(k, lines) for k in series}, t, t0, self._slot,
                     rebaseline=not first)  # fmt: skip

    def _plan(self, t: float, text: str) -> _Plan:
        if not math.isfinite(t):
            raise ValueError("scrape time must be finite")
        series = _parse_series(text, self.metric, self.select)  # validated before anything changes
        _check_layouts(series)
        lines = _start_lines(text)
        prev, prev_t = self._baseline, self._prev_t
        if prev is None or prev_t is None or t <= prev_t:
            # The first scrape, or a time that did not increase: adopt it, emit nothing.
            return self._rebaseline_plan(t, series, lines)
        starts = {k: _start_for(k, lines) for k in series}
        w = self.width
        if w is None:
            steps, slot = 1, self._slot + 1
        else:
            assert self._t0 is not None
            slot = round((t - self._t0) / w)
            steps = slot - self._slot
            if steps <= 0:  # the same slot as the previous scrape: keep the old baseline
                return _Plan([], None, {}, prev_t, self._t0, self._slot)
            if steps - 1 > self.max_missed:
                raise ValueError(
                    f"the scrape at {t} is {steps - 1} intervals after the previous one at "
                    f"{prev_t}, more than max_missed={self.max_missed}: is the clock in the right "
                    "unit? After a clock step or a long outage call rebaseline(t, text) or start a "
                    "new windower and detector (nothing was changed)"
                )
        cum: NDArray[np.float64] | None = None
        upper: NDArray[np.float64] | None = None
        total = n = 0.0
        resets = new = layouts = 0
        for key, h in series.items():
            old = prev.get(key)
            if old is None:  # first seen: its earlier counts cannot be placed in time
                new += 1
                continue
            start, old_start = starts[key], self._starts.get(key)
            same = h.upper.shape == old.upper.shape and bool(np.array_equal(h.upper, old.upper))
            restarted = start is not None and old_start is not None and start != old_start
            fell = h.count < old.count or h.total < old.total
            if same:
                fell = fell or bool(np.any(h.cumulative < old.cumulative))
            if restarted or fell:  # a restarted server: its counts are all since the restart
                resets += 1
                layouts += int(not same)
                d_cum, d_total, d_n = h.cumulative, h.total, h.count
            elif not same:
                raise ValueError(
                    f"the bucket layout of series {_fmt(key)} changed without a detectable "
                    "restart: call rebaseline(t, text) to adopt it (nothing was changed)"
                )
            else:
                d_cum = h.cumulative - old.cumulative
                d_total, d_n = h.total - old.total, h.count - old.count
                if np.any(np.diff(d_cum) < 0):
                    raise ValueError(
                        f"the increase of series {_fmt(key)} since the previous scrape is not a "
                        "valid histogram (a damaged scrape; nothing was changed)"
                    )
            if cum is None:
                cum, upper = d_cum.astype(float), h.upper
            else:
                cum = cum + d_cum
            total += d_total
            n += d_n
        nan_q = tuple(math.nan for _ in self.probs)
        if w is None:
            t_starts = [prev_t]
        else:
            assert self._t0 is not None
            t_starts = [self._t0 + (self._slot + j) * w for j in range(steps)]
        windows = [WindowSummary(self._index + j, t_starts[j], 0, self.probs, nan_q, math.nan)
                   for j in range(steps - 1)]  # fmt: skip
        qs = nan_q
        if n > 0 and cum is not None and upper is not None:
            qs = tuple(histogram_quantile(p, upper, cum) for p in self.probs)
        windows.append(WindowSummary(self._index + steps - 1, t_starts[-1], round(n), self.probs,
                                     qs, total / n if n > 0 else math.nan))  # fmt: skip
        return _Plan(windows, series, starts, t, self._t0, slot, resets=resets, missed=steps - 1,
                     new_series=new, layout_changes=layouts)  # fmt: skip

    def _commit(self, plan: _Plan) -> None:
        if plan.baseline is None:
            self.skipped_scrapes += 1
            return
        self._baseline, self._starts = plan.baseline, plan.starts
        self._prev_t, self._t0, self._slot = plan.t, plan.t0, plan.slot
        self._index += len(plan.windows)
        self.resets += plan.resets
        self.missed_intervals += plan.missed
        self.new_series += plan.new_series
        self.layout_changes += plan.layout_changes
        self.rebaselines += int(plan.rebaseline)
