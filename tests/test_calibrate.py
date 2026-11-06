"""Numerical checks of guarantees G1-G3 (docs/GUARANTEE.md)."""

import math

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from scipy import stats

from sit.calibrate import (
    DelayedQuantileTracker,
    FixedThreshold,
    PACThreshold,
    SplitConformal,
    conformal_pvalue,
    pac_rank,
    pac_threshold,
    split_conformal_threshold,
    tracking_bound,
)


def test_split_threshold_rank_formula() -> None:
    s = np.arange(1.0, 20.0)  # n = 19
    # k = ceil(20 * 0.9) = 18 -> 18th smallest = 18.0
    assert split_conformal_threshold(s, 0.1) == 18.0
    assert split_conformal_threshold(s, 0.01) == math.inf  # k = 20 > n
    assert split_conformal_threshold([], 0.1) == math.inf
    assert split_conformal_threshold([1.0, np.nan, 2.0], 0.4) == 2.0
    with pytest.raises(ValueError):
        split_conformal_threshold(s, 0.0)


@settings(max_examples=60, deadline=None)
@given(
    st.lists(st.floats(-100, 100, allow_nan=False), min_size=5, max_size=200),
    st.floats(0.01, 0.5),
    st.floats(0.01, 0.5),
)
def test_threshold_monotone_in_alpha(scores: list[float], a1: float, a2: float) -> None:
    lo, hi = sorted((a1, a2))
    assert split_conformal_threshold(scores, hi) <= split_conformal_threshold(scores, lo)


@pytest.mark.parametrize("alpha", [0.01, 0.05, 0.1, 0.2])
@pytest.mark.parametrize("n", [50, 200])
def test_g1_marginal_coverage_exchangeable(alpha: float, n: int) -> None:
    """P(S_test > tau) is in [alpha - 1/(n+1), alpha] for continuous i.i.d. scores."""
    rng = np.random.default_rng(int(alpha * 1000) + n)
    reps = 20000
    cal = rng.standard_t(df=3, size=(reps, n))
    test = rng.standard_t(df=3, size=reps)
    k = math.ceil((n + 1) * (1 - alpha))
    if k > n:
        # Too few scores for this alpha: the threshold is infinite, nothing alarms, and a rate
        # of 0 lies in the interval (its lower end is negative).
        assert split_conformal_threshold(cal[0], alpha) == math.inf
        assert alpha - 1 / (n + 1) < 0.0 <= alpha
        return
    tau = np.sort(cal, axis=1)[:, k - 1]
    rate = float(np.mean(test > tau))
    se = math.sqrt(alpha * (1 - alpha) / reps)
    assert rate <= alpha + 4 * se
    assert rate >= alpha - 1 / (n + 1) - 4 * se


def test_pac_rank_matches_beta_quantile() -> None:
    n, alpha, delta = 500, 0.05, 0.1
    k = pac_rank(n, alpha, delta)
    assert k is not None
    tail = stats.binom.sf(k - 1, n, 1 - alpha)
    assert tail <= delta
    assert stats.binom.sf(k - 2, n, 1 - alpha) > delta  # minimality
    assert pac_rank(10, 0.01, 0.01) is None
    assert pac_rank(0, 0.1, 0.1) is None
    with pytest.raises(ValueError):
        pac_rank(10, 0.0, 0.1)
    assert pac_threshold(np.arange(10.0), 0.01, 0.01) == math.inf


def test_g2_training_conditional_validity() -> None:
    """With prob >= 1 - delta over calibration sets, the conditional FA prob is <= alpha."""
    rng = np.random.default_rng(7)
    n, alpha, delta, reps = 300, 0.05, 0.1, 3000
    cal = rng.exponential(size=(reps, n))
    k = pac_rank(n, alpha, delta)
    assert k is not None
    tau = np.sort(cal, axis=1)[:, k - 1]
    conditional_fa = np.exp(-tau)  # exact P(S > tau) for Exp(1)
    violation = float(np.mean(conditional_fa > alpha))
    se = math.sqrt(delta * (1 - delta) / reps)
    assert violation <= delta + 4 * se


def test_conformal_pvalue_is_super_uniform() -> None:
    rng = np.random.default_rng(8)
    cal = rng.normal(size=99)
    ps = np.array([conformal_pvalue(float(x), cal) for x in rng.normal(size=4000)])
    for a in (0.05, 0.1, 0.2):
        assert np.mean(ps <= a) <= a + 0.02


def test_calibrator_objects() -> None:
    s = np.arange(100.0)
    split = SplitConformal(0.1)
    split.fit(s)
    assert split.threshold == split_conformal_threshold(s, 0.1)
    assert split.decide(1e9) and not split.decide(0.0) and not split.decide(math.nan)
    pac = PACThreshold(0.1, delta=0.05)
    pac.fit(s)
    assert pac.threshold >= split.threshold
    fixed = FixedThreshold(3.0)
    fixed.fit(s)
    assert fixed.threshold == 3.0
    fixed.feedback(True, True)  # static calibrators ignore feedback
    assert fixed.threshold == 3.0
    clone = split.clone()
    assert clone is not split and clone.threshold == split.threshold
    with pytest.raises(ValueError):
        SplitConformal(1.0)
    with pytest.raises(ValueError):
        DelayedQuantileTracker(0.1, eta_frac=0.0)
    with pytest.raises(ValueError):
        DelayedQuantileTracker(0.1).fit([])


def _run_tracker(
    scores: np.ndarray, normal: np.ndarray, alpha: float, horizon: int, eta_frac: float
) -> tuple[DelayedQuantileTracker, list[float], int, int]:
    """Drive the tracker exactly as the Detector does: decide, then reveal t - horizon."""
    tr = DelayedQuantileTracker(alpha, eta_frac=eta_frac, margin=0.0)
    tr.fit([0.0, 1.0])  # fixes lo = 0, hi = 1 (B = 1); scores live in [0, 1]
    pending: list[tuple[bool, bool]] = []
    taus: list[float] = []
    fa = k = 0
    for s, is_norm in zip(scores, normal, strict=True):
        alarm = tr.decide(float(s))
        pending.append((alarm, bool(is_norm)))
        if len(pending) > horizon:
            a, nrm = pending.pop(0)
            tr.feedback(a, nrm)
            if nrm:
                k += 1
                fa += int(a)
        taus.append(tr.threshold)
    return tr, taus, fa, k


@settings(max_examples=150, deadline=None)
@given(
    st.lists(st.floats(0.0, 1.0, allow_nan=False), min_size=50, max_size=600),
    st.lists(st.booleans(), min_size=600, max_size=600),
    st.sampled_from([0.01, 0.05, 0.1, 0.3]),
    st.integers(1, 12),
    st.sampled_from([0.01, 0.05, 0.2]),
)
def test_g3_bound_holds_for_arbitrary_sequences(
    scores: list[float], normal: list[bool], alpha: float, horizon: int, eta_frac: float
) -> None:
    sc = np.asarray(scores)
    nm = np.asarray(normal[: len(sc)])
    tr, taus, fa, k = _run_tracker(sc, nm, alpha, horizon, eta_frac)
    eta = tr.eta
    lo_bound = tr.lo - eta * alpha * (horizon + 1) - 1e-12
    hi_bound = tr.hi + eta * (1 - alpha) * (horizon + 1) + 1e-12
    assert all(lo_bound <= t <= hi_bound for t in taus)
    if k > 0:
        assert abs(fa / k - alpha) <= tracking_bound(tr.score_range, eta, horizon, k) + 1e-12


def test_g3_adversarial_alternating_sequence() -> None:
    """Scores chasing the threshold (worst case for oscillation) still obey the bound."""
    alpha, horizon, eta_frac = 0.05, 6, 0.02
    tr = DelayedQuantileTracker(alpha, eta_frac=eta_frac, margin=0.0)
    tr.fit([0.0, 1.0])
    pending: list[bool] = []
    fa = k = 0
    rng = np.random.default_rng(9)
    for t in range(20000):
        # Adversary: put the score just above the threshold half the time, just below otherwise.
        s = min(max(tr.threshold + (1e-6 if t % 2 else -1e-6), 0.0), 1.0)
        a = tr.decide(s)
        pending.append(a)
        if len(pending) > horizon:
            old = pending.pop(0)
            is_normal = bool(rng.uniform() < 0.9)
            tr.feedback(old, is_normal)
            if is_normal:
                k += 1
                fa += int(old)
    assert abs(fa / k - alpha) <= tracking_bound(1.0, tr.eta, horizon, k)
    assert abs(fa / k - alpha) < 0.01


def test_g3_converges_under_drift() -> None:
    """Under strong drift a fixed threshold fails but tracking hits alpha in the long run."""
    rng = np.random.default_rng(10)
    n = 30000
    drift = np.linspace(0.0, 0.5, n)
    scores = np.clip(0.3 + drift + 0.05 * rng.normal(size=n), 0, 1)
    normal = np.ones(n, dtype=bool)
    split = split_conformal_threshold(scores[:500], 0.05)
    fixed_rate = float(np.mean(scores[500:] > split))
    _, _, fa, k = _run_tracker(scores, normal, 0.05, 6, 0.02)
    assert fixed_rate > 0.5
    assert abs(fa / k - 0.05) < 0.01


def test_tracking_bound_edge() -> None:
    assert tracking_bound(1.0, 0.1, 3, 0) == math.inf
    assert tracking_bound(1.0, 0.1, 3, 140) == pytest.approx(0.1)


def test_tracker_handles_nonfinite_score() -> None:
    tr = DelayedQuantileTracker(0.1)
    tr.fit(np.linspace(0, 1, 50))
    assert tr.clip(math.nan) == tr.lo
    assert tr.clip(1e9) == tr.hi
    assert tr.clip(math.inf) == tr.hi
    assert tr.clip(-math.inf) == tr.lo
    assert not tr.decide(math.nan)
    assert tr.decide(math.inf)
