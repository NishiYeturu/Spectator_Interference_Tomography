"""Exhaustive checks of the tracking guarantee on every short sequence (audit F09).

The property-based tests in ``test_tracker_adversarial.py`` sample adversarial sequences; these
enumerate *every* sequence of scores and labels up to a length, for small parameters chosen so the
bounds are reachable, and check Lemma 1 (range), Theorem 1' (signed telescoping bounds on every
prefix), Corollary 4 (every block of consecutive updates), Proposition 2 (variable, out-of-order
and lost labels) and Proposition 6 (alarm-storm and silence runs, shown to be exact). A vectorized
re-implementation of the detector loop does the enumeration; a random subset is replayed through
the library's ``DelayedQuantileTracker`` to show that the re-implementation is the code the
theorems are about.
"""

from __future__ import annotations

import itertools
import math
from collections import deque

import numpy as np
import pytest

from sit.calibrate import DelayedQuantileTracker

LO, HI = 0.0, 1.0
B = HI - LO


def enumerate_sequences(length: int, scores: tuple[float, ...]) -> tuple[np.ndarray, np.ndarray]:
    """Every (scores, normal flags) pair of the given length: arrays of shape (N, length)."""
    choices = list(itertools.product(range(len(scores)), (False, True)))
    idx = np.array(list(itertools.product(range(len(choices)), repeat=length)), dtype=np.int64)
    s = np.array([scores[c[0]] for c in choices])[idx]
    n = np.array([c[1] for c in choices])[idx]
    return s, n


def simulate(s: np.ndarray, normal: np.ndarray, alpha: float, eta: float, h: int, tau0: float):
    """The detector's loop: decide window t with the current threshold, then apply the label of
    window t - h if that window is normal. Returns decision thresholds, alarms and the running
    signed sum A - alpha K over applied updates (all arrays (N, L))."""
    n_seq, length = s.shape
    tau = np.full(n_seq, tau0)
    taus = np.empty((n_seq, length))
    alarms = np.empty((n_seq, length), dtype=bool)
    signed = np.zeros((n_seq, length))
    acc = np.zeros(n_seq)
    for t in range(length):
        taus[:, t] = tau
        alarms[:, t] = np.clip(s[:, t], LO, HI) > tau
        if t >= h:
            u = t - h
            step = alarms[:, u].astype(float) - alpha
            tau = tau + eta * step * normal[:, u]
            acc = acc + step * normal[:, u]
        signed[:, t] = acc
    return taus, alarms, signed, tau


def _ceil(x: float) -> int:
    return math.ceil(round(x, 9))


def block_extremes(signed: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Largest and smallest sum of (a - alpha) over any block of consecutive applied updates:
    differences S[t2] - S[t1], t1 <= t2, of the running sum with S = 0 before the first step."""
    s = np.concatenate([np.zeros((signed.shape[0], 1)), signed], axis=1)
    return (s - np.minimum.accumulate(s, axis=1)).max(axis=1), (
        s - np.maximum.accumulate(s, axis=1)
    ).min(axis=1)


def longest_run(x: np.ndarray) -> np.ndarray:
    run = np.zeros(x.shape[0], dtype=np.int64)
    best = np.zeros(x.shape[0], dtype=np.int64)
    for t in range(x.shape[1]):
        run = (run + 1) * x[:, t]
        best = np.maximum(best, run)
    return best


GRID = [
    (alpha, eta_frac, h, tau0)
    for alpha in (0.25, 0.5)
    for eta_frac in (0.5, 1.0)
    for h in (1, 2)
    for tau0 in (LO, (LO + HI) / 2, HI)
]


@pytest.mark.slow
@pytest.mark.parametrize(("length", "scores"), [(8, (LO, 0.5, HI)), (10, (LO, HI))])
@pytest.mark.parametrize(("alpha", "eta_frac", "h", "tau0"), GRID)
def test_every_short_sequence_satisfies_the_lemma_theorem_and_run_bounds(
    length: int, scores: tuple[float, ...], alpha: float, eta_frac: float, h: int, tau0: float
) -> None:
    s, normal = enumerate_sequences(length, scores)
    eta = eta_frac * B
    taus, alarms, signed, tau_end = simulate(s, normal, alpha, eta, h, tau0)
    tol = 1e-12
    # Lemma 1: the threshold stays in [lo - eta alpha (H+1), hi + eta (1-alpha)(H+1)].
    lo_b, hi_b = LO - eta * alpha * (h + 1), HI + eta * (1 - alpha) * (h + 1)
    assert taus.min() >= lo_b - tol and taus.max() <= hi_b + tol
    assert tau_end.min() >= lo_b - tol and tau_end.max() <= hi_b + tol
    # Theorem 1' (signed): -((tau0 - lo)/eta + alpha (H+1)) <= A - alpha K <= (hi - tau0)/eta + (1-alpha)(H+1)
    upper = (HI - tau0) / eta + (1 - alpha) * (h + 1)
    lower = -((tau0 - LO) / eta + alpha * (h + 1))
    assert signed.max() <= upper + tol and signed.min() >= lower - tol
    # Telescoping identity at the end: tau_end = tau0 + eta (A - alpha K).
    np.testing.assert_allclose(tau_end, tau0 + eta * signed[:, -1], atol=1e-12)
    # Corollary 4: every block of consecutive applied updates, not only prefixes.
    block_max, block_min = block_extremes(signed)
    assert block_max.max() <= B / eta + h + 1 + tol and block_min.min() >= -(B / eta + h + 1) - tol
    # Proposition 6 (corrected form): runs of normal windows that all alarm, or all stay quiet.
    storm = longest_run(normal & alarms)
    quiet = longest_run(normal & ~alarms)
    assert storm.max() <= h + _ceil((B / eta + alpha * (h + 1)) / (1 - alpha))
    assert quiet.max() <= h + _ceil((B / eta + (1 - alpha) * (h + 1)) / alpha)


def test_the_enumerated_loop_is_the_library_tracker() -> None:
    rng = np.random.default_rng(7)
    s, normal = enumerate_sequences(8, (LO, 0.5, HI))
    pick = rng.choice(len(s), size=3000, replace=False)
    for alpha, eta_frac, h, tau0 in GRID[::5]:
        taus, alarms, _, _ = simulate(s[pick], normal[pick], alpha, eta_frac * B, h, tau0)
        for row, k in enumerate(pick[:400]):
            tr = DelayedQuantileTracker(alpha=alpha, eta_frac=eta_frac)
            tr.lo, tr.hi, tr._tau = LO, HI, tau0
            pending: deque[tuple[bool, bool]] = deque()
            for t in range(s.shape[1]):
                assert tr.threshold == pytest.approx(taus[row, t], abs=1e-12)
                a = tr.decide(float(s[k, t]))
                assert a == alarms[row, t]
                pending.append((a, bool(normal[k, t])))
                if len(pending) > h:
                    tr.feedback(*pending.popleft())


@pytest.mark.parametrize(("alpha", "eta_frac", "h"), [(0.5, 1.0, 1), (0.25, 0.5, 1), (0.5, 0.5, 1)])
def test_the_run_bounds_are_exact(alpha: float, eta_frac: float, h: int) -> None:
    """Every sequence of length 10, every start: the longest storm and the longest silence equal
    H + ceil(x) (when that fits in 10 windows). For alpha = 0.5, eta = B, H = 1, x = 4 is an
    integer, and the first version's H + 1 + floor(x) = 6 is not attained: the maximum is 5."""
    s, normal = enumerate_sequences(10, (LO, HI))
    eta = eta_frac * B
    storms, quiets = [], []
    for tau0 in (LO, (LO + HI) / 2, HI):
        _, alarms, _, _ = simulate(s, normal, alpha, eta, h, tau0)
        storms.append(int(longest_run(normal & alarms).max()))
        quiets.append(int(longest_run(normal & ~alarms).max()))
    x = (B / eta + alpha * (h + 1)) / (1 - alpha)
    y = (B / eta + (1 - alpha) * (h + 1)) / alpha
    assert max(storms) == min(10, h + _ceil(x))
    assert max(quiets) == min(10, h + _ceil(y))


LOST = -1


def simulate_variable_delays(
    s: np.ndarray, normal: np.ndarray, delay: np.ndarray, alpha: float, eta: float, tau0: float
):
    """Proposition 2's setting: the label of window u arrives after deciding window u + delay[u]
    (delay LOST: never). Several labels may arrive at once and in any order; they are applied
    together before the next decision. Returns decision thresholds, the final threshold and the
    running signed sum."""
    n_seq, length = s.shape
    tau = np.full(n_seq, tau0)
    taus = np.empty((n_seq, length))
    alarms = np.empty((n_seq, length), dtype=bool)
    signed = np.zeros((n_seq, length))
    acc = np.zeros(n_seq)
    for t in range(length):
        taus[:, t] = tau
        alarms[:, t] = np.clip(s[:, t], LO, HI) > tau
        for u in range(t + 1):
            arrive = (delay[:, u] == t - u) & normal[:, u]
            step = (alarms[:, u].astype(float) - alpha) * arrive
            tau = tau + eta * step
            acc = acc + step
        signed[:, t] = acc
    return taus, tau, signed


@pytest.mark.parametrize("alpha", [0.25, 0.5])
@pytest.mark.parametrize("eta_frac", [0.5, 1.0])
def test_variable_out_of_order_and_lost_labels_keep_the_bounds_with_the_maximum_delay(
    alpha: float, eta_frac: float
) -> None:
    """Every sequence of 5 windows: scores in {lo, hi}, any labels, each label delayed by 0, 1 or 2
    windows or lost. Lemma 1 and Theorem 1' hold with H replaced by the maximum delay D = 2, and
    the range bound is attained, so D + 1 cannot be replaced by D."""
    d_max, length = 2, 5
    choices = list(itertools.product((LO, HI), (False, True), (0, 1, 2, LOST)))
    idx = np.array(list(itertools.product(range(len(choices)), repeat=length)), dtype=np.int64)
    s = np.array([c[0] for c in choices])[idx]
    normal = np.array([c[1] for c in choices])[idx]
    delay = np.array([c[2] for c in choices])[idx]
    eta, tol = eta_frac * B, 1e-12
    lo_b, hi_b = LO - eta * alpha * (d_max + 1), HI + eta * (1 - alpha) * (d_max + 1)
    for tau0 in (LO, (LO + HI) / 2, HI - 0.01 * B, HI):
        taus, tau_end, signed = simulate_variable_delays(s, normal, delay, alpha, eta, tau0)
        assert taus.min() >= lo_b - tol and max(taus.max(), tau_end.max()) <= hi_b + tol
        assert tau_end.min() >= lo_b - tol
        upper = (HI - tau0) / eta + (1 - alpha) * (d_max + 1)
        lower = -((tau0 - LO) / eta + alpha * (d_max + 1))
        assert signed.max() <= upper + tol and signed.min() >= lower - tol
        np.testing.assert_allclose(tau_end, tau0 + eta * signed[:, -1], atol=1e-12)
        if tau0 == LO:  # D + 1 quiet windows whose labels all arrive at once reach the floor
            assert tau_end.min() == pytest.approx(lo_b, abs=1e-12)
        if tau0 == HI - 0.01 * B:  # D + 1 alarms decided just below hi, labels arriving together
            assert tau_end.max() == pytest.approx(hi_b - 0.01 * B, abs=1e-12)
            assert tau_end.max() > HI + eta * (1 - alpha) * d_max
