"""Does the current window's spread warn before its p95? (post hoc, every production analysis)

Written after the coding agent's registered sensitivity runs, in which a threshold on the current
window's p90-p75 spread (SIT-spread) reached higher early recall than both forecasters. The
registered comparisons pair SIT-forecast with each other detector; none pairs the spread with the
static p95 threshold, which is the paper's question in its simplest form. This pairs the two on
every eligible episode of every production analysis, at the registered primary setting
(per-run tracking, alpha = 0.05): exact two-sided McNemar per analysis, pooled over its strata,
with no correction across analyses, beside the two detectors' realized false-alarm rates on
normal windows. Exploratory: it tests no registered hypothesis.

    python -m experiments.production.spread_vs_static   # writes results/production/spread_vs_static.csv
"""

from __future__ import annotations

import pandas as pd

from experiments.data import REPO
from experiments.production.analyze import _paired, _primary
from experiments.stats import mcnemar_exact

PROD = REPO / "results" / "production"
OUT = PROD / "spread_vs_static.csv"
ANALYSES = (
    ("freeinference", "test"),
    ("freeinference", "test-w900"),
    ("freeinference", "test-q0.8"),
    ("freeinference", "test-q0.95"),
    ("burstgpt", "test"),
    ("burstgpt", "test-w60"),
    ("burstgpt", "test-q0.8"),
    ("burstgpt", "test-q0.95"),
    ("ghcp", "test"),
    ("ghcp", "test-w60"),
    ("ghcp", "test-q0.8"),
    ("ghcp", "test-q0.95"),
    ("chutes", "test"),  # the one-year trace (Study P4), added in the final pass
    ("chutes", "test-w60"),
    ("chutes", "test-q0.8"),
    ("chutes", "test-q0.95"),
)
SPREAD, STATIC = "sit-spread", "static"


def fa_rate(cal: pd.DataFrame, method: str) -> float:
    """Realized false-alarm rate on normal windows, pooled over strata (per-run tracking, 0.05)."""
    c = cal[(cal["rule"] == "track") & (cal["alpha"] == 0.05) & (cal["method"] == method)]
    return float((c["fa_rate"] * c["n_normal"]).sum() / c["n_normal"].sum())


def compare(trace: str, sub: str) -> dict[str, object] | None:
    root = PROD / trace / sub
    dirs = (
        sorted(d for d in root.iterdir() if (d / "episodes.csv").exists()) if root.exists() else []
    )
    if not dirs:
        return None
    eps = pd.concat([pd.read_csv(d / "episodes.csv") for d in dirs], ignore_index=True)
    det = _paired(_primary(eps))
    if SPREAD not in det or STATIC not in det:
        return None
    t = mcnemar_exact(det[SPREAD].astype(bool), det[STATIC].astype(bool))
    cal = pd.read_csv(root / "calibration.csv")
    return {
        "trace": trace,
        "analysis": sub,
        "eligible": len(det),
        "recall_spread": float(det[SPREAD].astype(bool).mean()),
        "recall_static": float(det[STATIC].astype(bool).mean()),
        "only_spread": t["only_a"],
        "only_static": t["only_b"],
        "both": t["both"],
        "neither": t["neither"],
        "mcnemar_p": t["p"],
        "fa_spread": fa_rate(cal, SPREAD),
        "fa_static": fa_rate(cal, STATIC),
    }


def main() -> None:
    rows = [r for trace, sub in ANALYSES if (r := compare(trace, sub)) is not None]
    out = pd.DataFrame(rows)
    out.to_csv(OUT, index=False, float_format="%.4g")
    with pd.option_context("display.width", 200, "display.max_columns", 20):
        print(out.to_string(index=False))


if __name__ == "__main__":
    main()
