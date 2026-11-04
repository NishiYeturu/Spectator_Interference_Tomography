"""Registered analyses of a production evaluation (docs/PROTOCOL_P.md section 5).

    python -m experiments.production.analyze results/production/freeinference/test

Reads the per-stratum outputs of ``experiments.production.run`` and writes, next to them:

- ``paired.csv``: SIT-forecast against every other detector, per-run tracking at alpha = 0.05,
  eligible episodes, per stratum and pooled over strata (exact McNemar, Wilcoxon on leads,
  day-cluster bootstrap of the recall difference, Holm within each scope);
- ``equivalence.json``: HP2 and its co-primary bound, pooled and first-episode-per-day;
- ``calibration.csv``: false-alarm rate on normal windows per stratum, detector, rule and alpha,
  with a day-cluster bootstrap interval, and the Theorem 1 bound for the chained tracker;
- ``auroc.csv``: threshold-free separation of pre-breach from normal windows for the detectors
  whose window scores are kept.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import beta, binomtest, mannwhitneyu

from experiments.data import HORIZON
from experiments.stats import holm, mcnemar_exact, paired_comparisons

REF, LEVEL = "sit-forecast", "sit-level"
PRIMARY = {"rule": "track", "alpha": 0.05, "seed": 0}
MARGIN = 0.10


def cp_upper(k: int, n: int, level: float = 0.95) -> float:
    return 1.0 if n == 0 or k >= n else float(beta.ppf(level, k + 1, n - k))


def _primary(ep: pd.DataFrame) -> pd.DataFrame:
    m = (ep["rule"] == PRIMARY["rule"]) & np.isclose(ep["alpha"], PRIMARY["alpha"])
    return ep[m & (ep["seed"] == PRIMARY["seed"])]


def first_per_run(ep: pd.DataFrame) -> pd.DataFrame:
    """Each run's first eligible episode (episodes from different days are treated as independent)."""
    el = ep[ep["eligible"]]
    first = el.groupby("run_id")["onset"].transform("min")
    return el[el["onset"] == first]


def equivalence(ep: pd.DataFrame) -> dict[str, float]:
    el = ep[ep["eligible"]]
    det = el.pivot_table(
        index=["run_id", "onset"], columns="method", values="early", aggfunc="first"
    )
    if REF not in det or LEVEL not in det:
        return {"n": 0}
    mc = mcnemar_exact(det[REF].astype(bool), det[LEVEL].astype(bool))
    n = len(det)
    return {
        "n": n,
        "only_forecast": mc["only_a"],
        "only_level": mc["only_b"],
        "both": mc["both"],
        "neither": mc["neither"],
        "mcnemar_p": mc["p"],
        "recall_forecast": float(det[REF].mean()),
        "recall_level": float(det[LEVEL].mean()),
        "upper95_p_only_forecast": cp_upper(int(mc["only_a"]), n),
        "margin": MARGIN,
        "equivalence_shown": bool(cp_upper(int(mc["only_a"]), n) < MARGIN),
    }


def calibration(runs: pd.DataFrame, n_boot: int = 2000, seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    rows = []
    keys = ["dataset", "method", "rule", "alpha", "seed"]
    for key, g in runs[runs["seed"] == 0].groupby(keys):
        fa = g["fa_count"].to_numpy(float)
        nn = g["n_normal"].to_numpy(float)
        tot = nn.sum()
        rate = fa.sum() / tot if tot else np.nan
        if len(g) > 1 and tot:
            idx = rng.integers(0, len(g), size=(n_boot, len(g)))
            num, den = fa[idx].sum(1), nn[idx].sum(1)
            boot = np.where(den > 0, num / np.maximum(den, 1), np.nan)
            lo, hi = np.nanpercentile(boot, [2.5, 97.5])
        else:
            lo = hi = np.nan
        row = dict(zip(keys, key, strict=True))
        row.update({"n_normal": int(tot), "fa_rate": rate, "fa_lo": lo, "fa_hi": hi})
        if row["rule"] == "track-chain" and tot:
            b = float(g["score_range"].iloc[0])
            eta = float(g["eta"].iloc[0])
            row["thm1_bound"] = (b / eta + HORIZON + 1) / tot
            row["within_3pts"] = bool(abs(rate - row["alpha"]) <= 0.03)
        rows.append(row)
    return pd.DataFrame(rows)


def auroc(win: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for (ds, method), g in _primary(win).groupby(["dataset", "method"]):
        pos = g.loc[g["class"] == 1, "score"].to_numpy(float)
        neg = g.loc[g["class"] == 0, "score"].to_numpy(float)
        pos, neg = pos[np.isfinite(pos)], neg[np.isfinite(neg)]
        if len(pos) and len(neg):
            u = mannwhitneyu(pos, neg, alternative="two-sided").statistic
            rows.append({"dataset": ds, "method": method, "auroc": u / (len(pos) * len(neg)),
                         "n_pre_breach": len(pos), "n_normal": len(neg)})  # fmt: skip
    return pd.DataFrame(rows)


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("root", type=Path)
    a = ap.parse_args()
    dirs = sorted(d for d in a.root.iterdir() if (d / "episodes.csv").exists())
    if not dirs:
        sys.exit(f"no stratum results under {a.root}")
    eps = pd.concat([pd.read_csv(d / "episodes.csv") for d in dirs], ignore_index=True)
    runs = pd.concat([pd.read_csv(d / "runs.csv") for d in dirs], ignore_index=True)
    wins = [d / "windows.parquet" for d in dirs if (d / "windows.parquet").exists()]
    prim = _primary(eps)
    others = [m for m in prim["method"].unique() if m != REF]
    paired = []
    for scope, g in [("pooled", prim), *prim.groupby("dataset")]:
        if not g["eligible"].any():
            paired.append(pd.DataFrame([{"scope": scope, "reference": REF, "n_episodes": 0}]))
            continue
        t = paired_comparisons(g, REF, others)
        t.insert(0, "scope", scope)
        paired.append(t)
    pt = pd.concat(paired, ignore_index=True)
    pt.to_csv(a.root / "paired.csv", index=False)
    firsts = first_per_run(prim[prim["method"] == REF]).set_index(["run_id", "onset"]).index
    is_first = prim.set_index(["run_id", "onset"]).index.isin(firsts)
    eq = {
        "pooled": equivalence(prim),
        "first_episode_per_day": equivalence(prim[is_first]),
        "per_stratum": {ds: equivalence(g) for ds, g in prim.groupby("dataset")},
    }
    per = [v.get("mcnemar_p", 1.0) for v in eq["per_stratum"].values()]
    for (_ds, v), p in zip(eq["per_stratum"].items(), holm(per) if per else [], strict=False):
        v["mcnemar_p_holm_strata"] = p
    # Sign of the pooled discordance, for the record: a two-sided exact binomial on discordants.
    pooled = eq["pooled"]
    if pooled.get("n"):
        d = int(pooled["only_forecast"]) + int(pooled["only_level"])
        pooled["discordant"] = d
        pooled["binom_p"] = binomtest(int(pooled["only_forecast"]), d).pvalue if d else 1.0
    (a.root / "equivalence.json").write_text(json.dumps(eq, indent=1, default=float))
    cal = calibration(runs)
    cal.to_csv(a.root / "calibration.csv", index=False)
    if wins:
        auroc(pd.concat([pd.read_parquet(w) for w in wins], ignore_index=True)).to_csv(
            a.root / "auroc.csv", index=False
        )
    chain = cal[(cal["rule"] == "track-chain")]
    print(json.dumps(eq["pooled"], indent=1, default=float))
    print(json.dumps(eq["first_episode_per_day"], indent=1, default=float))
    print(
        chain.pivot_table(index=["dataset", "method"], columns="alpha", values="fa_rate").round(3)
    )


if __name__ == "__main__":
    main()
