"""When does the p90-p75 spread move before the p95? Exact paths for a two-class latency mixture.

    python -m experiments.mixture

Companion of ``docs/PROOFS_V2.md`` section 9 (Propositions 7-8). A window's latency is a mixture
of a fast class (share ``1 - pi``, log-normal with median ``sigma``) and a slow class (share
``pi``, log-normal with median 8, far above the fast class). Three stresses, each over a ramp
``t`` in [0, 1]:

- ``body_with_slow_tail``: ``pi = 0.08`` (a slow subpopulation holds the top 5%), the fast
  class stretches, ``sigma = 1 + 3 t``;
- ``body_only``: no slow class (``pi = 0``), the same stretch: a one-factor scale family;
- ``tail_growth``: ``sigma = 1``, the slow share grows, ``pi = 0.01 + 0.09 t``.

For each stress the script reports when each statistic first rises 25% above its value at
``t = 0`` (exact quantiles), and, by Monte Carlo with 50, 200 and 1,000 requests per window over
a 40-window ramp, how often the empirical spread exceeds its own pre-ramp 95th percentile before the
empirical p95 does (the first-crossing comparison of HB4). Output:
``results/theory/mixture_paths.csv`` and ``results/theory/mixture_first_crossing.csv``.
Synthetic, theory checks only.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from scipy import optimize, stats

from experiments.data import REPO

FAST_S, SLOW_S, SLOW_MEDIAN = 0.5, 0.5, 8.0
SCENARIOS = {
    "body_with_slow_tail": lambda t: (0.08, 1.0 + 3.0 * t),
    "body_only": lambda t: (0.0, 1.0 + 3.0 * t),
    "tail_growth": lambda t: (0.01 + 0.09 * t, 1.0),
}


def mixture_quantile_of(p: float, pi: float, fast: Any, slow: Any) -> float:
    """Exact p-quantile of ``(1 - pi) fast + pi slow`` (frozen scipy distributions on (0, inf))."""
    if pi <= 0:
        return float(fast.ppf(p))

    def cdf(x: float) -> float:
        return float((1 - pi) * fast.cdf(x) + pi * slow.cdf(x)) - p

    hi = max(float(fast.ppf(0.999999)), float(slow.ppf(0.999999)))
    return float(optimize.brentq(cdf, 1e-9, hi))


def mixture_quantile(p: float, pi: float, sigma: float) -> float:
    """Exact p-quantile of (1 - pi) LogN(log sigma, FAST_S) + pi LogN(log 8, SLOW_S)."""
    fast = stats.lognorm(FAST_S, scale=sigma)
    slow = stats.lognorm(SLOW_S, scale=SLOW_MEDIAN)
    return mixture_quantile_of(p, pi, fast, slow)


def paths(n_t: int = 201) -> pd.DataFrame:
    rows = []
    for name, f in SCENARIOS.items():
        for t in np.linspace(0, 1, n_t):
            pi, sigma = f(t)
            q = {p: mixture_quantile(p, pi, sigma) for p in (0.75, 0.9, 0.95)}
            rows.append(
                {"scenario": name, "t": t, "pi": pi, "sigma": sigma, "q75": q[0.75],
                 "q90": q[0.9], "q95": q[0.95], "spread": q[0.9] - q[0.75]}
            )  # fmt: skip
    return pd.DataFrame(rows)


def first_rise(df: pd.DataFrame, col: str, rise: float = 0.25) -> float:
    base = float(df[col].iloc[0])
    hit = df.loc[df[col] >= (1 + rise) * base, "t"]
    return float(hit.iloc[0]) if len(hit) else float("nan")


def sample(pi: float, sigma: float, n: int, rng: np.random.Generator) -> np.ndarray:
    slow = rng.random(n) < pi
    out = rng.lognormal(np.log(sigma), FAST_S, n)
    out[slow] = rng.lognormal(np.log(SLOW_MEDIAN), SLOW_S, int(slow.sum()))
    return out


def first_crossing(n: int = 50, ramp: int = 40, pre: int = 200, reps: int = 2000, seed: int = 0):  # type: ignore[no-untyped-def]
    """Share of ramps in which the spread first exceeds its pre-ramp 95th percentile earlier
    than the p95 does, later, at the same window, or never before the end of the ramp."""
    rng = np.random.default_rng(seed)
    rows = []
    for name, f in SCENARIOS.items():
        pi0, s0 = f(0.0)
        base = np.array([sample(pi0, s0, n, rng) for _ in range(pre)])
        thr_p95 = np.quantile(np.quantile(base, 0.95, axis=1), 0.95)
        thr_spr = np.quantile(
            np.quantile(base, 0.9, axis=1) - np.quantile(base, 0.75, axis=1), 0.95
        )
        counts = {"spread_first": 0, "p95_first": 0, "same_window": 0, "neither": 0}
        for _ in range(reps):
            t_p = t_s = None
            for k in range(ramp):
                x = sample(*f((k + 1) / ramp), n, rng)
                q = np.quantile(x, [0.75, 0.9, 0.95])
                if t_p is None and q[2] > thr_p95:
                    t_p = k
                if t_s is None and q[1] - q[0] > thr_spr:
                    t_s = k
                if t_p is not None and t_s is not None:
                    break
            if t_p is None and t_s is None:
                counts["neither"] += 1
            elif t_p is None or (t_s is not None and t_s < t_p):
                counts["spread_first"] += 1
            elif t_s is None or t_p < t_s:
                counts["p95_first"] += 1
            else:
                counts["same_window"] += 1
        rows.append({"scenario": name, "reps": reps, **{k: v / reps for k, v in counts.items()}})
    return pd.DataFrame(rows)


def main() -> None:
    df = paths()
    out = REPO / "results" / "theory"
    out.mkdir(parents=True, exist_ok=True)
    summary = []
    for name, g in df.groupby("scenario", sort=False):
        summary.append(
            {
                "scenario": name,
                "t_spread_up_25pct": first_rise(g, "spread"),
                "t_p95_up_25pct": first_rise(g, "q95"),
                "spread_ratio_end": float(g["spread"].iloc[-1] / g["spread"].iloc[0]),
                "p95_ratio_end": float(g["q95"].iloc[-1] / g["q95"].iloc[0]),
            }
        )
    s = pd.DataFrame(summary)
    df.to_csv(out / "mixture_paths.csv", index=False)
    s.to_csv(out / "mixture_summary.csv", index=False)
    fc = pd.concat(
        [
            first_crossing(n=n, reps=reps).assign(n=n)
            for n, reps in ((50, 2000), (200, 500), (1000, 500))
        ],
        ignore_index=True,
    )
    fc.to_csv(out / "mixture_first_crossing.csv", index=False)
    print(s.round(3).to_string(index=False))
    print(fc.round(3).to_string(index=False))


if __name__ == "__main__":
    main()
