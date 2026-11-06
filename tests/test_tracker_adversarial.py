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
from sit.detector import Detector
from sit.models import ScoreModel, ScoreStream
from sit.windows import WindowSummary

POLICIES = ("normal", "not", "normal_if_alarm", "normal_if_quiet")


def _ceil(x: float) -> int:
    """Ceiling that ignores floating-point noise (54.75 / 0.05 is 1094.99... in floats)."""
    return math.ceil(round(x, 9))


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


def _decisions(tracker, scores, delay):
    """The same loop with every window normal; returns each decision's alarm."""
    pending: deque[bool] = deque()
    alarms: list[bool] = []
    for s in scores:
        alarm = tracker.decide(s)
        alarms.append(alarm)
        pending.append(alarm)
        if len(pending) > delay:
            tracker.feedback(pending.popleft(), True)
    return alarms


def _first_run(values, start, value):
    run = 0
    for v in values[start:]:
        if v != value:
            break
        run += 1
    return run


score_el = st.one_of(
    st.floats(min_value=-5.0, max_value=5.0, allow_nan=False),
    st.just(math.nan),
    st.just(math.inf),
    st.just(-math.inf),
)
scores_st = st.lists(score_el, min_size=1, max_size=400)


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
    """Proposition 5 in both directions: moving down by D takes at least D/(eta alpha) applied
    updates and moving up at least D/(eta (1 - alpha)); both are attained within one update."""
    delay, drop = 4, 0.5
    tr = _tracker(alpha, 0.02, tau0=1.0)
    eta = tr.eta
    taus, _ = _run(tr, [0.0] * 100_000, ["normal"] * 100_000, delay=delay)
    k = next(i for i, x in enumerate(taus) if x <= 1.0 - drop)
    updates = k + 1 - delay  # labels applied up to and including step k
    assert drop / (eta * alpha) - 1e-9 <= updates <= drop / (eta * alpha) + 1
    tr_up = _tracker(alpha, 0.02, tau0=0.0)
    taus_up, _ = _run(tr_up, [1.0] * 100_000, ["normal"] * 100_000, delay=delay)
    k_up = next(i for i, x in enumerate(taus_up) if x >= drop)
    updates_up = k_up + 1 - delay
    assert drop / (eta * (1 - alpha)) - 1e-9 <= updates_up <= drop / (eta * (1 - alpha)) + 1


@settings(max_examples=200, deadline=None)
@given(
    data=st.data(),
    alpha=st.floats(min_value=0.01, max_value=0.5),
    max_delay=st.integers(min_value=0, max_value=8),
)
def test_variable_delays_keep_the_bound_with_the_maximum_delay(data, alpha, max_delay):
    """Labels arrive after a delay of at most D windows, in any order (Proposition 2), with
    non-finite scores and any start; both constants of Theorem 1 and 1' with D for H."""
    n = data.draw(st.integers(min_value=1, max_value=300))
    scores = data.draw(st.lists(score_el, min_size=n, max_size=n))
    delays = data.draw(st.lists(st.integers(min_value=0, max_value=max_delay),
                                min_size=n, max_size=n))  # fmt: skip
    normal = data.draw(st.lists(st.booleans(), min_size=n, max_size=n))
    tr = _tracker(alpha, 0.05, tau0=data.draw(st.floats(min_value=0.0, max_value=1.0)))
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
    c1 = b / eta + max_delay + 1
    c1p = b / eta + (max_delay + 1) * max(alpha, 1 - alpha)
    for k in range(1, len(applied) + 1):
        dev = abs(sum(applied[:k]) / k - alpha)
        assert dev <= c1 / k + 1e-9
        assert dev <= c1p / k + 1e-9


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
    """Proposition 6: consecutive alarmed normal windows are at most H+ceil((B/eta+a(H+1))/(1-a))."""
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
    limit = delay + _ceil((b_over_eta + alpha * (delay + 1)) / (1 - alpha))
    assert 0 < longest <= limit


@pytest.mark.parametrize("delay", [0, 2, 4, 8])
@pytest.mark.parametrize("alpha", [0.01, 0.05, 0.2])
def test_alarm_storm_bound_is_attained_from_the_floor(delay, alpha):
    """Proposition 6 is exact: H+1 quiet windows decided at tau = lo push tau to Lemma 1's floor,
    and top scores on normal windows then alarm for exactly the bound (57 at the defaults)."""
    tr = _tracker(alpha, 0.02, tau0=0.0)
    n = 3000
    alarms = _decisions(tr, [0.0] * (delay + 1) + [1.0] * (n - delay - 1), delay)
    assert not any(alarms[: delay + 1])
    limit = delay + _ceil((1.0 / tr.eta + alpha * (delay + 1)) / (1 - alpha))
    assert _first_run(alarms, delay + 1, True) == limit
    if (delay, alpha) == (4, 0.05):
        assert limit == 57


@pytest.mark.parametrize("delay", [0, 2, 4])
@pytest.mark.parametrize("alpha", [0.05, 0.2])
def test_silences_on_normal_windows_are_bounded(delay, alpha):
    """Mirror of Proposition 6: from just below the top, H+1 alarms push tau almost to Lemma 1's
    ceiling (an alarm needs a threshold strictly below the top, so the ceiling itself is never
    reached); bottom scores on normal windows then stay silent for exactly
    H+ceil((B/eta+(1-alpha)(H+1))/alpha) windows: 1,099 at the defaults. (The first version stated
    H+1+floor(...), which is one more whenever the ratio is an integer, as at the defaults.)"""
    tr = _tracker(alpha, 0.02, tau0=1.0 - 1e-6)
    n = 4000
    alarms = _decisions(tr, [1.0] * (delay + 1) + [0.0] * (n - delay - 1), delay)
    assert all(alarms[: delay + 1])
    limit = delay + _ceil((1.0 / tr.eta + (1 - alpha) * (delay + 1)) / alpha)
    assert _first_run(alarms, delay + 1, False) == limit
    if (delay, alpha) == (4, 0.05):
        assert limit == 1099


class _Scripted(ScoreModel):
    """A score model that replays a fixed list of scores (any value, NaN and infinities too)."""

    name = "scripted"

    def __init__(self, scores):
        self._scores = list(scores)

    def stream(self) -> ScoreStream:
        it = iter(self._scores)

        class _S(ScoreStream):
            def update(self, w):  # type: ignore[no-untyped-def]
                return next(it)

        return _S()


def _window(i: int, status: str) -> WindowSummary:
    n = 5 if status == "undetermined" else 50
    p95 = 2.0 if status == "breach" else 0.5  # SLO 1.0
    return WindowSummary(index=i, t_start=15.0 * i, n=n, probs=(0.95,), q=(p95,), mean=p95)


@settings(max_examples=200, deadline=None)
@given(
    data=st.data(),
    alpha=st.floats(min_value=0.01, max_value=0.5),
    horizon=st.integers(min_value=1, max_value=6),
    tau0=st.floats(min_value=0.0, max_value=1.0),
    adversary=st.sampled_from(["random", "normal_only_if_alarmed", "normal_only_if_quiet"]),
)
def test_the_detector_itself_obeys_lemma_1_and_theorem_1_prime(
    data, alpha, horizon, tau0, adversary
):
    """The same statements through ``Detector.update``, whose own breach labels decide which
    windows give feedback. An adaptive adversary sees each alarm and makes the next window a
    breach (spoiling the labels of the windows before it) when it wants those windows not to
    count."""
    n = data.draw(st.integers(min_value=1, max_value=300))
    scores = data.draw(st.lists(score_el, min_size=n, max_size=n))
    tr = _tracker(alpha, 0.02, tau0=tau0)
    eta, b = tr.eta, tr.score_range
    det = Detector(_Scripted(scores), tr, slo=1.0, n_min=20, horizon=horizon)
    lo_b = tr.lo - eta * alpha * (horizon + 1) - 1e-9
    hi_b = tr.hi + eta * (1 - alpha) * (horizon + 1) + 1e-9
    last = None
    for i in range(n):
        if adversary == "random":
            status = data.draw(st.sampled_from(["ok", "breach", "undetermined"]))
        elif adversary == "normal_only_if_alarmed":
            status = "breach" if last is False else "ok"
        else:
            status = "breach" if last is True else "ok"
        d = det.update(_window(i, status))
        last = d.alarm
        assert lo_b <= d.threshold <= hi_b
    k, a = det.stats.feedback_normal, det.stats.false_alarms_applied
    if k:
        assert abs(a / k - alpha) <= (b / eta + (horizon + 1) * max(alpha, 1 - alpha)) / k + 1e-9


@settings(max_examples=200, deadline=None)
@given(
    scores=st.lists(
        st.floats(min_value=-1e6, max_value=1e6, allow_nan=False), min_size=19, max_size=500
    ).filter(lambda s: max(s) - min(s) > 1e-6)
)
def test_fitted_start_lies_in_the_middle_half_of_the_range(scores):
    """PROOFS_V2 section 5: with at least 19 calibration scores at alpha = 0.05, ``fit`` starts
    inside [lo + B/4, hi - B/4], so the implementation's constant is at most
    0.75 B/eta + (H+1) max(alpha, 1-alpha)."""
    tr = DelayedQuantileTracker(alpha=0.05)
    tr.fit(scores)
    b = tr.score_range
    assert tr.lo + 0.25 * b - 1e-9 * b <= tr.threshold <= tr.hi - 0.25 * b + 1e-9 * b
