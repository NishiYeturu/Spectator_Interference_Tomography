"""Evaluation metrics for early-warning detectors (definitions in ``docs/PROTOCOL.md``).

- **False-alarm rate**: alarms on normal windows / normal windows (guarantee target ``alpha``).
- **Early recall**: eligible breach episodes with at least one alarm in the ``horizon`` windows
  before onset / eligible episodes.
- **Lead time**: onset minus the first early alarm, in seconds.
- **Precision**: alarms on pre-breach windows / alarms on normal or pre-breach windows.
- **F1**: harmonic mean of early recall and precision.
- **Late detection**: an eligible episode first alarmed at or after onset, within the episode.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import asdict, dataclass

import numpy as np
from numpy.typing import ArrayLike
from scipy import stats

from sit.labels import Episode, WindowClass

__all__ = ["EpisodeResult", "RunMetrics", "evaluate_alarms", "f1", "wilson_interval"]


def wilson_interval(k: int, n: int, conf: float = 0.95) -> tuple[float, float]:
    """Wilson score interval for a binomial proportion (``(nan, nan)`` when ``n == 0``)."""
    if n <= 0:
        return math.nan, math.nan
    z = float(stats.norm.ppf(0.5 + conf / 2.0))
    p = k / n
    denom = 1.0 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    lo = 0.0 if k == 0 else max(0.0, center - half)
    hi = 1.0 if k == n else min(1.0, center + half)
    # Guard against rounding: the interval always contains the point estimate.
    return min(lo, p), max(hi, p)


def f1(recall: float, precision: float) -> float:
    """Harmonic mean; NaN if either input is undefined, 0 if both are zero."""
    if not (math.isfinite(recall) and math.isfinite(precision)):
        return math.nan
    if recall + precision == 0:
        return 0.0
    return 2 * recall * precision / (recall + precision)


@dataclass(frozen=True)
class EpisodeResult:
    onset: int
    end: int
    eligible: bool
    early: bool
    lead_windows: int  # 0 when not detected early
    late: bool
    late_delay_windows: int  # windows after onset of the first in-episode alarm (-1 if none)


@dataclass(frozen=True)
class RunMetrics:
    n_windows: int
    n_normal: int
    n_pre_breach: int
    n_in_breach: int
    n_episodes: int
    n_eligible: int
    fa_count: int
    fa_rate: float
    fa_lo: float
    fa_hi: float
    fa_per_hour: float
    early_detected: int
    alarms_pre_breach: int
    alarms_evaluable: int
    early_recall: float
    recall_lo: float
    recall_hi: float
    precision: float
    f1: float
    late_detected: int
    lead_median_s: float
    lead_q25_s: float
    lead_q75_s: float
    alarm_rate: float

    def as_dict(self) -> dict[str, float | int]:
        return asdict(self)


def evaluate_alarms(
    alarms: ArrayLike,
    classes: ArrayLike,
    episode_list: Sequence[Episode],
    horizon: int,
    width_s: float,
) -> tuple[RunMetrics, list[EpisodeResult]]:
    """Score one run's alarm sequence against its ground-truth labels."""
    a = np.asarray(alarms, dtype=bool)
    c = np.asarray(classes, dtype=np.int64)
    if a.shape != c.shape:
        raise ValueError("alarms and classes must have the same length")
    normal = c == WindowClass.NORMAL
    pre = c == WindowClass.PRE_BREACH
    inb = c == WindowClass.IN_BREACH
    n_normal = int(normal.sum())
    fa = int((a & normal).sum())
    fa_rate = fa / n_normal if n_normal else math.nan
    fa_lo, fa_hi = wilson_interval(fa, n_normal)
    hours = n_normal * width_s / 3600.0
    fa_per_hour = fa / hours if hours > 0 else math.nan
    tp_windows = int((a & pre).sum())
    denom = int((a & (pre | normal)).sum())
    precision = tp_windows / denom if denom else math.nan

    results: list[EpisodeResult] = []
    leads: list[int] = []
    for ep in episode_list:
        early = False
        lead = 0
        if ep.eligible:
            window = a[max(0, ep.onset - horizon) : ep.onset]
            hits = np.flatnonzero(window)
            if hits.size:
                early = True
                first = max(0, ep.onset - horizon) + int(hits[0])
                lead = ep.onset - first
                leads.append(lead)
        in_ep = np.flatnonzero(a[ep.onset : ep.end + 1])
        late = (not early) and in_ep.size > 0
        delay = int(in_ep[0]) if in_ep.size else -1
        results.append(EpisodeResult(ep.onset, ep.end, ep.eligible, early, lead, late, delay))
    eligible = [r for r in results if r.eligible]
    n_elig = len(eligible)
    detected = sum(r.early for r in eligible)
    recall = detected / n_elig if n_elig else math.nan
    r_lo, r_hi = wilson_interval(detected, n_elig)
    lead_s = np.asarray(leads, dtype=float) * width_s
    if lead_s.size:
        q25, med, q75 = (float(v) for v in np.percentile(lead_s, [25, 50, 75]))
    else:
        q25 = med = q75 = math.nan
    metrics = RunMetrics(
        n_windows=len(a),
        n_normal=n_normal,
        n_pre_breach=int(pre.sum()),
        n_in_breach=int(inb.sum()),
        n_episodes=len(results),
        n_eligible=n_elig,
        fa_count=fa,
        fa_rate=fa_rate,
        fa_lo=fa_lo,
        fa_hi=fa_hi,
        fa_per_hour=fa_per_hour,
        early_detected=detected,
        alarms_pre_breach=tp_windows,
        alarms_evaluable=denom,
        early_recall=recall,
        recall_lo=r_lo,
        recall_hi=r_hi,
        precision=precision,
        f1=f1(recall, precision),
        late_detected=sum(r.late for r in eligible),
        lead_median_s=med,
        lead_q25_s=q25,
        lead_q75_s=q75,
        alarm_rate=float(a.mean()) if len(a) else math.nan,
    )
    return metrics, results
