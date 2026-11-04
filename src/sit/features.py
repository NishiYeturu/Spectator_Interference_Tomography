"""Causal precursor features computed from window summaries.

All features at window ``t`` use only windows ``<= t``. Latency quantiles enter on a log scale
relative to the SLO, so features are dimensionless and comparable across services:

- level ``l_t = log(Q_t(0.95) / T)``: how close the p95 is to the SLO ``T`` (0 means at the SLO);
- spread ``r_t = log(max(Q_t(p_hi) - Q_t(p_lo), eps*b) / b)``: the inter-quantile spread
  (default p90 - p75, the "pre-tail" signal) relative to a robust baseline ``b``.

Undetermined windows (too few requests) carry the last valid value forward. Before the first
valid window the features are NaN and score models treat the window as non-alarming.
"""

from __future__ import annotations

import math
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from sit.windows import WindowSeries, WindowSummary

__all__ = ["FeatureConfig", "FeatureState", "feature_matrix", "ols_slope"]

FloatArray = NDArray[np.float64]


@dataclass(frozen=True)
class FeatureConfig:
    slo: float
    n_min: int = 20
    lags: int = 3
    ewma_lambda: float = 0.3
    slope_window: int = 6
    use_level: bool = True
    use_spread: bool = True
    p_level: float = 0.95
    p_hi: float = 0.9
    p_lo: float = 0.75
    spread_baseline: float | None = None
    eps: float = 1e-3

    def __post_init__(self) -> None:
        if self.slo <= 0:
            raise ValueError("slo must be positive")
        if not (self.use_level or self.use_spread):
            raise ValueError("at least one feature family must be enabled")
        if self.lags < 1 or self.slope_window < 2:
            raise ValueError("lags >= 1 and slope_window >= 2 are required")
        if not 0.0 < self.ewma_lambda <= 1.0:
            raise ValueError("ewma_lambda must be in (0, 1]")
        if not self.p_lo < self.p_hi:
            raise ValueError("p_lo must be below p_hi")

    @property
    def baseline(self) -> float:
        return self.spread_baseline if self.spread_baseline is not None else self.slo

    def names(self) -> list[str]:
        out: list[str] = []
        fams = (["level"] if self.use_level else []) + (["spread"] if self.use_spread else [])
        for fam in fams:
            out += [f"{fam}_lag{k}" for k in range(self.lags)]
            out += [f"{fam}_ewma", f"{fam}_slope"]
        return out


def ols_slope(values: Sequence[float]) -> float:
    """Least-squares slope of ``values`` against 0, 1, ..., len-1 (0.0 for fewer than 2)."""
    y = np.asarray(values, dtype=float)
    k = len(y)
    if k < 2:
        return 0.0
    x = np.arange(k, dtype=float) - (k - 1) / 2.0
    return float(np.dot(x, y - y.mean()) / np.dot(x, x))


class _Track:
    """Running state for one scalar feature family."""

    def __init__(self, lags: int, slope_window: int, lam: float) -> None:
        self.hist: deque[float] = deque(maxlen=max(lags, slope_window))
        self.lags = lags
        self.slope_window = slope_window
        self.lam = lam
        self.ewma = math.nan
        self.last = math.nan

    def push(self, value: float) -> None:
        if math.isfinite(value):
            self.last = value
        if not math.isfinite(self.last):
            return
        v = self.last
        self.hist.append(v)
        self.ewma = v if not math.isfinite(self.ewma) else self.lam * v + (1 - self.lam) * self.ewma

    def features(self) -> list[float]:
        if not self.hist:
            return [math.nan] * (self.lags + 2)
        h = list(self.hist)
        lagged = [h[-1 - k] if k < len(h) else h[0] for k in range(self.lags)]
        slope = ols_slope(h[-self.slope_window :])
        return [*lagged, self.ewma, slope]


class FeatureState:
    """Streaming feature extractor with O(lags + slope_window) memory."""

    def __init__(self, cfg: FeatureConfig) -> None:
        self.cfg = cfg
        self.reset()

    def reset(self) -> None:
        c = self.cfg
        self._level = _Track(c.lags, c.slope_window, c.ewma_lambda)
        self._spread = _Track(c.lags, c.slope_window, c.ewma_lambda)

    def _values(self, w: WindowSummary) -> tuple[float, float]:
        c = self.cfg
        if w.n < c.n_min:
            return math.nan, math.nan
        p95 = w.quantile(c.p_level)
        hi, lo = w.quantile(c.p_hi), w.quantile(c.p_lo)
        if not (math.isfinite(p95) and math.isfinite(hi) and math.isfinite(lo)):
            return math.nan, math.nan
        level = math.log(max(p95, c.eps * c.slo) / c.slo)
        b = c.baseline
        spread = math.log(max(hi - lo, c.eps * b) / b)
        return level, spread

    def update(self, w: WindowSummary) -> FloatArray:
        level, spread = self._values(w)
        self._level.push(level)
        self._spread.push(spread)
        feats: list[float] = []
        if self.cfg.use_level:
            feats += self._level.features()
        if self.cfg.use_spread:
            feats += self._spread.features()
        return np.asarray(feats, dtype=float)

    @property
    def current_level(self) -> float:
        return self._level.last


def feature_matrix(series: WindowSeries, cfg: FeatureConfig) -> FloatArray:
    """Run :class:`FeatureState` over a whole series (identical to streaming by construction)."""
    st = FeatureState(cfg)
    rows = [st.update(w) for w in series.summaries()]
    if not rows:
        return np.zeros((0, len(cfg.names())))
    return np.vstack(rows)
