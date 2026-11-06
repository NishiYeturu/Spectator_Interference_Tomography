"""Day-level analysis of a paired early-warning comparison: the estimand for a new, independent day.

    python -m experiments.production.day_level results/production/chutes/test

Registered for the one-year serving trace (``docs/PROTOCOL_P4.md`` section 3); applied to the
earlier traces only post hoc. The registered statements of the earlier studies are about an
episode drawn from the observed trace period (episode-weighted, independent episodes assumed).
A statement about a new day needs days as the units, which this module provides.

Estimand. For a day d with at least one eligible episode, let p_d be the share of its eligible
episodes (all strata pooled) that SIT-forecast detects early and SIT-level does not, and q_d the
reverse share. The day-level discordance theta = E[p_d] and the day-level gain
delta = E[p_d - q_d] average over the population of days, each day weighted equally. Days are
assumed independent and identically distributed; episodes within a day may depend on each other
in any way, so no assumption is made inside a day.

Inference (every bound below is valid for independent, identically distributed days, with no
assumption inside a day). [Corrected after registration, deviation D2 of docs/PROTOCOL_P4.md: an
earlier wording said "independent days". With days of different means the running bounds can
fail badly; experiments/production/day_level_checks.py shows a case and a final-time form that
covers the average of the observed days' means instead. The computation is unchanged.]

- **Primary:** ``theta_upper95``, a one-sided 95% upper confidence bound on theta: the betting
  bound of Waudby-Smith and Ramdas (2024, "Estimating means of bounded random variables by
  betting", JRSS B) with a fixed bet, lam = c / (1 - m) with c = ``PRIMARY_BET`` = 0.95, against
  each candidate mean m on a grid. ``no_meaningful_gain_on_a_new_day`` when the bound is below the
  10-point margin of the earlier protocols; because the gain delta <= theta, the bound caps it.
  The fixed bet was chosen before any TEST day was read, by simulation on the development days'
  structure (``experiments/production/day_level_design.py``): among the candidates below, the most
  likely to conclude when theta is 0, 0.01 or 0.02. Any fixed c in (0, 1) gives a valid bound.
- Secondary: ``upper95_day_any_only_forecast``, Clopper-Pearson on the days with at least one
  episode that only SIT-forecast detects (it bounds P(p_d > 0) >= theta), and
  ``theta_upper95_plugin``, the betting bound with WSR's predictable plug-in bets truncated at
  c = 1/2. Both are valid and, with many episodes per day, far more conservative.
- ``sign_test_p``: exact two-sided sign test over days with p_d != q_d (does SIT-forecast detect a
  larger share of a day's episodes than SIT-level on more days than the reverse?).
- Days are taken in time order, which the bets require; any fixed order keeps the bound valid.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import binomtest

from experiments.production.analyze import (
    LEVEL,
    MARGIN,
    PRIMARY,
    REF,
    _paired,
    calendar_day,
    cp_upper,
)

ALPHA = 0.05
#: Fixed bet fraction of the primary bound (chosen in day_level_design.py before TEST was read).
PRIMARY_BET = 0.95


def _capital_reject(
    x: np.ndarray, m: float, alpha: float = ALPHA, bet: float | str = "plugin"
) -> bool:
    """Whether the hypothesis "mean >= m" is rejected at level alpha by betting against it.

    The capital K_t = prod_i (1 - lam_i (x_i - m)) with lam_i in [0, 1 / (1 - m)) chosen from
    x_1..x_{i-1} only stays positive for x in [0, 1] and is a supermartingale when the mean is at
    least m, because each factor has expectation 1 - lam_i (mean - m) <= 1. By Ville's inequality
    it ever reaches 1/alpha with probability at most alpha. ``bet`` is either a fixed fraction c in
    (0, 1), lam = c / (1 - m) at every step, or "plugin": the predictable plug-in bets of
    Waudby-Smith and Ramdas (2024), truncated at c = 1/2.
    """
    if m <= 0.0:
        return False  # the hypothesis mean >= 0 is always true
    if m >= 1.0:
        return bool(np.any(x < 1.0))  # mean >= 1 means every value is 1
    mu, var = 0.5, 0.25  # WSR's prior guesses for the running mean and variance
    cap, s, s2 = 1.0, 0.0, 0.0
    for i, xi in enumerate(x):
        t = i + 1
        if bet == "plugin":
            lam = math.sqrt(2.0 * math.log(1.0 / alpha) / (var * t * math.log(1.0 + t)))
            lam = min(lam, 0.5 / (1.0 - m))
        else:
            lam = float(bet) / (1.0 - m)
        cap *= 1.0 - lam * (xi - m)
        if cap >= 1.0 / alpha:
            return True
        s += xi
        mu = (0.5 + s) / (t + 1)
        s2 += (xi - mu) ** 2
        var = (0.25 + s2) / (t + 1)
    return False


def betting_upper(
    x: np.ndarray, alpha: float = ALPHA, grid: int = 2001, bet: float | str = "plugin"
) -> float:
    """One-sided (1 - alpha) upper confidence bound for the common mean of independent [0, 1]
    values with that mean (identically distributed in mean; corrected wording, deviation D2).

    The confidence set is every m in [0, 1] whose hypothesis "mean >= m" is not rejected; the
    bound is its supremum on a grid of step 1/(grid - 1).
    """
    x = np.asarray(x, dtype=float)
    if x.size == 0:
        return 1.0
    if np.any((x < 0) | (x > 1)):
        raise ValueError("values must lie in [0, 1]")
    if bet != "plugin" and not 0.0 < float(bet) < 1.0:
        raise ValueError("a fixed bet fraction must lie in (0, 1)")
    ms = np.linspace(0.0, 1.0, grid)
    kept = [m for m in ms if not _capital_reject(x, float(m), alpha, bet)]
    return float(max(kept)) if kept else 0.0


def day_shares(ep: pd.DataFrame) -> pd.DataFrame:
    """Per day with at least one eligible episode: episodes, p_d (only SIT-forecast), q_d."""
    det = _paired(ep)
    if det.empty or REF not in det or LEVEL not in det:
        return pd.DataFrame(columns=["day", "n", "only_forecast", "only_level", "p", "q"])
    det = det.reset_index()
    det["day"] = det["run_id"].map(calendar_day)
    f, lv = det[REF].astype(bool), det[LEVEL].astype(bool)
    det["only_f"], det["only_l"] = f & ~lv, lv & ~f
    g = det.groupby("day").agg(n=("only_f", "size"), only_forecast=("only_f", "sum"),
                               only_level=("only_l", "sum")).reset_index()  # fmt: skip
    g["p"] = g["only_forecast"] / g["n"]
    g["q"] = g["only_level"] / g["n"]
    return g.sort_values("day", key=lambda s: s.map(_day_key)).reset_index(drop=True)


def _day_key(day: str) -> tuple[int, str]:
    digits = "".join(ch for ch in day if ch.isdigit())
    return (int(digits) if digits else -1, day)


def analyse(ep: pd.DataFrame) -> dict[str, float | int | bool]:
    d = day_shares(ep)
    if d.empty:
        return {"days": 0}
    wins = int((d["p"] > d["q"]).sum())
    losses = int((d["p"] < d["q"]).sum())
    k = int((d["only_forecast"] > 0).sum())
    x = d["p"].to_numpy()
    ub = betting_upper(x, bet=PRIMARY_BET)
    return {
        "days": len(d),
        "episodes": int(d["n"].sum()),
        "days_with_only_forecast": k,
        "theta_hat": float(d["p"].mean()),
        "delta_hat": float((d["p"] - d["q"]).mean()),
        "theta_upper95": ub,
        "bet": PRIMARY_BET,
        "margin": MARGIN,
        "no_meaningful_gain_on_a_new_day": bool(ub < MARGIN),
        "upper95_day_any_only_forecast": cp_upper(k, len(d)),
        "theta_upper95_plugin": betting_upper(x),
        "days_forecast_wins": wins,
        "days_level_wins": losses,
        "sign_test_p": float(binomtest(wins, wins + losses).pvalue) if wins + losses else 1.0,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("root", type=Path)
    a = ap.parse_args()
    dirs = sorted(d for d in a.root.iterdir() if (d / "episodes.csv").exists())
    eps = pd.concat([pd.read_csv(d / "episodes.csv") for d in dirs], ignore_index=True)
    m = (eps["rule"] == PRIMARY["rule"]) & np.isclose(eps["alpha"], PRIMARY["alpha"])
    res = {"primary": analyse(eps[m & (eps["seed"] == PRIMARY["seed"])])}
    chain = (eps["rule"] == "track-chain") & np.isclose(eps["alpha"], PRIMARY["alpha"])
    # descriptive only: chained tracking carries the threshold across days, so its day shares are
    # not independent and its bound has no guarantee (noted in the final AI review pass)
    res["chained_tracking"] = analyse(eps[chain & (eps["seed"] == PRIMARY["seed"])])
    (a.root / "day_level.json").write_text(json.dumps(res, indent=1, default=float))
    print(json.dumps(res, indent=1, default=float))


if __name__ == "__main__":
    main()
