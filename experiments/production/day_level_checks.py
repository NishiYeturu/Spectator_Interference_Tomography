"""Checks of the registered day-level bound of Study P4 (post hoc; HP4-3 itself is unchanged).

    python -m experiments.production.day_level_checks

1. **A second implementation.** The fixed-bet betting bound is recomputed here with code written
   separately from ``day_level.py`` (vectorized over the grid of candidate means), on the TEST
   days, and must agree with the registered number.
2. **Two variants on the TEST days.** (a) Days in reverse order: the running capital depends on
   the order, the guarantee does not. (b) The final-time bound, which rejects a candidate mean m
   only if the capital *at the last day* reaches 1/alpha. It is valid without assuming that days
   share one mean: for independent days with means mu_d and a fixed bet, the expected final
   capital at m = average of the mu_d is prod_d (1 - lam (mu_d - m)) <= 1 by the inequality of
   arithmetic and geometric means, so Markov's inequality applies. The registered (running)
   bound needs the days to share the mean theta (identically distributed days, as its estimand,
   "a new day", presumes).
3. **Coverage under other dependence and size patterns.** With the 43 TEST days' own numbers of
   eligible episodes, the rate at which each bound wrongly falls below 10 points when the true
   (average) share is exactly 10 points: identically distributed days with intra-day correlation
   0.1 and 0.3; all-or-nothing days (every episode of a day only-forecast or none); and, for the
   heterogeneous case, a linear trend in the day mean from 0 to 20 points and from 20 to 0, five
   days carrying the whole share, and 70% quiet days followed by a block of high days. The last
   shows that the running (registered) bound needs identically distributed days: it then wrongly
   excludes the average far more often than 5%, while the final-time form does not. 4,000
   replications per setting.

Output: ``results/production/chutes/test/day_level_checks.json``.
"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd

from experiments.data import REPO
from experiments.production.day_level import PRIMARY_BET, betting_upper, day_shares

ROOT = REPO / "results" / "production" / "chutes" / "test"
ALPHA, MARGIN, REPS, SEED = 0.05, 0.10, 4000, 20261107
GRID = np.linspace(0.0, 1.0, 2001)


def bound(x: np.ndarray, final_only: bool = False, c: float = PRIMARY_BET) -> float:
    """Upper confidence bound: the largest grid mean not rejected (separate implementation)."""
    m = GRID[1:-1][:, None]  # 0 and 1 handled below
    lam = c / (1.0 - m)
    k = np.cumprod(1.0 - lam * (x[None, :] - m), axis=1)
    reject = (k[:, -1] if final_only else k.max(axis=1)) >= 1.0 / ALPHA
    ok = np.r_[True, ~reject, not bool(np.any(x < 1.0))]
    return float(GRID[np.nonzero(ok)[0].max()])


def simulate(sizes: np.ndarray, rng: np.random.Generator) -> dict[str, dict[str, float]]:
    d = len(sizes)

    def iid(icc: float):  # type: ignore[no-untyped-def]
        a, b = MARGIN * (1 - icc) / icc, (1 - MARGIN) * (1 - icc) / icc
        return lambda: rng.binomial(sizes, rng.beta(a, b, d)) / sizes

    def trend(up: bool):  # type: ignore[no-untyped-def]
        mu = np.linspace(0.0, 2 * MARGIN, d)
        mu = mu if up else mu[::-1]
        return lambda: rng.binomial(sizes, mu) / sizes

    def few_days():  # type: ignore[no-untyped-def]
        # whole days of only-forecast episodes: four days at 1 and one at 0.3, so the average of
        # the 43 day means is exactly the margin, at random positions in each replication
        def draw():  # type: ignore[no-untyped-def]
            mu = np.zeros(d)
            pos = rng.permutation(d)[:5]
            mu[pos[:4]], mu[pos[4]] = 1.0, MARGIN * d - 4.0
            return rng.binomial(sizes, mu) / sizes

        return draw

    def step():  # type: ignore[no-untyped-def]
        # quiet days first, then a block of high days: the case the running bound cannot handle
        # (counterexample from the final AI review pass)
        k = round(0.7 * d)
        mu = np.r_[np.zeros(k), np.full(d - k, MARGIN * d / (d - k))]
        return lambda: rng.binomial(sizes, mu) / sizes

    settings = {
        "identical days, intra-day correlation 0.1": iid(0.1),
        "identical days, intra-day correlation 0.3": iid(0.3),
        "all-or-nothing days": lambda: (rng.random(d) < MARGIN).astype(float),
        "trend 0 to 20 points (heterogeneous)": trend(True),
        "trend 20 to 0 points (heterogeneous)": trend(False),
        "five days carry the share (heterogeneous)": few_days(),
        "quiet days, then a block of high days (heterogeneous)": step(),
    }
    out = {}
    for name, draw in settings.items():
        run = fin = 0
        for _ in range(REPS):
            x = draw()
            run += bound(x) < MARGIN
            fin += bound(x, final_only=True) < MARGIN
        out[name] = {
            "running_false_exclusion": run / REPS,
            "final_time_false_exclusion": fin / REPS,
        }
        print(name, out[name], flush=True)
    return out


def main() -> None:
    res: dict[str, object] = {"post_hoc": True, "alpha": ALPHA, "margin": MARGIN, "reps": REPS}
    rng = np.random.default_rng(SEED)
    ep = pd.concat(
        pd.read_csv(p) for p in sorted(ROOT.glob("cu-*/episodes.csv"))
    )  # all strata, the registered setting is selected by day_shares' caller below
    ep = ep[(ep["rule"] == "track") & np.isclose(ep["alpha"], 0.05) & (ep["seed"] == 0)]
    ds = day_shares(ep)
    x = ds["p"].to_numpy(float)
    reg = betting_upper(x, bet=PRIMARY_BET)
    mine = bound(x)
    res["test"] = {
        "days": len(x),
        "registered_bound": reg,
        "separate_implementation": mine,
        "agree": abs(reg - mine) < 1e-9,
        "reverse_order": bound(x[::-1]),
        "final_time": bound(x, final_only=True),
    }
    print(res["test"], flush=True)
    res["coverage_at_margin"] = simulate(ds["n"].to_numpy(int), rng)
    (ROOT / "day_level_checks.json").write_text(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
