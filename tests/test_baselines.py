import math

import numpy as np
import pytest

from sit.baselines import (
    CUSUM,
    EWMAChart,
    GBTForecast,
    HoltForecast,
    PageHinkley,
    StaticLevel,
    ZScore,
    level_series,
)
from sit.synthetic import SyntheticConfig, simulate
from sit.windows import WindowSeries, windows_from_requests


def _series(seed: int) -> WindowSeries:
    run = simulate(SyntheticConfig(duration_s=1200.0, warmup_s=120.0), seed)
    return windows_from_requests(run.t_complete, run.latency, 10.0, t0=0.0, t1=1200.0)


def _step_series(before: float, after: float, n: int = 60, change: int = 30) -> WindowSeries:
    probs = (0.5, 0.75, 0.9, 0.95, 0.99)
    p95 = np.where(np.arange(n) < change, before, after)
    q = np.outer(p95, [0.5, 0.7, 0.9, 1.0, 1.2])
    return WindowSeries(np.arange(n) * 10.0, 10.0, np.full(n, 50), probs, q, p95 * 0.6)


ALL = [
    StaticLevel(slo=1.0, horizon=6),
    ZScore(slo=1.0, horizon=6, window=12),
    EWMAChart(slo=1.0, horizon=6, lam=0.3),
    CUSUM(slo=1.0, horizon=6, k=0.5),
    PageHinkley(slo=1.0, horizon=6, delta=0.1),
    HoltForecast(slo=1.0, horizon=6, a=0.4, b=0.1),
]


@pytest.mark.parametrize("model", ALL, ids=lambda m: m.name)
def test_scores_rise_after_upward_step(model) -> None:
    calm = [_step_series(0.5, 0.5) for _ in range(2)]
    # Give the in-control fit some variance.
    for k, s in enumerate(calm):
        s.q[:, 3] *= 1 + 0.05 * np.sin(np.arange(len(s)) + k)
    model.fit(calm)
    scores = model.score_series(_step_series(0.5, 0.9))
    assert np.nanmean(scores[31:36]) > np.nanmean(scores[20:29])
    assert math.isfinite(model.native_threshold())
    assert isinstance(model.config(), dict)


def test_static_score_is_log_ratio_and_level_series() -> None:
    s = _step_series(0.5, 0.9)
    m = StaticLevel(slo=1.0, horizon=6)
    np.testing.assert_allclose(m.score_series(s), np.log(s.quantile(0.95)))
    lvl = level_series(s, 1.0, 20)
    np.testing.assert_allclose(lvl, np.log(s.quantile(0.95)))
    assert m.native_threshold() == pytest.approx(math.log(0.8))


def test_undetermined_windows_give_nan_until_first_valid() -> None:
    s = _step_series(0.5, 0.5)
    n = s.n.copy()
    n[:3] = 0
    s2 = WindowSeries(s.t_start, s.width, n, s.probs, s.q, s.mean)
    sc = ZScore(slo=1.0, horizon=6).score_series(s2)
    assert np.isnan(sc[:3]).all() and np.isfinite(sc[3:]).all()
    assert np.isnan(level_series(s2, 1.0, 20)[:3]).all()


def test_holt_forecast_extrapolates_trend() -> None:
    probs = (0.5, 0.75, 0.9, 0.95, 0.99)
    p95 = np.exp(np.linspace(-1.0, 0.0, 30))  # level rises linearly in log space
    q = np.outer(p95, [0.5, 0.7, 0.9, 1.0, 1.2])
    s = WindowSeries(np.arange(30) * 10.0, 10.0, np.full(30, 50), probs, q, p95)
    sc = HoltForecast(slo=1.0, horizon=6, a=0.8, b=0.5).score_series(s)
    level = np.log(p95)
    assert sc[-1] > level[-1]  # forecast ahead of the current level on a rising series


def test_gbt_forecast_fits_and_requires_fit() -> None:
    train = [_series(s) for s in (1, 2, 3)]
    slo = float(np.nanquantile(np.concatenate([t.quantile(0.95) for t in train]), 0.9))
    g = GBTForecast(slo=slo, horizon=6, max_iter=50)
    with pytest.raises(RuntimeError):
        g.stream()
    with pytest.raises(RuntimeError):
        g.score_series(_series(4))
    g.fit(train)
    sc = g.score_series(_series(4))
    assert np.isfinite(sc[10:]).all()
    assert g.config()["max_iter"] == 50
    assert g.native_threshold() == 0.0
    # The batch scorer equals the streaming scorer exactly, NaNs included.
    st = g.stream()
    streamed = np.asarray([st.update(w) for w in _series(4).summaries()], dtype=float)
    np.testing.assert_array_equal(sc, streamed)


def test_fit_uses_normal_windows_only() -> None:
    s = _series(5)
    slo = float(np.nanquantile(s.quantile(0.95), 0.9))
    m = EWMAChart(slo=slo, horizon=6)
    m.fit([s])
    lvl = level_series(s, slo, 20)
    assert m.mu < np.nanmax(lvl)  # breach windows excluded from the in-control mean
    assert m.sd > 0
