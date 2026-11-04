"""Exact mixture quantiles behind PROOFS_V2 section 9 (Propositions 7-8)."""

import numpy as np
import pytest
from scipy import stats

from experiments.mixture import FAST_S, first_rise, mixture_quantile, paths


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
