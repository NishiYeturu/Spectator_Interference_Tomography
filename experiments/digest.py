"""Print a compact text digest of the saved results (no recomputation).

    python -m experiments.digest

Reads ``results/summary/*.csv`` (written by ``experiments.make_tables``) and prints, per dataset:
pooled false-alarm rate and early recall of every detector at alpha = 0.05 for the native,
split and tracking rules, the H2/H3 paired tests, the H1 bound check and the AUROC table.
"""

from __future__ import annotations

import math

import pandas as pd

from experiments.data import REPO

SUMMARY = REPO / "results" / "summary"


def _fmt(x: float, pct: bool = True) -> str:
    if not isinstance(x, float) or not math.isfinite(x):
        return "  -- "
    return f"{100 * x:5.1f}" if pct else f"{x:6.3f}"


def main() -> None:
    pool = pd.read_csv(SUMMARY / "pooled.csv")
    a = pool[(pool["alpha"] - 0.05).abs() < 1e-9]
    for ds, g in a.groupby("dataset", sort=False):
        print(
            f"\n=== {ds}: eligible episodes {int(g['eligible'].max())}, "
            f"normal windows {int(g['normal'].max())}"
        )
        print(
            f"{'method':14s} "
            + " ".join(f"{r:>13s}" for r in ("native", "split", "track", "track-chain"))
        )
        for m, gm in g.groupby("method", sort=False):
            cells = []
            for r in ("native", "split", "track", "track-chain"):
                c = gm[gm["rule"] == r]
                cells.append(
                    "   --   --  "
                    if c.empty
                    else f"{_fmt(float(c['fa_rate'].iloc[0]))}/{_fmt(float(c['recall'].iloc[0]))}"
                )
            print(f"{m:14s} " + " ".join(f"{x:>13s}" for x in cells))
    paired = SUMMARY / "paired.csv"
    if paired.exists():
        p = pd.read_csv(paired)
        print("\n=== paired tests (SIT-forecast vs other), alpha 0.05")
        for (ds, rule), g in p.groupby(["dataset", "rule"], sort=False):
            print(f"-- {ds} / {rule}")
            for _, r in g.iterrows():
                print(
                    f"   vs {r['other']:13s} only_ref={int(r['mcnemar_only_a']):3d} "
                    f"only_other={int(r['mcnemar_only_b']):3d} p={r['mcnemar_p']:.4f} "
                    f"holm={r['mcnemar_p_holm']:.4f} dRecall={100 * r['recall_diff']:+5.1f} "
                    f"[{100 * r['diff_lo']:+5.1f},{100 * r['diff_hi']:+5.1f}] "
                    f"dLead={r['lead_median_diff_s']:+5.1f}s (n={int(r['lead_n_both'])})"
                )
    h1 = SUMMARY / "h1_bound.csv"
    if h1.exists():
        h = pd.read_csv(h1)
        print("\n=== H1 bound: cells holding / total, informative units")
        for (ds, rule), g in h.groupby(["dataset", "rule"], sort=False):
            print(
                f"   {ds:22s} {rule:12s} holds {int(g['holds'].sum())}/{len(g)} "
                f"informative {int(g['informative'].sum())}/{len(g)} "
                f"K median {g['K'].median():.0f} bound median {g['bound'].median():.3f} "
                f"max dev {g['deviation'].max():.3f}"
            )
    au = SUMMARY / "auroc.csv"
    if au.exists():
        u = pd.read_csv(au)
        print("\n=== AUROC pre-breach vs normal (seed 0)")
        for ds, g in u.groupby("dataset", sort=False):
            print(
                f"-- {ds}: " + ", ".join(f"{r['method']} {r['auroc']:.3f}" for _, r in g.iterrows())
            )


if __name__ == "__main__":
    main()
