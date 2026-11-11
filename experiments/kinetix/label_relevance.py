"""Exploratory: does the staleness label track task success?

Not a pre-registered analysis. Within one level and regime every arm starts from the same initial
states, so arms differ only in when they re-query. For each (level, regime) this script ranks the
arms by stale fraction (stale steps / live steps) and by request rate, and reports Spearman's rank
correlation of each with the solve rate. If refreshing on stale steps were what drives success,
arms with a lower stale fraction would solve more (a negative correlation). Stale fraction falls
with request rate, so the partial rank correlation of stale fraction and solve rate given request
rate is the number to read: it asks whether arms that are *less stale for their cost* solve more.

    python experiments/kinetix/label_relevance.py --phase test --out results/kinetix/test_report/label_relevance.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from analyze import load  # noqa: E402


def spearman(x: np.ndarray, y: np.ndarray) -> float:
    """Spearman correlation with average ranks for ties (solve rates on 128 episodes tie often)."""
    from scipy.stats import rankdata

    return float(np.corrcoef(rankdata(x), rankdata(y))[0, 1])


def partial(r_xy: float, r_xz: float, r_yz: float) -> float:
    """Partial correlation of x and y given z, from the three pairwise correlations."""
    den = np.sqrt(max((1 - r_xz**2) * (1 - r_yz**2), 1e-12))
    return float((r_xy - r_xz * r_yz) / den)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", default="test")
    ap.add_argument("--root", default="results/kinetix")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    data = load(Path(a.root) / a.phase)
    rows = []
    for level, regimes in sorted(data.items()):
        for regime, arms in sorted(regimes.items()):
            pts = []
            for (arm, par), s in sorted(arms.items()):
                pts.append({
                    "arm": arm, "par": par, "n": int(len(s["solved"])),
                    "solved": float(s["solved"].mean()),
                    "stale_frac": float(s["stale_steps"].sum() / s["steps"].sum()),
                    "request_rate": float(s["requests"].sum() / s["steps"].sum()),
                })  # fmt: skip
            if len(pts) < 5:
                continue
            sol = np.array([p["solved"] for p in pts])
            stale = np.array([p["stale_frac"] for p in pts])
            req = np.array([p["request_rate"] for p in pts])
            rows.append({
                "level": level, "regime": regime, "arms": len(pts),
                "rho_stale_solved": spearman(stale, sol), "rho_rate_solved": spearman(req, sol),
                "rho_rate_stale": spearman(req, stale), "points": pts,
                "partial_stale_solved_given_rate": partial(spearman(stale, sol), spearman(stale, req), spearman(sol, req)),
            })  # fmt: skip
            print(level, regime, len(pts), *(f"{rows[-1][k]:+.2f}" for k in ("rho_stale_solved", "rho_rate_solved", "rho_rate_stale", "partial_stale_solved_given_rate")))
    out = {"rows": rows}
    for regime in sorted({r["regime"] for r in rows}):
        rs = [r for r in rows if r["regime"] == regime]
        out.setdefault("summary", {})[regime] = {
            "levels": len(rs),
            "median_rho_stale_solved": float(np.median([r["rho_stale_solved"] for r in rs])),
            "median_rho_rate_solved": float(np.median([r["rho_rate_solved"] for r in rs])),
            "levels_negative_stale_solved": sum(r["rho_stale_solved"] < 0 for r in rs),
            "median_partial_stale_solved_given_rate": float(np.median([r["partial_stale_solved_given_rate"] for r in rs])),
            "levels_negative_partial": sum(r["partial_stale_solved_given_rate"] < 0 for r in rs),
        }  # fmt: skip
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(out, indent=1))
    print(json.dumps(out.get("summary", {}), indent=1))


if __name__ == "__main__":
    main()
