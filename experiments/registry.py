"""Methods and hyperparameter grids, exactly as in docs/PROTOCOL.md section 4."""

from __future__ import annotations

import itertools
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

from sit.baselines import (
    CUSUM,
    EWMAChart,
    GBTForecast,
    HoltForecast,
    PageHinkley,
    StaticLevel,
    ZScore,
)
from sit.features import FeatureConfig
from sit.labels import WindowClass, breach_indicator, window_classes
from sit.models import ScoreModel, SITForecast, SpreadEWMA
from sit.windows import WindowSeries


@dataclass(frozen=True)
class Method:
    name: str
    grid: list[dict[str, Any]]
    build: Callable[[dict[str, Any], float, int, int], ScoreModel]
    native: Callable[[ScoreModel, Sequence[WindowSeries], float, int, int], float]
    stochastic: bool = False


def _grid(**axes: Sequence[Any]) -> list[dict[str, Any]]:
    keys = list(axes)
    return [dict(zip(keys, vals, strict=True)) for vals in itertools.product(*axes.values())]


def _forecast(use_spread: bool) -> Callable[[dict[str, Any], float, int, int], ScoreModel]:
    def build(c: dict[str, Any], slo: float, h: int, n_min: int) -> ScoreModel:
        fc = FeatureConfig(slo=slo, n_min=n_min, ewma_lambda=c["ewma"], use_spread=use_spread)
        name = "sit-forecast" if use_spread else "sit-level"
        return SITForecast(fc, h, ridge_lambda=c["ridge"], name=name)

    return build


def _spread(c: dict[str, Any], slo: float, h: int, n_min: int) -> ScoreModel:
    return SpreadEWMA(FeatureConfig(slo=slo, n_min=n_min, ewma_lambda=c["ewma"], p_lo=c["p_lo"]))


def _zero(*_: Any) -> float:
    return 0.0


def _own_native(model: ScoreModel, *_: Any) -> float:
    fn = getattr(model, "native_threshold", None)
    return float(fn()) if fn is not None else math.nan


def _three_sigma(
    model: ScoreModel, train: Sequence[WindowSeries], slo: float, h: int, n_min: int
) -> float:
    """Native rule for the spread score: mean + 3 sd of its value on TRAIN normal windows."""
    vals = []
    for s in train:
        b, d = breach_indicator(s.quantile(0.95), s.n, slo, n_min)
        cls = window_classes(b, d, h)
        sc = model.score_series(s)
        vals.append(sc[(cls == WindowClass.NORMAL) & np.isfinite(sc)])
    v = np.concatenate(vals)
    return float(v.mean() + 3 * v.std())


def _baseline(cls: type, **fixed: Any) -> Callable[[dict[str, Any], float, int, int], ScoreModel]:
    def build(c: dict[str, Any], slo: float, h: int, n_min: int) -> ScoreModel:
        m: ScoreModel = cls(slo=slo, horizon=h, n_min=n_min, **fixed, **c)
        return m

    return build


METHODS: list[Method] = [
    Method(
        "sit-forecast",
        _grid(ridge=[0.1, 1.0, 10.0, 100.0], ewma=[0.3, 0.6]),
        _forecast(True),
        _zero,
    ),
    Method(
        "sit-level", _grid(ridge=[0.1, 1.0, 10.0, 100.0], ewma=[0.3, 0.6]), _forecast(False), _zero
    ),
    Method("sit-spread", _grid(ewma=[0.1, 0.3, 0.6, 1.0], p_lo=[0.75, 0.5]), _spread, _three_sigma),
    Method("static", [{}], _baseline(StaticLevel), _own_native),
    # The registered z-score (history over every window, sd floored at 1e-6) degenerates after
    # runs of undetermined windows; it is pinned here so that registered results reproduce.
    # ZScore's library default is the corrected one (docs/REMEDIATION.md, N16).
    Method(
        "zscore",
        _grid(window=[4, 8, 16, 32]),
        _baseline(ZScore, history="all", sd_floor=1e-6),
        _own_native,
    ),
    Method("ewma", _grid(lam=[0.1, 0.2, 0.3, 0.5]), _baseline(EWMAChart), _own_native),
    Method("cusum", _grid(k=[0.25, 0.5, 1.0, 1.5]), _baseline(CUSUM), _own_native),
    Method(
        "page-hinkley",
        _grid(delta=[0.05, 0.1, 0.25], fading=[0.95, 0.99]),
        _baseline(PageHinkley),
        _own_native,
    ),
    Method(
        "holt", _grid(a=[0.2, 0.5], b=[0.05, 0.1, 0.2, 0.4]), _baseline(HoltForecast), _own_native
    ),
    Method(
        "gbt",
        _grid(max_depth=[3, 5], learning_rate=[0.05, 0.1], max_iter=[100, 300]),
        _baseline(GBTForecast),
        _own_native,
        stochastic=True,
    ),
]

BY_NAME = {m.name: m for m in METHODS}
RULES = ("native", "split", "pac", "track", "track-chain")
ALPHAS = (0.01, 0.025, 0.05, 0.1, 0.2)
PRIMARY_ALPHA = 0.05
PAC_DELTA = 0.1
ETA_FRAC = 0.02
GBT_SEEDS = tuple(range(10))
