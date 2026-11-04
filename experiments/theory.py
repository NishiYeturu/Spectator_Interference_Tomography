"""Signal-to-noise of the p95 level versus the p90-p75 spread (paper section 5.1, eq. snr).

For a location-scale latency model whose stochastic part is multiplied by (1 + delta), the
asymptotic SNR per unit delta and per sqrt(n) follows from the Bahadur representation of sample
quantiles. We also check the ordering at a finite window size by Monte Carlo (synthetic).

    python -m experiments.theory
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import stats

from experiments.data import REPO

P, P_LO, P_HI = 0.95, 0.75, 0.90
MODELS = [
    ("Normal (scale about the mean)", stats.norm(), "scale"),
    ("Shifted exponential (queueing delay)", stats.expon(), "scale"),
    ("Gamma, shape 2", stats.gamma(2.0), "scale"),
    ("Log-normal, sigma = 0.5", stats.lognorm(0.5), "scale"),
    ("Log-normal, sigma = 1.0", stats.lognorm(1.0), "scale"),
]


def asymptotic(dist: stats.rv_continuous) -> tuple[float, float]:
    def q(u: float) -> float:
        return float(dist.ppf(u))

    def f(u: float) -> float:
        return float(dist.pdf(dist.ppf(u)))

    level = q(P) * f(P) / np.sqrt(P * (1 - P))
    v = (
        P_HI * (1 - P_HI) / f(P_HI) ** 2
        + P_LO * (1 - P_LO) / f(P_LO) ** 2
        - 2 * P_LO * (1 - P_HI) / (f(P_LO) * f(P_HI))
    )
    spread = (q(P_HI) - q(P_LO)) / np.sqrt(v)
    return float(level), float(spread)


def monte_carlo(
    dist: stats.rv_continuous, n: int = 50, delta: float = 0.2, reps: int = 20000, seed: int = 0
) -> tuple[float, float]:
    """Finite-n SNR: (mean change) / (sd under baseline) for each statistic, per sqrt(n)."""
    rng = np.random.default_rng(seed)
    base = dist.rvs(size=(reps, n), random_state=rng)
    slow = dist.rvs(size=(reps, n), random_state=rng) * (1 + delta)
    out = []
    for stat in ("level", "spread"):
        if stat == "level":
            a = np.quantile(base, P, axis=1)
            b = np.quantile(slow, P, axis=1)
        else:
            a = np.quantile(base, P_HI, axis=1) - np.quantile(base, P_LO, axis=1)
            b = np.quantile(slow, P_HI, axis=1) - np.quantile(slow, P_LO, axis=1)
        out.append(float((b.mean() - a.mean()) / a.std() / delta / np.sqrt(n)))
    return out[0], out[1]


def main() -> None:
    rows = []
    for name, dist, _ in MODELS:
        lv, sp = asymptotic(dist)
        mlv, msp = monte_carlo(dist)
        rows.append(
            {
                "model": name,
                "snr_level": lv,
                "snr_spread": sp,
                "ratio": lv / sp,
                "sample_ratio": (lv / sp) ** 2,
                "mc_level_n50": mlv,
                "mc_spread_n50": msp,
            }
        )
    df = pd.DataFrame(rows)
    out = REPO / "results" / "theory"
    out.mkdir(parents=True, exist_ok=True)
    df.to_csv(out / "efficiency.csv", index=False)
    lines = [
        r"\begin{table}[t]",
        r"\centering",
        r"\caption{Signal-to-noise ratio, per unit proportional slowdown and per $\sqrt{n}$, of "
        r"the window p95 (level) and the p90$-$p75 spread, from (\ref{eq:snr}). The last "
        r"column is the factor by which the spread needs more requests per window for the same "
        r"SNR. Monte Carlo values at $n = 50$ requests (synthetic) confirm the ordering. "
        r"Source: \texttt{results/theory/efficiency.csv}.}",
        r"\label{tab:efficiency}",
        r"\small",
        r"\begin{tabular}{lrrrrr}",
        r"\toprule",
        r"Latency model & SNR level & SNR spread & MC level & MC spread & Samples $\times$ \\",
        r"\midrule",
    ]
    for r in rows:
        lines.append(
            f"{r['model']} & {r['snr_level']:.2f} & {r['snr_spread']:.2f} & "
            f"{r['mc_level_n50']:.2f} & {r['mc_spread_n50']:.2f} & {r['sample_ratio']:.1f} \\\\"
        )
    lines += [r"\bottomrule", r"\end{tabular}", r"\end{table}"]
    gen = REPO / "paper" / "generated"
    gen.mkdir(parents=True, exist_ok=True)
    (gen / "tab_efficiency.tex").write_text("\n".join(lines) + "\n")
    print(df.round(3).to_string(index=False))


if __name__ == "__main__":
    main()
