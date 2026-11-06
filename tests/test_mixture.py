"""Exact mixture quantiles behind PROOFS_V2 section 9 (Propositions 7-8)."""

import numpy as np
import pytest
from scipy import stats

from experiments.mixture import FAST_S, first_rise, mixture_quantile, mixture_quantile_of, paths


def test_disjoint_classes_give_the_closed_form_and_a_p95_blind_to_the_stretch():
    """Proposition 8 with the slow class entirely above the fast one: below level 1 - pi the
    quantile is Q_f(p / (1 - pi)); for 0.05 < pi < 0.10 the p95 is Q_s((0.95 - 1 + pi) / pi),
    whatever the stretch of the fast class."""
    slow = stats.uniform(loc=10.0, scale=1.0)
    for pi in (0.06, 0.08, 0.09):
        q95 = []
        for sigma in (1.0, 2.0, 5.0, 9.0):
            fast = stats.uniform(loc=0.0, scale=sigma)
            for p in (0.5, 0.75, 0.9):
                assert mixture_quantile_of(p, pi, fast, slow) == pytest.approx(
                    sigma * p / (1 - pi), rel=1e-9
                )
            q95.append(mixture_quantile_of(0.95, pi, fast, slow))
        np.testing.assert_allclose(q95, 10.0 + (0.95 - 1 + pi) / pi, rtol=1e-9)


def test_overlapping_body_stretch_is_a_path_on_which_the_p95_rises():
    """With overlapping log-normal classes the exact p95 rises strictly along the stretch, so
    Proposition 7 applies: the exact spread is a function of the exact p95 there."""
    slow = paths(n_t=81).query("scenario == 'body_with_slow_tail'")
    assert np.all(np.diff(slow["q95"].to_numpy()) > 0)
    assert np.all(np.diff(slow["spread"].to_numpy()) > 0)
    # ...but slowly: 0.6% by t = 0.1, against 23% for the spread (PROOFS_V2 section 9).
    start, t10 = slow.iloc[0], slow.iloc[8]  # t = 0 and t = 0.1 on the 81-point grid
    assert t10["t"] == pytest.approx(0.1)
    assert t10["q95"] / start["q95"] - 1 == pytest.approx(0.0057, abs=5e-4)
    assert t10["spread"] / start["spread"] - 1 == pytest.approx(0.23, abs=5e-3)


def test_quantiles_match_the_closed_forms():
    assert mixture_quantile(0.9, 0.0, 2.0) == pytest.approx(
        stats.lognorm(FAST_S, scale=2.0).ppf(0.9)
    )
    # The mixture CDF at the returned quantile equals p.
    q = mixture_quantile(0.95, 0.08, 1.5)
    cdf = 0.92 * stats.lognorm(FAST_S, scale=1.5).cdf(q) + 0.08 * stats.lognorm(0.5, scale=8.0).cdf(
        q
    )
    assert cdf == pytest.approx(0.95, abs=1e-9)
    qs = [mixture_quantile(p, 0.05, 1.0) for p in (0.5, 0.75, 0.9, 0.95, 0.99)]
    assert np.all(np.diff(qs) > 0)


def test_the_three_stresses_order_the_statistics_as_stated():
    df = paths(n_t=81)
    body = df[df.scenario == "body_only"]
    # One-factor scale family: every quantile scales with sigma, so the ratios coincide.
    np.testing.assert_allclose(body["spread"] / body["spread"].iloc[0], body["sigma"], rtol=1e-9)
    np.testing.assert_allclose(body["q95"] / body["q95"].iloc[0], body["sigma"], rtol=1e-9)
    slow = df[df.scenario == "body_with_slow_tail"]
    assert first_rise(slow, "spread") < first_rise(slow, "q95") - 0.3  # the spread leads
