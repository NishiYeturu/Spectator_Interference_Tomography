"""Classical baseline detectors on the same streaming interface as SIT.

Every baseline turns the per-window p95 into a score; all of them see the same windows and are
calibrated by the same rules (``sit.calibrate``), so differences in recall at a matched
false-alarm rate come from the score, not from thresholding. Each also has a *native* threshold
— the default a practitioner would use without calibration — for the "uncalibrated" comparison.

The monitored series is the level ``l_t = log(p95_t / SLO)`` (forward-filled across undetermined
windows), standardised where a method needs it with the mean and standard deviation of ``l`` on
the training runs' normal windows.

| name | score | native threshold |
|---|---|---|
| ``static`` | ``l_t`` | ``log(0.8)`` (warn at 80% of the SLO) |
| ``zscore`` | ``(l_t - mean_k) / sd_k`` over the last ``k`` windows | 3 |
| ``ewma`` | EWMA of standardised ``l`` | ``3 * sqrt(lam / (2 - lam))`` |
| ``cusum`` | one-sided CUSUM of standardised ``l`` with slack ``k`` | 5 |
| ``page-hinkley`` | Page-Hinkley statistic of standardised ``l`` | 25 |
| ``holt`` | Holt linear-trend forecast of ``max_{h<=H} l_{t+h}`` | 0 (forecast breach) |
| ``gbt`` | gradient-boosted forecast of ``max_{h<=H} l_{t+h}`` from level lags | 0 |
"""

from __future__ import annotations

import math
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from numpy.typing import NDArray

from sit.features import FeatureConfig, FeatureState, feature_matrix
from sit.labels import WindowClass, breach_indicator, window_classes
from sit.models import ScoreModel, ScoreStream, horizon_max_target
from sit.windows import WindowSeries, WindowSummary

__all__ = [
    "CUSUM",
    "EWMAChart",
    "GBTForecast",
    "HoltForecast",
    "PageHinkley",
    "StaticLevel",
    "ZScore",
    "level_series",
]

FloatArray = NDArray[np.float64]


def level_series(series: WindowSeries, slo: float, n_min: int) -> FloatArray:
    """``log(p95/SLO)`` per window, NaN where undetermined (no forward fill)."""
    p95 = series.quantile(0.95)
    ok = (series.n >= n_min) & np.isfinite(p95)
    out = np.full(len(series), np.nan)
    out[ok] = np.log(np.maximum(p95[ok], 1e-3 * slo) / slo)
    return out


class _LevelStream(ScoreStream):
    """Shared plumbing: compute the forward-filled level, then a method-specific statistic."""

    def __init__(self, slo: float, n_min: int) -> None:
        self.slo = slo
        self.n_min = n_min
        self.last = math.nan

    def level(self, w: WindowSummary) -> float:
        p95 = w.quantile(0.95)
        if w.n >= self.n_min and math.isfinite(p95):
            self.last = math.log(max(p95, 1e-3 * self.slo) / self.slo)
        return self.last

    def update(self, w: WindowSummary) -> float:
        x = self.level(w)
        if not math.isfinite(x):
            return math.nan
        return self.step(x)

    def step(self, x: float) -> float:  # pragma: no cover - abstract
        raise NotImplementedError


@dataclass
class _Baseline(ScoreModel):
    slo: float
    horizon: int
    n_min: int = 20
    name: str = "baseline"
    mu: float = field(default=0.0, init=False)
    sd: float = field(default=1.0, init=False)

    def _normal_levels(self, train: Sequence[WindowSeries]) -> FloatArray:
        vals: list[FloatArray] = []
        for s in train:
            lvl = level_series(s, self.slo, self.n_min)
            b, d = breach_indicator(s.quantile(0.95), s.n, self.slo, self.n_min)
            cls = window_classes(b, d, self.horizon)
            vals.append(lvl[cls == WindowClass.NORMAL])
        out: FloatArray = np.concatenate(vals) if vals else np.zeros(0)
        finite: FloatArray = out[np.isfinite(out)]
        return finite

    def fit(self, train: Sequence[WindowSeries]) -> None:
        x = self._normal_levels(train)
        if x.size >= 2:
            self.mu = float(x.mean())
            self.sd = float(max(x.std(), 1e-6))

    def native_threshold(self) -> float:
        raise NotImplementedError

    def required_levels(self) -> tuple[float, ...]:
        return (0.95,)  # the level from each window's p95

    def config(self) -> dict[str, Any]:
        return {}


class _StaticStream(_LevelStream):
    def step(self, x: float) -> float:
        return x


@dataclass
class StaticLevel(_Baseline):
    """Alarm when the current p95 is close to the SLO."""

    name: str = "static"

    def stream(self) -> ScoreStream:
        return _StaticStream(self.slo, self.n_min)

    def native_threshold(self) -> float:
        return math.log(0.8)


class _ZStream(_LevelStream):
    def __init__(
        self, slo: float, n_min: int, k: int, history: str = "determined", sd_floor: float = 0.01
    ) -> None:
        super().__init__(slo, n_min)
        if history not in ("determined", "all"):
            raise ValueError("history must be 'determined' or 'all'")
        self.hist: deque[float] = deque(maxlen=k)
        self.history, self.sd_floor = history, float(sd_floor)
        self.z = 0.0

    def update(self, w: WindowSummary) -> float:
        p95 = w.quantile(0.95)
        fresh = w.n >= self.n_min and math.isfinite(p95)
        x = self.level(w)
        if not math.isfinite(x):
            return math.nan
        if self.history == "determined" and not fresh:
            return self.z  # a forward-filled level is not a new observation: repeat the last z
        return self.step(x)

    def step(self, x: float) -> float:
        h = self.hist
        if len(h) >= 3:
            arr = np.asarray(h)
            z = (x - float(arr.mean())) / max(float(arr.std()), self.sd_floor)
        else:
            z = 0.0
        h.append(x)
        self.z = z
        return z


@dataclass
class ZScore(_Baseline):
    """Rolling z-score of the level against its last ``window`` observations.

    ``history="determined"`` (the default) keeps only determined windows in the rolling history,
    and the standard deviation is floored at ``sd_floor`` (log units; 0.01 is a 1% change of the
    p95). The registered v0.1/v0.2 analyses pin ``history="all", sd_floor=1e-6``
    (``experiments/registry.py``): there, three or more undetermined windows in a row fill the
    history with the same forward-filled level, the standard deviation collapses to the floor and
    the score reaches 1e5 or more, which also stretches a tracker's score range (remediation
    finding N16, ``docs/REMEDIATION.md``). Kept for reproducing the registered results only.
    """

    window: int = 12
    name: str = "zscore"
    history: str = "determined"
    sd_floor: float = 0.01

    def __setstate__(self, state: dict[str, Any]) -> None:
        # Detectors pickled before these fields existed ran the registered behaviour.
        state.setdefault("history", "all")
        state.setdefault("sd_floor", 1e-6)
        self.__dict__.update(state)

    def stream(self) -> ScoreStream:
        return _ZStream(self.slo, self.n_min, self.window, self.history, self.sd_floor)

    def native_threshold(self) -> float:
        return 3.0

    def config(self) -> dict[str, Any]:
        return {"window": self.window}


class _EWMAStream(_LevelStream):
    def __init__(self, slo: float, n_min: int, mu: float, sd: float, lam: float) -> None:
        super().__init__(slo, n_min)
        self.mu, self.sd, self.lam = mu, sd, lam
        self.z = 0.0

    def step(self, x: float) -> float:
        self.z = self.lam * (x - self.mu) / self.sd + (1 - self.lam) * self.z
        return self.z


@dataclass
class EWMAChart(_Baseline):
    """EWMA control chart (Roberts 1959) of the standardised level."""

    lam: float = 0.3
    name: str = "ewma"

    def stream(self) -> ScoreStream:
        return _EWMAStream(self.slo, self.n_min, self.mu, self.sd, self.lam)

    def native_threshold(self) -> float:
        return 3.0 * math.sqrt(self.lam / (2.0 - self.lam))

    def config(self) -> dict[str, Any]:
        return {"lam": self.lam}


class _CUSUMStream(_LevelStream):
    def __init__(self, slo: float, n_min: int, mu: float, sd: float, k: float) -> None:
        super().__init__(slo, n_min)
        self.mu, self.sd, self.k = mu, sd, k
        self.c = 0.0

    def step(self, x: float) -> float:
        self.c = max(0.0, self.c + (x - self.mu) / self.sd - self.k)
        return self.c


@dataclass
class CUSUM(_Baseline):
    """One-sided upper CUSUM (Page 1954) of the standardised level with slack ``k``."""

    k: float = 0.5
    name: str = "cusum"

    def stream(self) -> ScoreStream:
        return _CUSUMStream(self.slo, self.n_min, self.mu, self.sd, self.k)

    def native_threshold(self) -> float:
        return 5.0

    def config(self) -> dict[str, Any]:
        return {"k": self.k}


class _PHStream(_LevelStream):
    def __init__(
        self, slo: float, n_min: int, mu: float, sd: float, delta: float, fading: float
    ) -> None:
        super().__init__(slo, n_min)
        self.mu, self.sd, self.delta, self.fading = mu, sd, delta, fading
        self.mean = 0.0
        self.count = 0.0
        self.m = 0.0
        self.m_min = 0.0

    def step(self, x: float) -> float:
        z = (x - self.mu) / self.sd
        self.count = self.fading * self.count + 1.0
        self.mean += (z - self.mean) / self.count
        self.m = self.fading * self.m + (z - self.mean - self.delta)
        self.m_min = min(self.m_min, self.m)
        return self.m - self.m_min


@dataclass
class PageHinkley(_Baseline):
    """Page-Hinkley test (Page 1954; Hinkley 1971) with a fading mean."""

    delta: float = 0.1
    fading: float = 0.99
    name: str = "page-hinkley"

    def stream(self) -> ScoreStream:
        return _PHStream(self.slo, self.n_min, self.mu, self.sd, self.delta, self.fading)

    def native_threshold(self) -> float:
        return 25.0

    def config(self) -> dict[str, Any]:
        return {"delta": self.delta, "fading": self.fading}


class _HoltStream(_LevelStream):
    def __init__(self, slo: float, n_min: int, a: float, b: float, horizon: int) -> None:
        super().__init__(slo, n_min)
        self.a, self.b, self.horizon = a, b, horizon
        self.lvl = math.nan
        self.trend = 0.0

    def step(self, x: float) -> float:
        if not math.isfinite(self.lvl):
            self.lvl = x
        else:
            prev = self.lvl
            self.lvl = self.a * x + (1 - self.a) * (self.lvl + self.trend)
            self.trend = self.b * (self.lvl - prev) + (1 - self.b) * self.trend
        return self.lvl + max(self.trend, self.horizon * self.trend)


@dataclass
class HoltForecast(_Baseline):
    """Holt (1957) linear-trend smoothing; score = forecast max over the horizon."""

    a: float = 0.4
    b: float = 0.1
    name: str = "holt"

    def stream(self) -> ScoreStream:
        return _HoltStream(self.slo, self.n_min, self.a, self.b, self.horizon)

    def native_threshold(self) -> float:
        return 0.0

    def config(self) -> dict[str, Any]:
        return {"a": self.a, "b": self.b}


class _GBTStream(ScoreStream):
    def __init__(self, feat: FeatureState, model: Any) -> None:
        self.feat = feat
        self.model = model

    def update(self, w: WindowSummary) -> float:
        f = self.feat.update(w)
        if not np.all(np.isfinite(f)):
            return math.nan
        return float(self.model.predict(f.reshape(1, -1))[0])


@dataclass
class GBTForecast(_Baseline):
    """Gradient-boosted trees forecasting ``max_{h<=H} l_{t+h}`` from level-only lag features."""

    max_depth: int = 3
    learning_rate: float = 0.1
    max_iter: int = 200
    seed: int = 0
    name: str = "gbt"
    _model: Any = field(default=None, init=False, repr=False)

    def _features(self) -> FeatureConfig:
        return FeatureConfig(slo=self.slo, n_min=self.n_min, use_spread=False, lags=6)

    def required_levels(self) -> tuple[float, ...]:
        f = self._features()  # its feature state reads the spread levels too
        return (f.p_level, f.p_lo, f.p_hi)

    def fit(self, train: Sequence[WindowSeries]) -> None:
        super().fit(train)
        from sklearn.ensemble import HistGradientBoostingRegressor

        fc = self._features()
        xs, ys = [], []
        for s in train:
            x = feature_matrix(s, fc)
            y = horizon_max_target(level_series(s, self.slo, self.n_min), self.horizon)
            ok = np.all(np.isfinite(x), axis=1) & np.isfinite(y)
            xs.append(x[ok])
            ys.append(y[ok])
        model = HistGradientBoostingRegressor(
            max_depth=self.max_depth,
            learning_rate=self.learning_rate,
            max_iter=self.max_iter,
            random_state=self.seed,
        )
        model.fit(np.vstack(xs), np.concatenate(ys))
        self._model = model

    def stream(self) -> ScoreStream:
        if self._model is None:
            raise RuntimeError("model is not fitted")
        return _GBTStream(FeatureState(self._features()), self._model)

    def score_series(self, series: WindowSeries) -> FloatArray:
        """The stream's scores in one ``predict`` call instead of one per window.

        The features are the stream's own (:func:`feature_matrix` runs the same causal
        :class:`FeatureState`), and tree ensembles score each row independently in a fixed order
        of trees, so the result equals the streaming scores exactly
        (``tests/test_baselines.py``); only the per-call overhead is gone.
        """
        if self._model is None:
            raise RuntimeError("model is not fitted")
        x = feature_matrix(series, self._features())
        out = np.full(len(x), np.nan)
        ok = np.all(np.isfinite(x), axis=1)
        if ok.any():
            out[ok] = self._model.predict(x[ok])
        return out

    def native_threshold(self) -> float:
        return 0.0

    def config(self) -> dict[str, Any]:
        return {
            "max_depth": self.max_depth,
            "learning_rate": self.learning_rate,
            "max_iter": self.max_iter,
        }
