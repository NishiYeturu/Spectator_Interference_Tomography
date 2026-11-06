"""Proposition 7 and its limits (docs/PROOFS_V2.md section 9; audit F09).

On a single one-parameter path with a strictly monotone exact p95, the exact spread q90 - q75 is a
function of the exact p95, possibly a non-monotone one. With two latent factors it is not, and it
can then carry predictive information about a later breach that the exact p95 lacks, although the
p95 is strictly monotone in each factor separately. All quantiles here are exact (closed form).
"""

from __future__ import annotations

import math

import numpy as np
from scipy import stats

Z = {p: stats.norm.ppf(p) for p in (0.75, 0.90, 0.95)}


def normal_q(p: float, mu: np.ndarray | float, sigma: np.ndarray | float) -> np.ndarray:
    return np.asarray(mu + sigma * Z[p])


def shifted_exp_q(p: float, m: float, s: float) -> float:
    """Quantile of m + s E, E ~ Exp(1): a fixed service time plus an exponential wait."""
    return m - s * math.log(1.0 - p)


def test_on_location_and_scale_paths_the_spread_is_a_monotone_function_of_the_p95() -> None:
    theta = np.linspace(0.0, 3.0, 301)
    for mu, sigma in ((theta, np.ones_like(theta)), (np.zeros_like(theta), 1.0 + theta)):
        q95 = normal_q(0.95, mu, sigma)
        spread = normal_q(0.90, mu, sigma) - normal_q(0.75, mu, sigma)
        assert np.all(np.diff(q95) > 0)
        assert np.all(np.diff(spread) >= -1e-12)  # g constant (location) or increasing (scale)


def test_a_strictly_rising_p95_can_carry_a_spread_that_rises_and_falls() -> None:
    """Proposition 7's alarm remark: g need not be monotone, so a spread alarm replicates as a
    two-sided (bounded) set of p95 values, not a one-sided threshold on the p95."""
    theta = np.linspace(0.0, 1.0, 1001)
    mu, sigma = 3.0 * theta, 1.0 + 0.5 * np.sin(np.pi * theta)
    q95 = normal_q(0.95, mu, sigma)
    spread = normal_q(0.90, mu, sigma) - normal_q(0.75, mu, sigma)
    assert np.all(np.diff(q95) > 0)  # one path, strictly monotone p95: Proposition 7 applies
    assert np.any(np.diff(spread) > 0) and np.any(np.diff(spread) < 0)
    c = float(np.quantile(spread, 0.6))
    alarm_q95 = q95[spread > c]
    inside = (q95 >= alarm_q95.min()) & (q95 <= alarm_q95.max())
    assert np.all(spread[inside] > c)  # the alarm set is an interval of p95 values ...
    assert q95.max() > alarm_q95.max() and q95.min() < alarm_q95.min()  # ... bounded on both sides


def test_with_two_factors_equal_p95_does_not_mean_equal_spread_or_equal_future() -> None:
    """Shifted exponential (m, s): the exact p95 rises strictly in m and in s, yet two states with
    the same p95 have different spreads, and a load rise that scales the wait by 1.5 breaches an
    SLO of 8 from one state and not from the other."""
    z95 = -math.log(0.05)
    m1, s1 = 3.0, 1.0
    q95 = shifted_exp_q(0.95, m1, s1)
    m2, s2 = 0.0, q95 / z95
    assert math.isclose(shifted_exp_q(0.95, m2, s2), q95, rel_tol=1e-12)
    spread1 = shifted_exp_q(0.90, m1, s1) - shifted_exp_q(0.75, m1, s1)
    spread2 = shifted_exp_q(0.90, m2, s2) - shifted_exp_q(0.75, m2, s2)
    assert math.isclose(spread1, math.log(2.5)) and spread2 > 1.9 * spread1
    # strictly monotone in each factor separately
    grid = np.linspace(0.1, 5, 50)
    assert np.all(np.diff([shifted_exp_q(0.95, g, 1.0) for g in grid]) > 0)
    assert np.all(np.diff([shifted_exp_q(0.95, 1.0, g) for g in grid]) > 0)
    # predictive information: the same exact p95 now, different breach outcomes next window
    slo, k = 8.0, 1.5
    nxt1, nxt2 = shifted_exp_q(0.95, m1, k * s1), shifted_exp_q(0.95, m2, k * s2)
    assert nxt1 < slo < nxt2

    # a breach rule that depends on theta only through q95 (the sufficiency assumption) cannot
    # tell the states apart: it gives the same answer for both, as Proposition 7 would
    def through_p95(m: float, s: float) -> bool:
        return shifted_exp_q(0.95, m, s) * k > slo

    assert through_p95(m1, s1) == through_p95(m2, s2)
