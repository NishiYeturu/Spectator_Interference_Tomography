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

Added after the registered analysis ran (post hoc, labelled as such in ``robustness.json`` and
``gbt_seeds.csv``, and in ``docs/PROTOCOL_P.md`` deviation P2): the Holm correction of the
per-stratum equivalence bound, which the protocol registered but the first version omitted;
cluster-robust versions of the equivalence bound; the HP2 comparison under chained tracking; and
the GBT comparison over all ten seeds.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from scipy.stats import beta, binom, binomtest, mannwhitneyu

from experiments.data import HORIZON
from experiments.stats import complete_pivot, holm, mcnemar_exact, paired_comparisons

REF, LEVEL = "sit-forecast", "sit-level"
PRIMARY = {"rule": "track", "alpha": 0.05, "seed": 0}
MARGIN = 0.10
N_BOOT_CLUSTER = 10_000


def cp_upper(k: float, n: float, level: float = 0.95) -> float:
    """One-sided Clopper-Pearson upper bound; ``k`` and ``n`` may be effective (non-integer)."""
    return 1.0 if n <= 0 or k >= n else float(beta.ppf(level, k + 1, n - k))


def _primary(ep: pd.DataFrame, rule: str = PRIMARY["rule"]) -> pd.DataFrame:
    m = (ep["rule"] == rule) & np.isclose(ep["alpha"], PRIMARY["alpha"])
    return ep[m & (ep["seed"] == PRIMARY["seed"])]


def _paired(ep: pd.DataFrame) -> pd.DataFrame:
    """Eligible episodes with one boolean column per method (index: run_id, onset)."""
    el = ep[ep["eligible"]]
    piv = el.pivot_table(
        index=["run_id", "onset"], columns="method", values="early", aggfunc="first"
    )
    return complete_pivot(piv, list(piv.columns))


def calendar_day(run_id: str) -> str:
    """The trace day of a run: FreeInference ``model/provider/2026-08-17``, BurstGPT ``.../day077``."""
    return run_id.rsplit("/", 1)[-1]


def first_per_run(ep: pd.DataFrame) -> pd.DataFrame:
    """Each run's first eligible episode (episodes from different days are treated as independent)."""
    el = ep[ep["eligible"]]
    first = el.groupby("run_id")["onset"].transform("min")
    return el[el["onset"] == first]


def equivalence(ep: pd.DataFrame) -> dict[str, float]:
    det = _paired(ep)
    if REF not in det or LEVEL not in det:
        return {"n": 0}
    mc = mcnemar_exact(det[REF].astype(bool), det[LEVEL].astype(bool))
    n = len(det)
    k = int(mc["only_a"])
    return {
        "n": n,
        "only_forecast": mc["only_a"],
        "only_level": mc["only_b"],
        "both": mc["both"],
        "neither": mc["neither"],
        "mcnemar_p": mc["p"],
        "recall_forecast": float(det[REF].mean()),
        "recall_level": float(det[LEVEL].mean()),
        "upper95_p_only_forecast": cp_upper(k, n),
        "margin": MARGIN,
        "equivalence_shown": bool(cp_upper(k, n) < MARGIN),
        # Exact one-sided p of H0: P(only SIT-forecast) >= margin; below 0.05 exactly when the
        # bound is below the margin.
        "equivalence_p": float(binom.cdf(k, n, MARGIN)),
    }


def _design_effect(y: np.ndarray, cluster: np.ndarray) -> dict[str, float]:
    """ANOVA intra-cluster correlation of a binary outcome and the Kish design effect."""
    g = pd.DataFrame({"y": y.astype(float), "c": cluster}).groupby("c")["y"]
    m, s = g.size().to_numpy(float), g.sum().to_numpy(float)
    n, k = float(m.sum()), len(m)
    out = {"clusters": k, "icc": np.nan, "design_effect": np.nan, "n_eff": np.nan}
    if k < 2 or n <= k:
        return out
    ybar = s.sum() / n
    msb = float(((s / m - ybar) ** 2 * m).sum()) / (k - 1)
    msw = float((s - s**2 / m).sum()) / (n - k)
    m0 = (n - float((m**2).sum()) / n) / (k - 1)
    den = msb + (m0 - 1) * msw
    icc = max(0.0, (msb - msw) / den) if den > 0 else 0.0
    deff = 1.0 + (float((m**2).sum()) / n - 1.0) * icc
    out.update({"icc": icc, "design_effect": deff, "n_eff": n / deff})
    return out


def _cluster_upper(only: np.ndarray, cluster: np.ndarray, seed: int = 0) -> float:
    """95th percentile of P(only SIT-forecast) over a bootstrap of whole clusters."""
    g = pd.DataFrame({"y": only.astype(float), "c": cluster}).groupby("c")["y"]
    s, m = g.sum().to_numpy(float), g.size().to_numpy(float)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(s), size=(N_BOOT_CLUSTER, len(s)))
    return float(np.quantile(s[idx].sum(1) / m[idx].sum(1), 0.95))


def robustness(
    eps: pd.DataFrame, prim: pd.DataFrame, widths: dict[str, float] | None = None
) -> dict[str, Any]:
    """Dependence checks of the HP2-equivalence conclusion. Post hoc for FreeInference and
    BurstGPT; for the coding-agent trace the hour-cluster bound is registered (PROTOCOL_P3)."""
    det = _paired(prim)
    out: dict[str, Any] = {"post_hoc": True}
    if REF in det and LEVEL in det and len(det):
        only = (det[REF].astype(bool) & ~det[LEVEL].astype(bool)).to_numpy()
        runs = det.index.get_level_values("run_id").to_numpy()
        onsets = det.index.get_level_values("onset").to_numpy()
        days = np.array([calendar_day(r) for r in runs])
        k, n = int(only.sum()), len(only)
        clusters = [("stratum_day", runs), ("calendar_day", days)]
        if widths:
            ds_of_run = prim.drop_duplicates("run_id").set_index("run_id")["dataset"]
            w = np.array([widths[ds_of_run[r]] for r in runs])
            hours = np.floor(onsets * w / 3600.0).astype(int)
            clusters.append(("utc_hour", np.array([f"{d}T{h:02d}" for d, h in zip(days, hours, strict=True)])))  # fmt: skip
        for name, cl in clusters:
            de = _design_effect(only, cl)
            out[f"cluster_{name}"] = {
                **de,
                "bootstrap_upper95": _cluster_upper(only, cl),
                "design_effect_upper95": cp_upper(k / de["design_effect"], de["n_eff"])
                if np.isfinite(de["design_effect"])
                else np.nan,
                "largest_cluster_only_forecast": int(pd.Series(only).groupby(cl).sum().max()),
            }
        out["fragility"] = {
            "only_forecast": k,
            "n": n,
            "upper95": cp_upper(k, n),
            "upper95_with_one_more_only_forecast": cp_upper(k + 1, n),
        }
    out["chained_tracking"] = equivalence(_primary(eps, "track-chain"))
    out["chained_tracking_per_stratum"] = {
        ds: equivalence(g) for ds, g in _primary(eps, "track-chain").groupby("dataset")
    }
    return out


def gbt_seeds(eps: pd.DataFrame) -> pd.DataFrame:
    """SIT-forecast against GBT for every GBT seed (the testbed protocol reports seed ranges)."""
    base = eps[(eps["rule"] == PRIMARY["rule"]) & np.isclose(eps["alpha"], PRIMARY["alpha"])]
    ref = base[(base["method"] == REF) & (base["seed"] == 0)]
    rows = []
    for seed, g in base[base["method"] == "gbt"].groupby("seed"):
        det = _paired(pd.concat([ref, g], ignore_index=True))
        if REF not in det or "gbt" not in det or not len(det):
            continue
        mc = mcnemar_exact(det[REF].astype(bool), det["gbt"].astype(bool))
        rows.append({"seed": int(seed), "n": len(det), "recall_gbt": float(det["gbt"].mean()),
                     "recall_forecast": float(det[REF].mean()), "only_forecast": mc["only_a"],
                     "only_gbt": mc["only_b"], "mcnemar_p": mc["p"]})  # fmt: skip
    return pd.DataFrame(rows)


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
    # The registered Holm correction across strata also covers the per-stratum equivalence.
    per_eq = [v.get("equivalence_p", 1.0) for v in eq["per_stratum"].values()]
    for (_ds, v), p in zip(eq["per_stratum"].items(), holm(per_eq) if per_eq else [], strict=False):
        v["equivalence_p_holm_strata"] = p
        v["equivalence_shown_holm"] = bool(p < 0.05)
    # Sign of the pooled discordance, for the record: a two-sided exact binomial on discordants.
    pooled = eq["pooled"]
    if pooled.get("n"):
        d = int(pooled["only_forecast"]) + int(pooled["only_level"])
        pooled["discordant"] = d
        pooled["binom_p"] = binomtest(int(pooled["only_forecast"]), d).pvalue if d else 1.0
    # Stratum directories are named by the stratum tag that the episodes carry as "dataset".
    widths = {d.name: float(json.loads((d / "meta.json").read_text())["width_s"]) for d in dirs}
    # Hour clusters are registered for the coding-agent trace only (PROTOCOL_P3). For the other
    # traces their dependence analysis is experiments/dependence.py, labelled post hoc; adding it
    # here would put a decision field that no protocol registered into their equivalence.json.
    hour_clusters_registered = all(name.startswith("ghcp-") for name in widths)
    rob = robustness(eps, prim, widths if hour_clusters_registered else None)
    hour = rob.get("cluster_utc_hour")
    if pooled.get("n") and hour:
        # PROTOCOL_P3's co-primary decision: both bounds below the margin (post hoc elsewhere).
        pooled["upper95_design_effect_utc_hour"] = hour["design_effect_upper95"]
        pooled["equivalence_shown_cp_and_hour_clusters"] = bool(
            pooled["upper95_p_only_forecast"] < MARGIN and hour["design_effect_upper95"] < MARGIN
        )
    (a.root / "equivalence.json").write_text(json.dumps(eq, indent=1, default=float))
    (a.root / "robustness.json").write_text(json.dumps(rob, indent=1, default=float))
    gs = gbt_seeds(eps)
    if len(gs):
        gs.to_csv(a.root / "gbt_seeds.csv", index=False)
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
