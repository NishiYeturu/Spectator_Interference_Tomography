"""Score models: map a stream of window summaries to an alarm score (higher = more alarming).

Every model follows the same two-step interface so detectors, baselines and ablations are
interchangeable in the evaluation harness:

1. ``fit(train_series)`` learns parameters from training runs (no-op for unlearned scores);
2. ``stream()`` returns a fresh per-run state whose ``update(window)`` returns the score at the
   end of that window, using only the past.

SIT's models:

- :class:`SITForecast` (primary): a ridge forecaster of the horizon-maximum log p95/SLO ratio from
  causal level *and* spread features. Its score is the forecast itself.
- :class:`SpreadEWMA`: the original "pre-tail" score, an EWMA of the normalised p90 - p75 spread.
- ``SITForecast(use_spread=False)`` is the matched level-only ablation.
"""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass, field, replace

import numpy as np
from numpy.typing import NDArray

from sit.features import FeatureConfig, FeatureState, feature_matrix
from sit.windows import WindowSeries, WindowSummary

__all__ = [
    "SITForecast",
    "ScoreModel",
    "ScoreStream",
    "SpreadEWMA",
    "horizon_max_target",
    "ridge_fit",
]

FloatArray = NDArray[np.float64]


class ScoreStream(ABC):
    @abstractmethod
    def update(self, w: WindowSummary) -> float: ...


class ScoreModel(ABC):
    name: str = "model"

    def fit(self, train: Sequence[WindowSeries]) -> None:  # noqa: B027 - optional
        """Learn parameters from training runs (default: nothing to learn)."""

    def required_levels(self) -> tuple[float, ...] | None:
        """The quantile levels a window must carry for this model's streams, or None when unknown.
        :class:`~sit.detector.Detector` refuses a window that lacks one before changing anything."""
        return None

    @abstractmethod
    def stream(self) -> ScoreStream: ...

    def score_series(self, series: WindowSeries) -> FloatArray:
        st = self.stream()
        return np.asarray([st.update(w) for w in series.summaries()], dtype=float)


def horizon_max_target(level: FloatArray, horizon: int) -> FloatArray:
    """``y_t = max(level[t+1 .. t+horizon])`` ignoring NaN; NaN when no valid value ahead."""
    n = len(level)
    out = np.full(n, np.nan)
    for t in range(n):
        ahead = level[t + 1 : t + 1 + horizon]
        ahead = ahead[np.isfinite(ahead)]
        if ahead.size:
            out[t] = float(np.max(ahead))
    return out


def ridge_fit(
    x: FloatArray, y: FloatArray, lam: float
) -> tuple[FloatArray, float, FloatArray, FloatArray]:
    """Closed-form ridge on standardised features. Returns ``(w, b, mean, scale)``."""
    mu = x.mean(axis=0)
    sd = x.std(axis=0)
    sd = np.where(sd > 1e-12, sd, 1.0)
    z = (x - mu) / sd
    ybar = float(y.mean())
    d = z.shape[1]
    w = np.linalg.solve(z.T @ z + lam * np.eye(d), z.T @ (y - ybar))
    return w, ybar, mu, sd


@dataclass
class _ForecastStream(ScoreStream):
    feat: FeatureState
    w: FloatArray
    b: float
    mu: FloatArray
    sd: FloatArray

    def update(self, wsum: WindowSummary) -> float:
        f = self.feat.update(wsum)
        if not np.all(np.isfinite(f)):
            return math.nan
        return float(((f - self.mu) / self.sd) @ self.w + self.b)


@dataclass
class SITForecast(ScoreModel):
    """Ridge forecaster of ``max_{h<=H} log(p95_{t+h} / T)`` from causal features."""

    features: FeatureConfig
    horizon: int
    ridge_lambda: float = 1.0
    name: str = "sit-forecast"
    _w: FloatArray | None = field(default=None, init=False, repr=False)
    _b: float = field(default=0.0, init=False, repr=False)
    _mu: FloatArray | None = field(default=None, init=False, repr=False)
    _sd: FloatArray | None = field(default=None, init=False, repr=False)

    def fit(self, train: Sequence[WindowSeries]) -> None:
        xs, ys = [], []
        level_cfg = replace(self.features, use_level=True, use_spread=False, lags=1)
        for s in train:
            x = feature_matrix(s, self.features)
            level = feature_matrix(s, level_cfg)[:, 0]  # current log(p95/T), forward-filled
            raw_level = np.where(s.n >= self.features.n_min, level, np.nan)
            y = horizon_max_target(raw_level, self.horizon)
            ok = np.all(np.isfinite(x), axis=1) & np.isfinite(y)
            xs.append(x[ok])
            ys.append(y[ok])
        x_all = np.vstack(xs)
        y_all = np.concatenate(ys)
        if len(y_all) < x_all.shape[1] + 2:
            raise ValueError("not enough training windows to fit the forecaster")
        self._w, self._b, self._mu, self._sd = ridge_fit(x_all, y_all, self.ridge_lambda)

    def required_levels(self) -> tuple[float, ...]:
        f = self.features
        return (f.p_level, f.p_lo, f.p_hi)

    @property
    def coefficients(self) -> dict[str, float]:
        if self._w is None:
            raise RuntimeError("model is not fitted")
        return dict(zip(self.features.names(), (float(v) for v in self._w), strict=True))

    def stream(self) -> ScoreStream:
        if self._w is None or self._mu is None or self._sd is None:
            raise RuntimeError("model is not fitted")
        return _ForecastStream(FeatureState(self.features), self._w, self._b, self._mu, self._sd)


@dataclass
class _EWMAStream(ScoreStream):
    feat: FeatureState
    index: int

    def update(self, wsum: WindowSummary) -> float:
        f = self.feat.update(wsum)
        return float(f[self.index])


@dataclass
class SpreadEWMA(ScoreModel):
    """EWMA of the normalised inter-quantile spread (the original pre-tail signal)."""

    features: FeatureConfig
    name: str = "sit-spread"

    def __post_init__(self) -> None:
        self.features = replace(self.features, use_level=False, use_spread=True)

    def required_levels(self) -> tuple[float, ...]:
        f = self.features
        return (f.p_level, f.p_lo, f.p_hi)

    def stream(self) -> ScoreStream:
        idx = self.features.names().index("spread_ewma")
        return _EWMAStream(FeatureState(self.features), idx)
