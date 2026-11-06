"""Choose the day-level bound of PROTOCOL_P4 (HP4-3) by simulation on development structure only.

    python -m experiments.production.day_level_design

Every candidate is a valid one-sided 95% upper bound for the day-averaged share theta of eligible
episodes that only SIT-forecast detects early (independent days, any dependence within a day):
Clopper-Pearson on days with at least one such episode ("round-up"), the predictable plug-in
betting bound ("plugin"), and betting with a fixed fraction c of the largest admissible bet.
Validity does not depend on the choice; power does. The choice is fixed here, before any TEST
day is read: the candidate with the highest mean probability of concluding "bound below 10
points" over theta in {0, 0.01, 0.02} (a gain that is absent or too small to matter), with ties
to the more cautious candidate (smaller c). Coverage at theta = 0.10 is reported as a check.

Simulated structure, from the development days only: 43 days whose numbers of eligible episodes
are drawn from the pooled development days of the six strata (``results/production/chutes/dev.json``);
within a day, an episode is detected only by SIT-forecast with probability p_d, where p_d varies
from day to day as Beta with mean theta and intra-day correlation 0.1. Output:
``results/production/chutes/day_level_design.csv``.
"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
from scipy.stats import beta

from experiments.data import REPO
from experiments.production.day_level import betting_upper

OUT = REPO / "results" / "production" / "chutes"
DAYS, MARGIN, REPS, ICC, SEED = 43, 0.10, 400, 0.1, 20261106
CANDIDATES: tuple[str | float, ...] = ("round-up", "plugin", 0.5, 0.75, 0.9, 0.95)


def dev_episodes_per_day() -> np.ndarray:
    dev = json.loads((OUT / "dev.json").read_text())
    per: dict[str, int] = {}
    for st in dev["strata"].values():
        for split in st["w300"]["splits"].values():
            for d, k in split["eligible_per_day"].items():
                per[d] = per.get(d, 0) + int(k)
    return np.array(sorted(per.values()))


def upper(x: np.ndarray, only: np.ndarray, n: np.ndarray, cand: str | float) -> float:
    if cand == "round-up":
        k, days = int((only > 0).sum()), len(n)
        return 1.0 if k >= days else float(beta.ppf(0.95, k + 1, days - k))
    return betting_upper(x, grid=801, bet=cand)


def simulate() -> pd.DataFrame:
    rng = np.random.default_rng(SEED)
    pool = dev_episodes_per_day()
    pool = pool[pool > 0]
    rows = []
    for theta in (0.0, 0.01, 0.02, 0.05, 0.10):
        hits = dict.fromkeys(CANDIDATES, 0)
        for _ in range(REPS):
            n = rng.choice(pool, size=DAYS)
            if theta == 0.0:
                p = np.zeros(DAYS)
            else:  # Beta with mean theta and correlation ICC between episodes of one day
                a = theta * (1 - ICC) / ICC
                b = (1 - theta) * (1 - ICC) / ICC
                p = rng.beta(a, b, size=DAYS)
            only = rng.binomial(n, p)
            x = only / n
            for c in CANDIDATES:
                hits[c] += upper(x, only, n, c) < MARGIN
        for c in CANDIDATES:
            rows.append(
                {"theta": theta, "candidate": str(c), "p_bound_below_margin": hits[c] / REPS}
            )
    return pd.DataFrame(rows)


def main() -> None:
    res = simulate()
    res.to_csv(OUT / "day_level_design.csv", index=False)
    small = (
        res[res["theta"].isin([0.0, 0.01, 0.02])]
        .groupby("candidate")["p_bound_below_margin"]
        .mean()
    )
    order = {str(c): i for i, c in enumerate(CANDIDATES)}
    best = max(small.index, key=lambda c: (round(small[c], 6), -order[c]))
    print(res.pivot(index="candidate", columns="theta", values="p_bound_below_margin").round(3))
    print("chosen:", best, "mean power at theta <= 0.02:", round(float(small[best]), 3))


if __name__ == "__main__":
    main()
