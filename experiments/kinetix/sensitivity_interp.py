"""Exploratory sensitivity analysis: compare each arm with the fixed-schedule curve interpolated at
exactly the arm's cost, instead of the pre-registered matched schedule (the cheapest one that costs
at least as much, which gives the baseline up to ~20% more budget).

Per level, the fixed schedules' (cost, solve rate) points are joined by straight lines and read at
the arm's cost (clamped to the range of the curve). The difference is averaged over levels with equal
weight (every level has the same number of episodes). Not a pre-registered analysis; no test.

    python experiments/kinetix/sensitivity_interp.py --report results/kinetix/test_report
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

import numpy as np

ARMS = [("split", "a0.2"), ("rate", "p0.2"), ("lsplit", "a0.2"), ("lrate", "p0.2"), ("random", "p0.1"),
        ("random", "p0.25"), ("oracle", "")]  # fmt: skip


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", default="results/kinetix/test_report")
    a = ap.parse_args()
    rep = Path(a.report)
    with open(rep / "per_level.csv") as f:
        rows = list(csv.DictReader(f))
    out: dict = {"rows": [], "pooled": {}}
    for g in sorted({r["regime"] for r in rows}):
        for arm, par in ARMS:
            diffs, ratio = [], []
            for lv in sorted({r["level"] for r in rows}):
                fx = sorted((float(r["rate"]), float(r["solved"])) for r in rows
                            if r["level"] == lv and r["regime"] == g and r["arm"] == "fixed")  # fmt: skip
                hit = [r for r in rows if r["level"] == lv and r["regime"] == g and r["arm"] == arm and r["par"] == par]
                if not fx or not hit:
                    continue
                c, s = float(hit[0]["rate"]), float(hit[0]["solved"])
                base = float(np.interp(c, [x for x, _ in fx], [y for _, y in fx]))
                diffs.append(s - base)
                if hit[0]["fixed_rate"]:
                    ratio.append(float(hit[0]["fixed_rate"]) / c)
                out["rows"].append({"level": lv, "regime": g, "arm": arm, "par": par, "cost": c, "solved": s,
                                    "interp_fixed": base, "diff_interp": s - base})  # fmt: skip
            if diffs:
                out["pooled"][f"{g}@{arm}@{par or '-'}"] = {
                    "levels": len(diffs), "diff_interp": float(np.mean(diffs)),
                    "matched_cost_ratio": float(np.mean(ratio)) if ratio else None}  # fmt: skip
    (rep / "sensitivity_interp.json").write_text(json.dumps(out, indent=1))
    for k, v in out["pooled"].items():
        print(k, f"{100 * v['diff_interp']:+.1f}", v["matched_cost_ratio"] and f"x{v['matched_cost_ratio']:.2f}")


if __name__ == "__main__":
    main()
