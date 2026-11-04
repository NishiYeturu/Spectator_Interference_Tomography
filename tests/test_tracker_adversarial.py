"""Adversarial and property-based checks of guarantee G3 (Theorem 1 and its v0.2 corollaries).

The checks drive :class:`sit.calibrate.DelayedQuantileTracker` exactly as the streaming detector
does (decide on window ``t`` with the current threshold, then apply the delayed label of window
``t - H``), but with labels chosen by an adversary that sees every alarm, including labels that
make only alarmed windows normal. ``docs/PROOFS_V2.md`` states what each test checks.
"""

from __future__ import annotations

import math
from collections import deque

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from sit.calibrate import DelayedQuantileTracker

POLICIES = ("normal", "not", "normal_if_alarm", "normal_if_quiet")


def _tracker(alpha: float, eta_frac: float, lo: float = 0.0, hi: float = 1.0, tau0: float = 0.5):
    t = DelayedQuantileTracker(alpha=alpha, eta_frac=eta_frac)
    t.lo, t.hi = lo, hi
    t._tau = min(max(tau0, lo), hi)
    return t


def _run(tracker, scores, policies, delay):
    """Detector loop with labels chosen after seeing the alarm; returns per-update records."""
    pending: deque[tuple[bool, bool]] = deque()
    taus: list[float] = []
    applied: list[bool] = []  # alarm of each normal window, in the order its label arrived
    for s, pol in zip(scores, policies, strict=True):
        alarm = tracker.decide(s)
        normal = {
            "normal": True,
            "not": False,
            "normal_if_alarm": alarm,
            "normal_if_quiet": not alarm,
        }[pol]
        pending.append((alarm, normal))
        if len(pending) > delay:
            a, n = pending.popleft()
            tracker.feedback(a, n)
            if n:
                applied.append(a)
        taus.append(tracker.threshold)
    return taus, applied


scores_st = st.lists(
    st.one_of(
        st.floats(min_value=-5.0, max_value=5.0, allow_nan=False),
        st.just(math.nan),
        st.just(math.inf),
        st.just(-math.inf),
    ),
    min_size=1,
    max_size=400,
)


@settings(max_examples=300, deadline=None)
@given(
    data=st.data(),
    alpha=st.floats(min_value=0.005, max_value=0.5),
    eta_frac=st.floats(min_value=0.001, max_value=0.3),
    delay=st.integers(min_value=0, max_value=8),
    tau0=st.floats(min_value=0.0, max_value=1.0),
)
def test_range_and_rate_bound_hold_for_adversarial_labels(data, alpha, eta_frac, delay, tau0):
    scores = data.draw(scores_st)
    policies = data.draw(st.lists(st.sampled_from(POLICIES), min_size=len(scores),
                                  max_size=len(scores)))  # fmt: skip
    tr = _tracker(alpha, eta_frac, tau0=tau0)
    eta, b = tr.eta, tr.score_range
    taus, applied = _run(tr, scores, policies, delay)
    lo_bound = tr.lo - eta * alpha * (delay + 1) - 1e-9
    hi_bound = tr.hi + eta * (1 - alpha) * (delay + 1) + 1e-9
    assert all(lo_bound <= x <= hi_bound for x in taus)  # Lemma 1
    for k in range(1, len(applied) + 1):  # Theorem 1, every prefix of normal windows
        dev = abs(sum(applied[:k]) / k - alpha)
        assert dev <= (b / eta + delay + 1) / k + 1e-9
        # The tightened constant of PROOFS_V2.md, Theorem 1'.
        assert dev <= (b / eta + (delay + 1) * max(alpha, 1 - alpha)) / k + 1e-9


@pytest.mark.parametrize("delay", [0, 1, 4])
@pytest.mark.parametrize("alpha", [0.01, 0.05, 0.2])
def test_bound_is_attained_up_to_one_window(delay, alpha):
    """Scores at the top of the range from a threshold at the bottom: K * deviation >= B/eta."""
    tr = _tracker(alpha, 0.02, tau0=0.0)
    eta = tr.eta
    n = 2000
    _, applied = _run(tr, [1.0] * n, ["normal"] * n, delay)
    # The prefix of normal windows that all alarmed.
    k = next((i for i, a in enumerate(applied) if not a), len(applied))
    dev_times_k = k * (1.0 - alpha)
    bound_times_k = 1.0 / eta + (delay + 1) * max(alpha, 1 - alpha)
    assert dev_times_k >= 1.0 / eta - 1.0  # attained up to the last step
    assert dev_times_k <= bound_times_k + 1e-9


@pytest.mark.parametrize("alpha", [0.01, 0.05, 0.1])
def test_downward_adaptation_takes_at_least_delta_over_eta_alpha_windows(alpha):
    """From the top of the range with no alarm possible, moving down by D takes >= D/(eta*alpha)."""
    tr = _tracker(alpha, 0.02, tau0=1.0)
    eta = tr.eta
    target_drop = 0.5
    taus, _ = _run(tr, [0.0] * 100_000, ["normal"] * 100_000, delay=4)
    k = next(i for i, x in enumerate(taus) if x <= 1.0 - target_drop)
    assert k >= target_drop / (eta * alpha) - 1
    # ...and upward moves are faster by the factor (1 - alpha) / alpha.
    tr_up = _tracker(alpha, 0.02, tau0=0.0)
    taus_up, _ = _run(tr_up, [1.0] * 100_000, ["normal"] * 100_000, delay=4)
    k_up = next(i for i, x in enumerate(taus_up) if x >= target_drop)
    assert k_up <= target_drop / (eta * (1 - alpha)) + 4 + 1


@settings(max_examples=200, deadline=None)
@given(
    data=st.data(),
    alpha=st.floats(min_value=0.01, max_value=0.5),
    max_delay=st.integers(min_value=0, max_value=8),
)
def test_variable_delays_keep_the_bound_with_the_maximum_delay(data, alpha, max_delay):
    """Labels arrive after a delay of at most D windows, in any order (Proposition 2)."""
    n = data.draw(st.integers(min_value=1, max_value=300))
    scores = data.draw(st.lists(st.floats(min_value=-1, max_value=2, allow_nan=False),
                                min_size=n, max_size=n))  # fmt: skip
    delays = data.draw(st.lists(st.integers(min_value=0, max_value=max_delay),
                                min_size=n, max_size=n))  # fmt: skip
    normal = data.draw(st.lists(st.booleans(), min_size=n, max_size=n))
    tr = _tracker(alpha, 0.05, tau0=0.3)
    eta, b = tr.eta, tr.score_range
    arrivals: dict[int, list[tuple[bool, bool]]] = {}
    applied: list[bool] = []
    for t in range(n):
        alarm = tr.decide(scores[t])
        arrivals.setdefault(t + delays[t], []).append((alarm, normal[t]))
        for a, nn in arrivals.pop(t, []):
            tr.feedback(a, nn)
            if nn:
                applied.append(a)
        assert tr.lo - eta * alpha * (max_delay + 1) - 1e-9 <= tr.threshold
        assert tr.threshold <= tr.hi + eta * (1 - alpha) * (max_delay + 1) + 1e-9
    for k in range(1, len(applied) + 1):
        assert abs(sum(applied[:k]) / k - alpha) <= (b / eta + max_delay + 1) / k + 1e-9


@settings(max_examples=200, deadline=None)
@given(
    data=st.data(),
    alpha=st.floats(min_value=0.01, max_value=0.5),
    delay=st.integers(min_value=0, max_value=6),
)
def test_blocks_of_updates_obey_the_bound(data, alpha, delay):
    """Corollary 4: every block of consecutive applied updates, not only prefixes."""
    scores = data.draw(scores_st)
    policies = data.draw(st.lists(st.sampled_from(POLICIES), min_size=len(scores),
                                  max_size=len(scores)))  # fmt: skip
    tr = _tracker(alpha, 0.05, tau0=0.5)
    _, applied = _run(tr, scores, policies, delay)
    c = (tr.score_range / tr.eta) + delay + 1
    dev = np.cumsum(np.asarray(applied, dtype=float) - alpha)
    dev = np.concatenate([[0.0], dev])
    # max over blocks [i, j) of |dev[j] - dev[i]| = max(dev) - min(dev)
    assert dev.max() - dev.min() <= c + 1e-9


@pytest.mark.parametrize("delay", [0, 2, 4, 8])
@pytest.mark.parametrize("alpha", [0.01, 0.05, 0.2])
def test_alarm_storms_are_bounded(delay, alpha):
    """Proposition 6: consecutive alarmed normal windows are at most H+1+floor((B/eta+a(H+1))/(1-a))."""
    tr = _tracker(alpha, 0.02, tau0=0.0)
    # Drive tau as low as Lemma 1 allows (quiet normal windows), then hit it with top scores.
    n_quiet, n_storm = 5000, 2000
    taus, _ = _run(
        tr, [-10.0] * n_quiet + [10.0] * n_storm, ["normal"] * (n_quiet + n_storm), delay
    )
    run = longest = 0
    for t in range(n_quiet, n_quiet + n_storm):
        alarm = (taus[t - 1] if t else 0.5) < 1.0  # clip(10) = hi = 1; decision used tau_t
        run = run + 1 if alarm else 0
        longest = max(longest, run)
    b_over_eta = 1.0 / tr.eta
    limit = delay + 1 + math.floor((b_over_eta + alpha * (delay + 1)) / (1 - alpha))
    assert 0 < longest <= limit
