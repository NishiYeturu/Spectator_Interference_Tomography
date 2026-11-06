"""What the spread adds to the p95 level in a finite window, by direction of the change (v0.2).

    python -m experiments.theory_v2

v0.1's ``experiments/theory.py`` (kept unchanged; its output is part of v0.1's manifest)
computes the gain in effective sample size from adding the spread to the level for a change of
*scale*, where every quantile grows in proportion. The remediation's mathematics review (A1)
showed that the v0.2 text read that figure as covering location-scale changes. This script adds
the other direction: a change of *location*, where every quantile moves by the same amount. The
exact spread does not move then, so it carries no signal, but its sampling noise is correlated
with the p95's, and the best linear combination uses it as a control variate:
gain = rho^2 / (1 - rho^2), with rho the asymptotic correlation of the sample p95 and spread.

For each latency model and each spread (p90-p75, the registered SIT feature; p90-p50, the other
pair in the grid), it reports the asymptotic gain (Bahadur covariance of sample quantiles) for
a scale change and for a location change, and a Monte Carlo gain at n = 50 requests per window
for the location change (the covariance estimated from 200,000 simulated windows). Output:
``results/theory/efficiency_v2.csv``.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import stats

from experiments.data import REPO
from experiments.theory import MODELS, P_HI, P

PAIRS = {"p90-p75": 0.75, "p90-p50": 0.50}


def _cov_quantiles(dist: stats.rv_continuous, p_lo: float) -> np.ndarray:
    """Asymptotic covariance (times n) of the sample (p95, p90 - p_lo)."""

    def f(u: float) -> float:
        return float(dist.pdf(dist.ppf(u)))

    def cov(a: float, b: float) -> float:
        a, b = min(a, b), max(a, b)
        return a * (1 - b) / (f(a) * f(b))

    c_ll = cov(P, P)
    c_ss = cov(P_HI, P_HI) + cov(p_lo, p_lo) - 2 * cov(p_lo, P_HI)
    c_ls = cov(P, P_HI) - cov(P, p_lo)
    return np.array([[c_ll, c_ls], [c_ls, c_ss]])


def gain(cov_m: np.ndarray, m: np.ndarray) -> float:
    """Increase in effective sample size of the best linear combination over the level alone,
    for signal m = d(mean of (level, spread))/d(parameter) and covariance cov_m."""
    w = np.linalg.solve(cov_m, m)
    return float(m @ w) / (m[0] ** 2 / cov_m[0, 0]) - 1.0


def signal(dist: stats.rv_continuous, p_lo: float, direction: str) -> np.ndarray:
    q = dist.ppf
    if direction == "scale":  # every quantile grows in proportion
        return np.array([q(P), q(P_HI) - q(p_lo)], dtype=float)
    if direction == "location":  # every quantile moves by the same amount
        return np.array([1.0, 0.0])
    raise ValueError(direction)


def monte_carlo_location_gain(
    dist: stats.rv_continuous, p_lo: float, n: int = 50, reps: int = 200_000, seed: int = 0
) -> float:
    """Location-change gain at n requests per window: the finite-n covariance of the sample
    (p95, spread) from simulated windows, with the location signal (1, 0)."""
    rng = np.random.default_rng(seed)
    x = dist.rvs(size=(reps, n), random_state=rng)
    qs = np.quantile(x, [P, P_HI, p_lo], axis=1)
    level, spread = qs[0], qs[1] - qs[2]
    return gain(np.cov(np.vstack([level, spread])), np.array([1.0, 0.0]))


def main() -> None:
    rows = []
    for name, dist, _ in MODELS:
        for pair, p_lo in PAIRS.items():
            cm = _cov_quantiles(dist, p_lo)
            rho = float(cm[0, 1] / np.sqrt(cm[0, 0] * cm[1, 1]))
            rows.append({
                "model": name,
                "spread": pair,
                "corr_level_spread": rho,
                "gain_scale": gain(cm, signal(dist, p_lo, "scale")),
                "gain_location": gain(cm, signal(dist, p_lo, "location")),
                "gain_location_mc_n50": monte_carlo_location_gain(dist, p_lo),
            })  # fmt: skip
    df = pd.DataFrame(rows)
    out = REPO / "results" / "theory"
    out.mkdir(parents=True, exist_ok=True)
    df.to_csv(out / "efficiency_v2.csv", index=False)
    print(df.round(4).to_string(index=False))


if __name__ == "__main__":
    main()
