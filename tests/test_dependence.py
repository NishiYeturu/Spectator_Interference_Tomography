"""Known-answer checks of the dependence-aware bounds (experiments/dependence.py; audit F06, F07)
and a regeneration check of the committed bounds."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from scipy.stats import binom, t

from experiments import dependence as dep

REPO = Path(__file__).resolve().parents[1]


def test_clopper_pearson_bound_inverts_the_binomial_tail() -> None:
    assert dep.cp_upper(4, 45) == pytest.approx(0.19197631701164247, rel=1e-12)  # Campaign B
    for k, n in ((0, 29), (4, 45), (5, 107), (12, 294)):
        p = dep.cp_upper(k, n)
        assert binom.cdf(k, n, p) == pytest.approx(0.05, abs=1e-9)
    # 29 episodes is the smallest count at which zero forecast-only episodes clears 10 points
    assert dep.cp_upper(0, 29) < 0.10 < dep.cp_upper(0, 28)
    assert dep.cp_upper(3, 3) == 1.0 and dep.cp_upper(0, 0) == 1.0


def test_kish_design_effect_at_the_extremes() -> None:
    # all-or-nothing clusters of five: perfect correlation, design effect 1 + (5 - 1) * 1
    icc, deff = dep.kish(np.array([5.0, 0, 0, 5]), np.array([5.0, 5, 5, 5]))
    assert icc == pytest.approx(1.0) and deff == pytest.approx(5.0)
    # equal cluster rates: the between-cluster mean square is zero, the ICC truncates at zero
    icc, deff = dep.kish(np.array([2.0, 2.0]), np.array([4.0, 4.0]))
    assert icc == 0.0 and deff == 1.0
    # one cluster, or one episode per cluster: no information on clustering
    assert dep.kish(np.array([3.0]), np.array([10.0])) == (0.0, 1.0)


def test_bounds_from_sums_match_their_formulas() -> None:
    s, m = np.array([1.0, 0, 0, 1, 0, 0]), np.array([1.0, 1, 1, 1, 1, 1])
    b = dep.bounds_from_sums(s, m, np.random.default_rng(0), 2000)
    assert b["cp_independent"] == pytest.approx(dep.cp_upper(2, 6))
    assert b["cp_kish"] == pytest.approx(b["cp_independent"])  # singleton clusters: deff 1
    k, p_hat = 6, 2 / 6
    se = math.sqrt(k / (k - 1) * ((s - p_hat * m) ** 2).sum()) / m.sum()
    assert b["cr_t"] == pytest.approx(min(1.0, p_hat + t.ppf(0.95, k - 1) * se))
    assert b["hoeffding_clusters"] == pytest.approx(min(1.0, p_hat + math.sqrt(math.log(20) / 12)))
    assert p_hat <= b["bb_profile"] <= 0.6


def test_the_beta_binomial_bound_grows_with_the_evidence_against_it() -> None:
    m = np.full(10, 5.0)
    lo = dep.bb_profile_upper(np.array([1.0, 0, 0, 0, 0, 0, 0, 0, 0, 0]), m)
    hi = dep.bb_profile_upper(np.array([1.0, 1, 1, 0, 0, 0, 0, 0, 0, 0]), m)
    assert lo < hi


def test_under_independence_the_registered_bound_keeps_its_coverage() -> None:
    """The simulation's own sanity check: with no clustering the exact Clopper-Pearson bound
    wrongly excludes a true 10-point gain in at most 5% of replications (plus Monte Carlo
    error)."""
    sizes = np.ones(45)  # 45 independent episodes, as in Campaign B
    rows = dep.coverage(sizes, 0.10, n_sims=400, n_boot=200, seed=1)
    indep = [r for r in rows if r["dgp"] == "beta_binomial_icc" and r["param"] == 0.0]
    assert len(indep) == 1
    rate = indep[0]["exclusion_rate_cp_independent"]
    assert rate <= 0.05 + 3 * math.sqrt(0.05 * 0.95 / 400)


@pytest.mark.slow
def test_the_committed_observed_bounds_regenerate() -> None:
    committed = pd.read_csv(REPO / "results" / "dependence" / "bounds.csv")
    fresh = dep.observed_bounds()
    assert list(fresh.columns) == list(committed.columns)
    assert len(fresh) == len(committed)
    for c in committed.columns:
        if pd.api.types.is_float_dtype(committed[c]):
            assert np.allclose(fresh[c], committed[c], rtol=1e-9, atol=1e-12), c
        else:
            assert (fresh[c].astype(str) == committed[c].astype(str)).all(), c


def test_the_tabulated_beta_binomial_bound_equals_the_direct_one() -> None:
    """The coverage simulation uses BBTable for speed; it must give the same bound as
    bb_profile_upper on every draw (statistics review B5, 10,000 replications)."""
    from experiments.dependence import DGPS, BBTable, bb_profile_upper

    rng = np.random.default_rng(7)
    for m in (np.array([3.0, 5, 5, 8, 1, 2, 2, 13, 4, 6, 1, 1]), np.full(24, 1.0),
              rng.integers(1, 40, size=30).astype(float)):  # fmt: skip
        table = BBTable(m)
        for gen, params in DGPS.values():
            for s in gen(m, 0.1, params[-1], 40, rng):
                assert table.upper(s) == bb_profile_upper(s, m)
