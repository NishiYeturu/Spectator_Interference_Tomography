import math

import numpy as np
import pytest

from sit.features import FeatureConfig, FeatureState, feature_matrix, ols_slope
from sit.models import SITForecast, SpreadEWMA, horizon_max_target, ridge_fit
from sit.synthetic import SyntheticConfig, simulate
from sit.windows import WindowSeries, windows_from_requests


def _series(seed: int, duration: float = 900.0) -> WindowSeries:
    run = simulate(SyntheticConfig(duration_s=duration, warmup_s=120.0), seed)
    return windows_from_requests(run.t_complete, run.latency, 10.0, t0=0.0, t1=duration)


def test_ols_slope() -> None:
    assert ols_slope([1.0, 2.0, 3.0, 4.0]) == pytest.approx(1.0)
    assert ols_slope([5.0]) == 0.0
    assert ols_slope([2.0, 2.0, 2.0]) == pytest.approx(0.0)


def test_feature_names_and_shape() -> None:
    cfg = FeatureConfig(slo=1.0)
    s = _series(0)
    x = feature_matrix(s, cfg)
    assert x.shape == (len(s), len(cfg.names()))
    assert cfg.names()[:3] == ["level_lag0", "level_lag1", "level_lag2"]
    lvl = feature_matrix(s, FeatureConfig(slo=1.0, use_spread=False))
    assert lvl.shape[1] == 5


def test_features_are_causal() -> None:
    """Changing future windows must not change features of earlier windows."""
    cfg = FeatureConfig(slo=1.0, n_min=5)
    s = _series(1)
    x1 = feature_matrix(s, cfg)
    q2 = s.q.copy()
    q2[40:] *= 3.0
    s2 = WindowSeries(s.t_start, s.width, s.n, s.probs, q2, s.mean)
    x2 = feature_matrix(s2, cfg)
    np.testing.assert_array_equal(x1[:40], x2[:40])
    assert not np.allclose(x1[40:], x2[40:])


def test_level_feature_value_and_forward_fill() -> None:
    probs = (0.5, 0.75, 0.9, 0.95, 0.99)
    q = np.array([[1, 2, 3, 4, 5], [1, 2, 3, 8, 9], [1, 2, 3, 2, 5]], dtype=float)
    s = WindowSeries(np.arange(3.0), 1.0, np.array([30, 5, 30]), probs, q, np.ones(3))
    st = FeatureState(FeatureConfig(slo=4.0, n_min=20))
    f0 = st.update(s.summary(0))
    assert f0[0] == pytest.approx(0.0)  # log(4/4)
    f1 = st.update(s.summary(1))  # undetermined: carries forward
    assert f1[0] == pytest.approx(0.0)
    f2 = st.update(s.summary(2))
    assert f2[0] == pytest.approx(math.log(2 / 4))
    assert st.current_level == pytest.approx(math.log(0.5))


def test_features_nan_before_first_valid_window() -> None:
    probs = (0.5, 0.75, 0.9, 0.95, 0.99)
    q = np.full((2, 5), np.nan)
    s = WindowSeries(np.arange(2.0), 1.0, np.array([0, 0]), probs, q, np.full(2, np.nan))
    x = feature_matrix(s, FeatureConfig(slo=1.0))
    assert np.isnan(x).all()
    empty = WindowSeries(
        np.zeros(0), 1.0, np.zeros(0, dtype=np.int64), probs, np.zeros((0, 5)), np.zeros(0)
    )
    assert feature_matrix(empty, FeatureConfig(slo=1.0)).shape == (0, 10)


def test_feature_config_validation() -> None:
    with pytest.raises(ValueError):
        FeatureConfig(slo=0.0)
    with pytest.raises(ValueError):
        FeatureConfig(slo=1.0, use_level=False, use_spread=False)
    with pytest.raises(ValueError):
        FeatureConfig(slo=1.0, lags=0)
    with pytest.raises(ValueError):
        FeatureConfig(slo=1.0, ewma_lambda=0.0)
    with pytest.raises(ValueError):
        FeatureConfig(slo=1.0, p_lo=0.9, p_hi=0.75)
    assert FeatureConfig(slo=2.0, spread_baseline=0.5).baseline == 0.5


def test_horizon_max_target() -> None:
    lvl = np.array([0.0, 1.0, np.nan, 3.0, 2.0])
    y = horizon_max_target(lvl, 2)
    np.testing.assert_allclose(y[:4], [1.0, 3.0, 3.0, 2.0])
    assert math.isnan(y[4])


def test_ridge_recovers_linear_model() -> None:
    rng = np.random.default_rng(5)
    x = rng.normal(size=(2000, 3))
    y = 2.0 * x[:, 0] - 1.0 * x[:, 1] + 0.5 + rng.normal(scale=0.01, size=2000)
    w, b, mu, sd = ridge_fit(x, y, lam=1e-6)
    pred = ((x - mu) / sd) @ w + b
    assert np.sqrt(np.mean((pred - y) ** 2)) < 0.02


def test_sit_forecast_fit_stream_and_errors() -> None:
    train = [_series(s) for s in (10, 11)]
    slo = float(np.nanquantile(np.concatenate([t.quantile(0.95) for t in train]), 0.9))
    model = SITForecast(FeatureConfig(slo=slo), horizon=6)
    with pytest.raises(RuntimeError):
        model.stream()
    with pytest.raises(RuntimeError):
        _ = model.coefficients
    model.fit(train)
    coefs = model.coefficients
    assert set(coefs) == set(model.features.names())
    test = _series(12)
    scores = model.score_series(test)
    assert scores.shape == (len(test),)
    assert np.isfinite(scores[5:]).all()
    tiny = WindowSeries(
        np.arange(2.0),
        10.0,
        np.array([0, 0]),
        test.probs,
        np.full((2, 5), np.nan),
        np.full(2, np.nan),
    )
    with pytest.raises(ValueError):
        SITForecast(FeatureConfig(slo=slo), horizon=6).fit([tiny])


def test_forecast_beats_constant_on_synthetic() -> None:
    """The forecast should correlate with the realised horizon maximum (synthetic sanity)."""
    train = [_series(s, 1800.0) for s in (20, 21, 22)]
    slo = float(np.nanquantile(np.concatenate([t.quantile(0.95) for t in train]), 0.9))
    cfg = FeatureConfig(slo=slo)
    model = SITForecast(cfg, horizon=6)
    model.fit(train)
    test = _series(23, 1800.0)
    pred = model.score_series(test)
    level = np.log(np.maximum(test.quantile(0.95), 1e-9) / slo)
    level[test.n < cfg.n_min] = np.nan
    y = horizon_max_target(level, 6)
    ok = np.isfinite(pred) & np.isfinite(y)
    assert np.corrcoef(pred[ok], y[ok])[0, 1] > 0.5


def test_spread_ewma_score() -> None:
    s = _series(30)
    m = SpreadEWMA(FeatureConfig(slo=1.0))
    assert m.features.use_level is False
    m.fit([s])  # no-op
    sc = m.score_series(s)
    assert sc.shape == (len(s),)
