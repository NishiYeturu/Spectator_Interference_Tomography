"""Prospective precision and power planning for Campaign B (docs/PROTOCOL_B.md, section 6).

    python -m experiments.power_b

The confirmatory question is whether the pre-tail spread adds early warning to a forecaster that
already sees the level. With ``n`` eligible TEST episodes, let ``a`` be the episodes only
SIT-forecast detects early and ``b`` those only SIT-level detects. Early recall differs by
``(a - b) / n <= a / n``, so a one-sided upper confidence bound on ``P(only SIT-forecast)`` bounds
the recall gain the spread can bring. Two quantities are planned here, both exact (binomial):

1. **Precision.** The probability that the one-sided 95% Clopper-Pearson upper bound on
   ``P(only SIT-forecast)`` falls below a margin (10 points of recall), as a function of ``n`` and
   of the true probability ``p_a``.
2. **Power.** The probability that the exact two-sided McNemar test at level 0.05 rejects, for
   discordance patterns ``(p_a, p_b)``, by simulation of the multinomial counts.

Both assume independent episodes; episodes of one run are not, so the protocol also reports the
first-episode-only bound and a bootstrap over whole runs. Output: ``results/planning/power_b.csv``
and a printed summary. Nothing here reads campaign data.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import beta, binom, binomtest

from experiments.data import REPO

OUT = REPO / "results" / "planning"
MARGIN = 0.10


def cp_upper_one_sided(k: int, n: int, level: float = 0.95) -> float:
    """One-sided upper Clopper-Pearson bound for ``k`` successes in ``n`` trials."""
    if n == 0:
        return 1.0
    if k >= n:
        return 1.0
    return float(beta.ppf(level, k + 1, n - k))


def p_bound_below(n: int, p_a: float, margin: float = MARGIN) -> float:
    """P(upper bound on P(only SIT-forecast) < margin) when the true probability is ``p_a``."""
    ks = np.arange(n + 1)
    ok = np.array([cp_upper_one_sided(int(k), n) < margin for k in ks])
    return float(binom.pmf(ks[ok], n, p_a).sum())


def mcnemar_power(
    n: int, p_a: float, p_b: float, reps: int = 4000, seed: int = 0, level: float = 0.05
) -> float:
    """Simulated power of the exact two-sided McNemar test for discordance ``(p_a, p_b)``."""
    rng = np.random.default_rng(seed)
    counts = rng.multinomial(n, [p_a, p_b, 1.0 - p_a - p_b], size=reps)
    rej = 0
    for a, b, _ in counts:
        d = int(a + b)
        if d and binomtest(int(a), d, 0.5).pvalue < level:
            rej += 1
    return rej / reps


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--out", type=Path, default=OUT)
    a = ap.parse_args()
    rows = []
    for n in (6, 20, 30, 40, 50, 60, 80):
        for p_a in (0.0, 0.01, 0.02, 0.05):
            rows.append(
                {
                    "quantity": "P(upper bound < 10 points)",
                    "n": n,
                    "p_only_forecast": p_a,
                    "p_only_level": np.nan,
                    "value": p_bound_below(n, p_a),
                    "bound_if_zero": cp_upper_one_sided(0, n),
                    "bound_if_one": cp_upper_one_sided(1, n),
                }
            )
        for p_a, p_b in ((0.10, 0.0), (0.15, 0.02), (0.20, 0.02)):
            rows.append(
                {
                    "quantity": "McNemar power",
                    "n": n,
                    "p_only_forecast": p_a,
                    "p_only_level": p_b,
                    "value": mcnemar_power(n, p_a, p_b),
                    "bound_if_zero": np.nan,
                    "bound_if_one": np.nan,
                }
            )
    df = pd.DataFrame(rows)
    a.out.mkdir(parents=True, exist_ok=True)
    df.to_csv(a.out / "power_b.csv", index=False)
    with pd.option_context("display.width", 140):
        print(df.round(3).to_string(index=False))


if __name__ == "__main__":
    main()
