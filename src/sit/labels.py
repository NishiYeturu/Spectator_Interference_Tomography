"""Ground-truth labels: breaches, window classes and breach episodes.

Definitions follow ``docs/GUARANTEE.md`` section 1 exactly. Labels are computed from the measured
latencies alone, never from detector output, so they cannot leak detector behaviour.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum

import numpy as np
from numpy.typing import ArrayLike, NDArray

__all__ = [
    "Episode",
    "WindowClass",
    "breach_indicator",
    "episodes",
    "window_classes",
]

BoolArray = NDArray[np.bool_]
IntArray = NDArray[np.int64]


class WindowClass(IntEnum):
    NORMAL = 0  #: determined, no breach now or in the next H windows
    PRE_BREACH = 1  #: not in breach, a breach occurs within the next H windows
    IN_BREACH = 2  #: p95 above the SLO in this window
    UNDETERMINED = 3  #: fewer than n_min requests completed
    UNLABELED = 4  #: no breach ahead, but an undetermined window in the horizon


def breach_indicator(
    p95: ArrayLike, n: ArrayLike, slo: float, n_min: int
) -> tuple[BoolArray, BoolArray]:
    """Return ``(breach, determined)`` per window.

    A window is determined when it has at least ``n_min`` completed requests; it is in breach when
    it is determined and its p95 exceeds ``slo``.
    """
    p = np.asarray(p95, dtype=float)
    cnt = np.asarray(n)
    determined = (cnt >= n_min) & np.isfinite(p)
    breach = determined & (p > slo)
    return breach, determined


def window_classes(breach: ArrayLike, determined: ArrayLike, horizon: int) -> IntArray:
    """Classify each window as normal, pre-breach, in-breach, undetermined or unlabeled.

    Windows within ``horizon`` of the end of the series have an unobserved horizon and are
    unlabeled unless they are in breach, pre-breach or undetermined.
    """
    if horizon < 1:
        raise ValueError("horizon must be at least 1")
    b = np.asarray(breach, dtype=bool)
    d = np.asarray(determined, dtype=bool)
    num = len(b)
    out = np.full(num, WindowClass.UNLABELED, dtype=np.int64)
    for t in range(num):
        if not d[t]:
            out[t] = WindowClass.UNDETERMINED
            continue
        if b[t]:
            out[t] = WindowClass.IN_BREACH
            continue
        ahead_b = b[t + 1 : t + 1 + horizon]
        ahead_d = d[t + 1 : t + 1 + horizon]
        if ahead_b.any():
            out[t] = WindowClass.PRE_BREACH
        elif len(ahead_d) == horizon and ahead_d.all():
            out[t] = WindowClass.NORMAL
        else:
            out[t] = WindowClass.UNLABELED
    return out


@dataclass(frozen=True)
class Episode:
    """A run of breach windows, possibly merged across short gaps."""

    onset: int  #: index of the first breach window
    end: int  #: index of the last breach window (inclusive)
    eligible: bool  #: the ``horizon`` windows before onset are observed, determined and clean


def episodes(
    breach: ArrayLike, determined: ArrayLike, horizon: int, merge_gap: int | None = None
) -> list[Episode]:
    """Group breach windows into episodes.

    Runs of breach windows separated by fewer than ``merge_gap`` non-breach windows are merged
    (default ``merge_gap = horizon``). An episode is *eligible* for early-warning scoring when the
    ``horizon`` windows before its onset exist and are determined and not in breach.
    """
    b = np.asarray(breach, dtype=bool)
    d = np.asarray(determined, dtype=bool)
    gap = horizon if merge_gap is None else merge_gap
    runs: list[list[int]] = []
    t = 0
    num = len(b)
    while t < num:
        if b[t]:
            s = t
            while t + 1 < num and b[t + 1]:
                t += 1
            runs.append([s, t])
        t += 1
    merged: list[list[int]] = []
    for s, e in runs:
        if merged and s - merged[-1][1] - 1 < gap:
            merged[-1][1] = e
        else:
            merged.append([s, e])
    out: list[Episode] = []
    for s, e in merged:
        pre = slice(s - horizon, s)
        eligible = s - horizon >= 0 and bool(d[pre].all()) and not bool(b[pre].any())
        out.append(Episode(onset=s, end=e, eligible=eligible))
    return out
