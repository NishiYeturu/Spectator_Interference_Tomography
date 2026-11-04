"""Signal-to-noise of the p95 level versus the p90-p75 spread (paper section 5.1, eq. snr).

For a location-scale latency model whose stochastic part is multiplied by (1 + delta) (a
proportional slowdown for the scale families), the asymptotic SNR per unit delta and per sqrt(n)
follows from the Bahadur representation of sample quantiles. We also check the ordering at a
finite window size by Monte Carlo (synthetic).

H2 asks what the spread adds to a model that already sees the level, so the script also computes,
from the same joint (Bahadur) covariance of the sample quantiles, the SNR of the best linear
combination of level and spread relative to the level alone: the gain in effective sample size
from adding the spread, for the p90-p75 pair and for the p90-p50 pair (the other pair in the
pre-registered grid).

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


def joint_gain(
    dist: stats.rv_continuous, p_lo: float = P_LO, p_hi: float = P_HI
) -> tuple[float, float, float]:
    """Gain in effective sample size from adding the spread to the level, and their correlation.

    Sample quantiles are asymptotically jointly normal with covariance a(1-b)/(n f(z_a) f(z_b))
    for a <= b. With signal m = d(mean)/d(delta) of (p95, spread) and covariance S, the best
    linear combination has SNR^2 = m' S^-1 m; the level alone has m_1^2 / S_11. Returns
    (SNR^2 combined / SNR^2 level - 1, correlation of level and spread, sign of the spread's
    weight in the best combination).
    """

    def q(u: float) -> float:
        return float(dist.ppf(u))

    def f(u: float) -> float:
        return float(dist.pdf(dist.ppf(u)))

    def cov(a: float, b: float) -> float:
        a, b = min(a, b), max(a, b)
        return a * (1 - b) / (f(a) * f(b))

    m = np.array([q(P), q(p_hi) - q(p_lo)])
    c_ll = cov(P, P)
    c_ss = cov(p_hi, p_hi) + cov(p_lo, p_lo) - 2 * cov(p_lo, p_hi)
    c_ls = cov(P, p_hi) - cov(P, p_lo)
    cov_m = np.array([[c_ll, c_ls], [c_ls, c_ss]])
    w = np.linalg.solve(cov_m, m)
    gain = float(m @ w) / (m[0] ** 2 / c_ll) - 1.0
    return gain, float(c_ls / np.sqrt(c_ll * c_ss)), float(np.sign(w[1] * w[0]))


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
        gain, corr, sign = joint_gain(dist)
        gain50, _, _ = joint_gain(dist, p_lo=0.50)
        rows.append(
            {
                "model": name,
                "snr_level": lv,
                "snr_spread": sp,
                "ratio": lv / sp,
                "sample_ratio": (lv / sp) ** 2,
                "mc_level_n50": mlv,
                "mc_spread_n50": msp,
                "gain_level_plus_spread": gain,
                "corr_level_spread": corr,
                "spread_weight_sign": sign,
                "gain_level_plus_spread_p50": gain50,
            }
        )
    df = pd.DataFrame(rows)
    out = REPO / "results" / "theory"
    out.mkdir(parents=True, exist_ok=True)
    df.to_csv(out / "efficiency.csv", index=False)
    lines = [
        r"\begin{table}[t]",
        r"\centering",
        r"\caption{Signal-to-noise ratio, per unit relative increase $\kappa$ of the stochastic "
        r"part of latency (a proportional slowdown for the scale families) and per $\sqrt{n}$, of "
        r"the window p95 (level) and the p90$-$p75 spread, from (\ref{eq:snr}). Samples $\times$: "
        r"the factor by which the spread alone needs more requests per window for the same SNR. "
        r"Gain: the increase in effective sample size from adding the spread to the level (best "
        r"linear combination, same joint covariance, requests independent within a window), the "
        r"single-window analogue of what the ablation H2 tests. "
        r"Monte Carlo values at $n = 50$ requests (synthetic) confirm the ordering. "
        r"Source: \texttt{results/theory/efficiency.csv}.}",
        r"\label{tab:efficiency}",
        r"\small",
        r"\begin{tabular}{lrrrrrr}",
        r"\toprule",
        r"Latency model & SNR level & SNR spread & MC level & MC spread & Samples $\times$ "
        r"& Gain \\",
        r"\midrule",
    ]
    for r in rows:
        lines.append(
            f"{r['model']} & {r['snr_level']:.2f} & {r['snr_spread']:.2f} & "
            f"{r['mc_level_n50']:.2f} & {r['mc_spread_n50']:.2f} & {r['sample_ratio']:.1f} & "
            f"{100 * r['gain_level_plus_spread']:.1f}\\% \\\\"
        )
    lines += [r"\bottomrule", r"\end{tabular}", r"\end{table}"]
    gen = REPO / "paper" / "generated"
    gen.mkdir(parents=True, exist_ok=True)
    (gen / "tab_efficiency.tex").write_text("\n".join(lines) + "\n")
    print(df.round(3).to_string(index=False))


if __name__ == "__main__":
    main()
