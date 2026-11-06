"""Statistical tests used in the analysis (docs/PROTOCOL.md section 5)."""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pandas as pd
from scipy import stats


def complete_pivot(piv: pd.DataFrame, methods: Sequence[str]) -> pd.DataFrame:
    """Refuse an episode-by-method table with a missing cell: ``astype(bool)`` would turn the NaN
    of an episode missing for one method into a detection. Paired tests need the same episodes
    for every method (they are label-defined, so a gap means an upstream error)."""
    missing = [m for m in methods if m not in piv.columns]
    if missing:
        raise ValueError(f"methods missing from the paired table: {missing}")
    gaps = piv[list(methods)].isna()
    if gaps.to_numpy().any():
        bad = gaps.any(axis=0)
        raise ValueError(
            f"{int(gaps.to_numpy().sum())} episode(s) missing for {list(bad[bad].index)}: "
            "paired comparisons need the same episodes for every method"
        )
    return piv


def mcnemar_exact(a: Sequence[bool], b: Sequence[bool]) -> dict[str, float]:
    """Exact two-sided McNemar test on paired binary outcomes."""
    x = np.asarray(a, dtype=bool)
    y = np.asarray(b, dtype=bool)
    only_a = int((x & ~y).sum())
    only_b = int((~x & y).sum())
    n = only_a + only_b
    p = 1.0 if n == 0 else min(1.0, 2.0 * stats.binom.cdf(min(only_a, only_b), n, 0.5))
    return {
        "only_a": only_a,
        "only_b": only_b,
        "both": int((x & y).sum()),
        "neither": int((~x & ~y).sum()),
        "p": float(p),
    }


def wilcoxon_paired(a: Sequence[float], b: Sequence[float]) -> dict[str, float]:
    x = np.asarray(a, dtype=float)
    y = np.asarray(b, dtype=float)
    d = x - y
    if len(d) == 0 or np.all(d == 0):
        return {"n": len(d), "median_diff": 0.0 if len(d) else float("nan"), "p": 1.0}
    # Lead times are multiples of the window length, so ties and zero differences are common:
    # zeros are dropped (Wilcoxon's original rule) and the normal approximation with tie
    # correction is used explicitly, so the p-value does not depend on the SciPy version.
    r = stats.wilcoxon(x, y, zero_method="wilcox", alternative="two-sided", method="approx")
    return {"n": len(d), "median_diff": float(np.median(d)), "p": float(r.pvalue)}


def holm(pvalues: Sequence[float]) -> list[float]:
    """Holm step-down adjusted p-values."""
    p = np.asarray(pvalues, dtype=float)
    order = np.argsort(p)
    m = len(p)
    adj = np.empty(m)
    running = 0.0
    for rank, i in enumerate(order):
        running = max(running, (m - rank) * p[i])
        adj[i] = min(1.0, running)
    return adj.tolist()


def cluster_bootstrap_recall_diff(
    ep: pd.DataFrame, a: str, b: str, n_boot: int = 2000, seed: int = 0
) -> tuple[float, float, float]:
    """Recall(a) - recall(b) on eligible episodes, CI by resampling runs (clusters)."""
    piv = (
        ep[ep["eligible"]]
        .pivot_table(index=["run_id", "onset"], columns="method", values="early", aggfunc="first")
        .reset_index()
    )
    complete_pivot(piv, [a, b])
    runs = piv["run_id"].unique()
    point = float(piv[a].astype(float).mean() - piv[b].astype(float).mean())
    rng = np.random.default_rng(seed)
    groups = {r: piv[piv["run_id"] == r] for r in runs}
    diffs = []
    for _ in range(n_boot):
        pick = rng.choice(runs, size=len(runs), replace=True)
        sample = pd.concat([groups[r] for r in pick])
        diffs.append(sample[a].astype(float).mean() - sample[b].astype(float).mean())
    lo, hi = np.percentile(diffs, [2.5, 97.5])
    return point, float(lo), float(hi)


def paired_comparisons(ep: pd.DataFrame, reference: str, others: Sequence[str]) -> pd.DataFrame:
    """McNemar (early detection) and Wilcoxon (lead time) of ``reference`` vs each other method.

    ``ep`` must hold one row per (method, run_id, onset) for a single rule/alpha/seed.
    """
    elig = ep[ep["eligible"]]
    det = elig.pivot_table(
        index=["run_id", "onset"], columns="method", values="early", aggfunc="first"
    )
    lead = elig.pivot_table(
        index=["run_id", "onset"], columns="method", values="lead_s", aggfunc="first"
    )
    complete_pivot(det, [reference, *others])
    rows = []
    for o in others:
        mc = mcnemar_exact(det[reference].astype(bool), det[o].astype(bool))
        both = det[reference].astype(bool) & det[o].astype(bool)
        wx = wilcoxon_paired(lead.loc[both, reference], lead.loc[both, o])
        diff, lo, hi = cluster_bootstrap_recall_diff(ep, reference, o)
        rows.append(
            {
                "reference": reference,
                "other": o,
                "n_episodes": len(det),
                "recall_ref": float(det[reference].mean()),
                "recall_other": float(det[o].mean()),
                "recall_diff": diff,
                "diff_lo": lo,
                "diff_hi": hi,
                **{f"mcnemar_{k}": v for k, v in mc.items()},
                "lead_n_both": wx["n"],
                "lead_median_diff_s": wx["median_diff"],
                "wilcoxon_p": wx["p"],
            }
        )
    out = pd.DataFrame(rows)
    if len(out):
        out["mcnemar_p_holm"] = holm(out["mcnemar_p"].tolist())
        out["wilcoxon_p_holm"] = holm(out["wilcoxon_p"].tolist())
    return out
