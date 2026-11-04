import math

import numpy as np
import pytest

from sit.labels import WindowClass, breach_indicator, episodes, window_classes
from sit.windows import StreamingWindower, WindowSeries, windows_from_requests


def test_exact_window_quantiles_match_numpy() -> None:
    rng = np.random.default_rng(0)
    t = np.sort(rng.uniform(0, 100, 5000))
    lat = rng.lognormal(0, 1, t.size)
    s = windows_from_requests(t, lat, 10.0, t0=0.0, t1=100.0)
    assert len(s) == 10
    assert s.n.sum() == t.size
    for k in range(10):
        m = (t >= 10 * k) & (t < 10 * (k + 1))
        assert s.n[k] == m.sum()
        np.testing.assert_allclose(s.q[k], np.quantile(lat[m], s.probs, method="linear"))
        assert s.mean[k] == pytest.approx(lat[m].mean())


def test_empty_windows_are_nan_and_counts_zero() -> None:
    s = windows_from_requests([0.5, 25.0], [1.0, 2.0], 10.0, t0=0.0, t1=30.0)
    assert list(s.n) == [1, 0, 1]
    assert np.isnan(s.q[1]).all()
    assert math.isnan(s.summary(1).mean)


def test_default_bounds_and_slicing() -> None:
    s = windows_from_requests([3.0, 12.0, 19.9], [1.0, 2.0, 3.0], 5.0)
    assert s.t_start[0] == 3.0
    assert s.n.sum() == 3
    part = s.slice(0, 2)
    assert len(part) == 2
    empty = windows_from_requests([], [], 5.0)
    assert len(empty) == 1 and empty.n[0] == 0


def test_sketch_method_close_to_exact() -> None:
    rng = np.random.default_rng(3)
    t = np.sort(rng.uniform(0, 50, 4000))
    lat = rng.lognormal(0, 0.7, t.size)
    ex = windows_from_requests(t, lat, 10.0, t0=0.0, t1=50.0)
    sk = windows_from_requests(t, lat, 10.0, t0=0.0, t1=50.0, method="sketch", eps=0.01)
    np.testing.assert_allclose(sk.quantile(0.95), ex.quantile(0.95), rtol=0.03)


def test_invalid_inputs() -> None:
    with pytest.raises(ValueError):
        windows_from_requests([1.0], [1.0], 0.0)
    with pytest.raises(ValueError):
        windows_from_requests([1.0, 2.0], [1.0], 1.0)
    with pytest.raises(ValueError):
        windows_from_requests([1.0], [-1.0], 1.0)
    with pytest.raises(ValueError):
        windows_from_requests([1.0], [1.0], 1.0, method="bogus")
    s = windows_from_requests([1.0], [1.0], 1.0)
    with pytest.raises(KeyError):
        s.quantile(0.42)
    with pytest.raises(KeyError):
        s.summary(0).quantile(0.42)
    with pytest.raises(ValueError):
        WindowSeries(
            np.zeros(2), 1.0, np.zeros(2, dtype=np.int64), (0.5,), np.zeros((3, 1)), np.zeros(2)
        )
    with pytest.raises(ValueError):
        WindowSeries(
            np.zeros(2), 1.0, np.zeros(1, dtype=np.int64), (0.5,), np.zeros((2, 1)), np.zeros(2)
        )


def test_streaming_windower_matches_batch_sketch() -> None:
    rng = np.random.default_rng(4)
    t = np.sort(rng.uniform(0, 60, 3000))
    lat = rng.lognormal(0, 1, t.size)
    sw = StreamingWindower(10.0, 0.0, eps=0.01)
    out = []
    for ti, li in zip(t, lat, strict=True):
        out += sw.flush_until(float(ti))
        sw.add(float(ti), float(li))
    out += sw.flush_until(60.0)
    batch = windows_from_requests(t, lat, 10.0, t0=0.0, t1=60.0, method="sketch", eps=0.01)
    assert [w.n for w in out] == list(batch.n)
    for w in out:
        np.testing.assert_allclose(w.q, batch.q[w.index])
    sw.add(1.0, 1.0)  # older than every open window
    assert sw.dropped_late == 1
    with pytest.raises(ValueError):
        StreamingWindower(0.0, 0.0)


def test_streaming_windower_emits_empty_windows() -> None:
    sw = StreamingWindower(1.0, 0.0)
    sw.add(0.5, 1.0)
    out = sw.flush_until(3.0)
    assert [w.n for w in out] == [1, 0, 0]
    assert math.isnan(out[1].q[0])


def test_window_classes_handcrafted() -> None:
    p95 = np.array([1, 1, 1, 1, 5, 5, 1, 1, 1, 1, 1], dtype=float)
    n = np.full(11, 50)
    n[9] = 3  # undetermined
    b, d = breach_indicator(p95, n, slo=2.0, n_min=20)
    c = window_classes(b, d, horizon=2)
    N, P, B, U, L = (
        WindowClass.NORMAL,
        WindowClass.PRE_BREACH,
        WindowClass.IN_BREACH,
        WindowClass.UNDETERMINED,
        WindowClass.UNLABELED,
    )
    assert list(c) == [N, N, P, P, B, B, N, L, L, U, L]
    with pytest.raises(ValueError):
        window_classes(b, d, horizon=0)


def test_episodes_merge_and_eligibility() -> None:
    b = np.array([0, 0, 0, 1, 1, 0, 1, 0, 0, 0, 0, 1, 0], dtype=bool)
    d = np.ones_like(b)
    eps = episodes(b, d, horizon=3)
    assert [(e.onset, e.end) for e in eps] == [(3, 6), (11, 11)]
    assert [e.eligible for e in eps] == [True, True]
    # Too close to the start of the series to have a full clean horizon.
    early = episodes(np.array([0, 1, 0], dtype=bool), np.ones(3, dtype=bool), horizon=3)
    assert not early[0].eligible
    # No merging when the gap is long enough.
    sep = episodes(b, d, horizon=3, merge_gap=1)
    assert [(e.onset, e.end) for e in sep] == [(3, 4), (6, 6), (11, 11)]
    assert [e.eligible for e in sep] == [True, False, True]
