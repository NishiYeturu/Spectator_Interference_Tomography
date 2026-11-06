"""Calibration edge cases found by the remediation's mathematics review (A3, A8): infinite
calibration scores, degenerate calibration spans of large magnitude, and a zero step."""

from __future__ import annotations

import math
from collections import deque

import numpy as np

from sit.calibrate import DelayedQuantileTracker, split_conformal_threshold, tracking_bound

ALPHA, H = 0.05, 4


def test_split_conformal_keeps_its_guarantee_when_scores_can_be_infinite() -> None:
    """Exchangeable scores with a 10% atom at +inf: dropping the calibration atoms while a test
    +inf alarms gave 14% false alarms at a 5% target; ranking them at the top keeps <= 5%."""
    rng = np.random.default_rng(0)
    rates = []
    for _ in range(400):
        draw = lambda n: np.where(rng.random(n) < 0.1, np.inf, rng.random(n))  # noqa: E731
        tau = split_conformal_threshold(draw(200), ALPHA)
        test = draw(2000)
        rates.append(np.mean(test > tau))
    assert np.mean(rates) <= ALPHA + 0.005


def test_nan_is_still_dropped_and_the_tracker_range_stays_finite() -> None:
    tr = DelayedQuantileTracker(alpha=ALPHA)
    tr.fit([0.1, 0.2, np.nan, 0.3, np.inf] + [0.15] * 30)
    assert math.isfinite(tr.lo) and math.isfinite(tr.hi) and tr.lo < tr.hi
    assert tr.lo <= tr.threshold <= tr.hi


def _decisions(tr: DelayedQuantileTracker, scores: list[float]) -> list[bool]:
    pend: deque[bool] = deque()
    out = []
    for s in scores:
        a = tr.decide(s)
        out.append(a)
        pend.append(a)
        if len(pend) > H:
            tr.feedback(pend.popleft(), True)
    return out


def test_equal_calibration_scores_of_large_magnitude_still_track() -> None:
    """With an absolute 1e-9 span floor, equal CAL-B scores of 1e4 left steps of about one ulp
    and the tracker settled at 9% false alarms (1e6: alarms on every window)."""
    for level in (1e4, 1e6, 1e8):
        tr = DelayedQuantileTracker(alpha=ALPHA)
        tr.fit([level] * 50)
        assert tr.eta > 0 and tr.eta * ALPHA > 1e3 * math.ulp(level)
        rng = np.random.default_rng(1)
        k = 20_000
        scores = list(level + tr.score_range * (rng.random(k) - 0.5))
        al = _decisions(tr, scores)
        fa = float(np.mean(al[: k - H]))
        bound = tracking_bound(tr.score_range, tr.eta, H, k - H)
        assert abs(fa - ALPHA) <= bound, (level, fa, bound)


def test_the_bound_helper_is_infinite_without_a_step() -> None:
    assert tracking_bound(0.0, 0.0, H, 1000) == math.inf
    assert tracking_bound(1.0, 0.02, H, 0) == math.inf
