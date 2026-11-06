"""An elementary fact behind the one-year trace's crossing-order description (docs/MATH_REPORT.md,
result B): when a slow class whose support lies above the fast class's grows from share 0, the
mixture's p-quantile stays in the fast class, at the fast class's quantile of level p / (1 - w),
until the slow share w exceeds 1 - p, and is in the slow class after. So the p95 reaches the slow
class at w = 0.05, the p90 at 0.10 and the p75 at 0.25: a breach driven by slow requests is
reached by the p95 first, while the spread's two quantiles are still in the fast class."""

from __future__ import annotations

import numpy as np
import pytest
from scipy import stats


def mixture_quantile(
    p: float, w: float, fast: stats.rv_continuous, slow: stats.rv_continuous
) -> float:
    """Exact p-quantile of (1 - w) * fast + w * slow when slow's support lies above fast's."""
    if w < 1 - p:
        return float(fast.ppf(p / (1 - w)))
    return float(slow.ppf((p - (1 - w)) / w))


@pytest.mark.parametrize("w", [0.0, 0.02, 0.049, 0.051, 0.08, 0.12, 0.3])
def test_exact_quantiles_of_a_growing_slow_class_match_large_samples(w: float) -> None:
    fast = stats.uniform(0.0, 1.0)  # bounded fast class on [0, 1]
    slow = stats.uniform(5.0, 1.0)  # slow class on [5, 6], above it
    rng = np.random.default_rng(0)
    n = 400_000
    k = rng.binomial(n, w)
    x = np.r_[fast.rvs(n - k, random_state=rng), slow.rvs(k, random_state=rng)]
    w_hat = k / n  # the formula is checked at the sample's own slow share
    for p in (0.75, 0.9, 0.95):
        assert np.quantile(x, p) == pytest.approx(mixture_quantile(p, w_hat, fast, slow), abs=0.01)


def test_the_p95_enters_the_slow_class_first_and_the_spread_later() -> None:
    fast, slow = stats.uniform(0.0, 1.0), stats.uniform(5.0, 1.0)
    ws = np.linspace(0.0, 0.3, 3001)
    first = {}
    for p in (0.75, 0.9, 0.95):
        q = np.array([mixture_quantile(p, w, fast, slow) for w in ws])
        first[p] = ws[np.argmax(q >= 5.0)]
    assert first[0.95] == pytest.approx(0.05, abs=1e-3)
    assert first[0.9] == pytest.approx(0.10, abs=1e-3)
    assert first[0.75] == pytest.approx(0.25, abs=1e-3)
    # below w = 0.05 the spread is the fast class's spread at rescaled levels
    w = 0.04
    spread = mixture_quantile(0.9, w, fast, slow) - mixture_quantile(0.75, w, fast, slow)
    assert spread == pytest.approx((0.9 - 0.75) / (1 - w))


def test_with_an_exponential_body_the_p95_accelerates_as_the_slow_share_nears_five_percent() -> (
    None
):
    fast, slow = stats.expon(), stats.uniform(50.0, 1.0)
    q = {
        p: [mixture_quantile(p, w, fast, slow) for w in (0.0, 0.03, 0.049)]
        for p in (0.75, 0.9, 0.95)
    }
    rise95 = q[0.95][2] / q[0.95][0]
    spread = [q[0.9][i] - q[0.75][i] for i in range(3)]
    assert (
        rise95 > 2.0 > spread[2] / spread[0] > 1.0
    )  # the p95 more than doubles, the spread does not
