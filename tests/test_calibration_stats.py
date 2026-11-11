from __future__ import annotations

import math

import numpy as np
import pytest

from reckon.calibration import one_per_episode, split_conformal_threshold, tracking_bound
from reckon.stats import holm, mcnemar_exact, paired_diff_ci, ratio_ci, wilson


def test_split_conformal_rank() -> None:
    s = np.arange(1.0, 20.0)  # n = 19
    assert split_conformal_threshold(s, 0.1) == 18.0
    assert split_conformal_threshold(s, 0.05) == 19.0
    assert split_conformal_threshold(s[:18], 0.05) == math.inf
    assert split_conformal_threshold([], 0.1) == math.inf
    assert split_conformal_threshold([1.0, np.nan, 2.0], 0.4) == 2.0
    with pytest.raises(ValueError):
        split_conformal_threshold(s, 1.0)


@pytest.mark.parametrize("alpha", [0.05, 0.1, 0.2])
def test_split_conformal_coverage_when_exchangeable(alpha: float) -> None:
    rng = np.random.default_rng(int(alpha * 100))
    n, reps = 100, 20000
    cal = rng.standard_t(3, size=(reps, n))
    test = rng.standard_t(3, size=reps)
    k = math.ceil((n + 1) * (1 - alpha))
    rate = np.mean(test > np.sort(cal, axis=1)[:, k - 1])
    assert alpha - 1 / (n + 1) - 0.01 <= rate <= alpha + 0.01


def test_one_per_episode_draws_only_usable_steps() -> None:
    rng = np.random.default_rng(0)
    scores = np.arange(12.0).reshape(4, 3)
    usable = np.array([[1, 0, 0], [0, 0, 0], [1, 0, 1], [0, 0, 1]], dtype=bool)
    out = one_per_episode(scores, usable, rng)
    assert len(out) == 2 and out[0] in (0.0, 6.0) and out[1] in (8.0, 11.0)


def test_tracking_bound() -> None:
    assert tracking_bound(1.0, 0.1, 3, 100) == pytest.approx(0.14)
    assert tracking_bound(1.0, 0.0, 3, 100) == math.inf


def test_wilson_and_mcnemar_and_holm() -> None:
    lo, hi = wilson(50, 100)
    assert lo == pytest.approx(0.4038, abs=1e-3) and hi == pytest.approx(0.5962, abs=1e-3)
    assert wilson(0, 0) == (0.0, 1.0)
    a = np.array([1] * 10 + [0] * 10)
    assert mcnemar_exact(a, a) == 1.0
    b = a.copy()
    b[10:18] = 1  # 8 discordant pairs, all one way
    assert mcnemar_exact(a, b) == pytest.approx(2 * 0.5**8)
    assert holm([0.01, 0.04, 0.03]) == pytest.approx([0.03, 0.06, 0.06])


def test_bootstrap_intervals_cover_the_point_estimate() -> None:
    rng = np.random.default_rng(1)
    a, b = rng.random(500) < 0.6, rng.random(500) < 0.5
    m, lo, hi = paired_diff_ci(a, b, rng)
    assert lo <= m <= hi and m == pytest.approx(a.mean() - b.mean())
    r, lo, hi = ratio_ci(rng.integers(0, 3, 400), np.full(400, 10), rng)
    assert lo <= r <= hi
    assert math.isnan(ratio_ci(np.zeros(3), np.zeros(3), rng)[0])
