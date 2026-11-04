import math

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from sit.sketch import DDSketch

positive_arrays = st.lists(
    st.floats(min_value=1e-6, max_value=1e6, allow_nan=False, allow_infinity=False),
    min_size=1,
    max_size=400,
)


def _true_rank_value(values: np.ndarray, q: float) -> float:
    xs = np.sort(values)
    return float(xs[math.floor(q * (len(xs) - 1))])


@settings(max_examples=200, deadline=None)
@given(positive_arrays, st.sampled_from([0.0, 0.25, 0.5, 0.75, 0.9, 0.95, 0.99, 1.0]))
def test_relative_error_guarantee(values: list[float], q: float) -> None:
    eps = 0.01
    sk = DDSketch(eps)
    for v in values:
        sk.add(v)
    est = sk.quantile(q)
    true = _true_rank_value(np.asarray(values), q)
    assert abs(est - true) <= eps * true * (1 + 1e-9)


@settings(max_examples=100, deadline=None)
@given(positive_arrays, positive_arrays)
def test_merge_equals_combined(a: list[float], b: list[float]) -> None:
    s1, s2, s3 = DDSketch(0.02), DDSketch(0.02), DDSketch(0.02)
    s1.add_many(a)
    s2.add_many(b)
    s3.add_many(a + b)
    s1.merge(s2)
    for q in (0.1, 0.5, 0.9, 0.95, 0.99):
        assert s1.quantile(q) == pytest.approx(s3.quantile(q))
    assert s1.count == s3.count


def test_add_many_matches_add() -> None:
    rng = np.random.default_rng(1)
    x = rng.lognormal(0, 1.5, 3000)
    s1, s2 = DDSketch(0.01), DDSketch(0.01)
    s1.add_many(x)
    for v in x:
        s2.add(float(v))
    assert s1.quantiles([0.5, 0.95]) == s2.quantiles([0.5, 0.95])


def test_zeros_are_exact() -> None:
    sk = DDSketch(0.01)
    sk.add_many([0.0] * 10 + [1.0] * 10)
    assert sk.quantile(0.0) == 0.0
    assert sk.quantile(0.4) == 0.0
    assert sk.quantile(1.0) == pytest.approx(1.0, rel=0.01)


def test_collapse_bounds_memory_and_keeps_upper_quantiles() -> None:
    rng = np.random.default_rng(2)
    x = np.exp(rng.uniform(-20, 5, 20000))  # spans ~11 decades
    sk = DDSketch(0.01, max_buckets=128)
    sk.add_many(x)
    assert sk.num_buckets <= 128
    for q in (0.9, 0.95, 0.99):
        assert sk.is_exact_for(q)
        true = _true_rank_value(x, q)
        assert abs(sk.quantile(q) - true) <= 0.01 * true * (1 + 1e-9)
    assert not sk.is_exact_for(0.0)


def test_streaming_collapse_path() -> None:
    sk = DDSketch(0.05, max_buckets=4)
    for v in [1e-3, 1e-2, 1e-1, 1.0, 10.0, 100.0]:
        sk.add(v)
    assert sk.num_buckets <= 4
    assert sk.quantile(1.0) == pytest.approx(100.0, rel=0.05)


def test_empty_and_invalid() -> None:
    sk = DDSketch()
    assert math.isnan(sk.quantile(0.5))
    assert not sk.is_exact_for(0.5)
    sk.add(1.0, count=0)
    assert sk.count == 0
    sk.add_many([])
    with pytest.raises(ValueError):
        sk.add(-1.0)
    with pytest.raises(ValueError):
        sk.add(math.inf)
    with pytest.raises(ValueError):
        sk.add_many([1.0, -2.0])
    with pytest.raises(ValueError):
        sk.quantile(1.5)
    with pytest.raises(ValueError):
        DDSketch(eps=0.0)
    with pytest.raises(ValueError):
        DDSketch(max_buckets=1)
    with pytest.raises(ValueError):
        DDSketch(0.01).merge(DDSketch(0.02))


def test_merge_propagates_collapse_state() -> None:
    a = DDSketch(0.05, max_buckets=3)
    a.add_many([1e-3, 1e-2, 1e-1, 1.0])
    b = DDSketch(0.05, max_buckets=3)
    b.add_many([5.0])
    b.merge(a)
    assert not b.is_exact_for(0.0)
    assert b.is_exact_for(1.0)
