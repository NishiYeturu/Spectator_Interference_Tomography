"""Post-hoc sensitivity to build-harness activity during the testbed campaign (not pre-registered).

    python -m experiments.harness_sensitivity [--log path] [--margin 60]

The campaign ran on the same 2-vCPU VM that was used to write the analysis code. Every
CPU-heavy command run during the campaign (tests, simulations) was wrapped so that its start and
end times were logged (``data/testbed/<campaign>/harness_activity.log``); light commands (editing,
git, linting, each well under a second of CPU) were not. This script marks every TEST window that
overlaps a logged interval, extended by ``--margin`` seconds for queues to drain, and recomputes
the pooled primary metrics (alpha = 0.05, seed 0) without those normal windows and without breach
episodes whose horizon or breach windows overlap. Output:
``results/testbed/harness_sensitivity.csv``.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from experiments.data import HORIZON, REPO, TESTBED_DIR, TESTBED_WARMUP_S, WIDTH_S
from experiments.registry import PRIMARY_ALPHA
from sit.labels import WindowClass

RESULTS = REPO / "results" / "testbed"


def parse_log(path: Path) -> list[tuple[float, float]]:
    """(start, end) epoch-second pairs; a start without an end runs to the next start."""
    out: list[tuple[float, float]] = []
    start: float | None = None
    for line in path.read_text().splitlines():
        parts = line.split()
        if len(parts) < 2:
            continue
        if parts[0] == "start":
            if start is not None:
                out.append((start, float(parts[1])))
            start = float(parts[1])
        elif parts[0] == "end" and start is not None:
            out.append((start, float(parts[1])))
            start = None
    if start is not None:
        out.append((start, start + 3600.0))
    return out


def overlap_mask(
    t_load_start: float, n_windows: int, intervals: list[tuple[float, float]], margin: float
) -> np.ndarray:
    t0 = t_load_start + TESTBED_WARMUP_S
    lo = t0 + np.arange(n_windows) * WIDTH_S
    hi = lo + WIDTH_S
    mask = np.zeros(n_windows, dtype=bool)
    for a, b in intervals:
        mask |= (lo < b + margin) & (hi > a)
    return mask


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--log", type=Path, default=TESTBED_DIR / "harness_activity.log")
    ap.add_argument("--margin", type=float, default=60.0)
    a = ap.parse_args()
    intervals = parse_log(a.log)
    meta = json.loads((RESULTS / "meta.json").read_text())
    win = pd.read_parquet(RESULTS / "windows.parquet")
    ep = pd.read_csv(RESULTS / "episodes.csv")
    test_ids = (
        meta["splits"]["test"]
        + meta.get("shift_splits", {}).get("test", [])
        + meta.get("replication_splits", [])
    )
    masks: dict[str, np.ndarray] = {}
    for rid in test_ids:
        man = json.loads((TESTBED_DIR / rid / "manifest.json").read_text())
        n = int(win[win["run_id"] == rid]["index"].max()) + 1
        masks[rid] = overlap_mask(float(man["t_load_start"]), n, intervals, a.margin)
    rows = []
    ids_by_ds = {
        "testbed-conv": meta["splits"]["test"],
        "testbed-shift": meta.get("shift_splits", {}).get("test", []),
        "testbed-replication": meta.get("replication_splits", []),
    }
    for ds, ids in ids_by_ds.items():
        if not ids:
            continue
        n_test = sum(len(masks[r]) for r in ids)
        n_over = sum(int(masks[r].sum()) for r in ids)
        w = win[(win["dataset"] == ds) & np.isclose(win["alpha"], PRIMARY_ALPHA)]
        e = ep[(ep["dataset"] == ds) & np.isclose(ep["alpha"], PRIMARY_ALPHA) & (ep["seed"] == 0)]
        e = e[e["eligible"].astype(bool)]

        def episode_overlaps(r: pd.Series) -> bool:
            m = masks[r["run_id"]]
            lo = max(int(r["onset"]) - HORIZON, 0)
            return bool(m[lo : int(r["end"]) + 1].any())

        e_over = e.apply(episode_overlaps, axis=1) if len(e) else pd.Series(dtype=bool)
        for (method, rule), g in w.groupby(["method", "rule"], sort=False):
            if rule not in ("track", "track-chain", "split"):
                continue
            normal = g["class"] == int(WindowClass.NORMAL)
            over = np.array(
                [bool(masks[r][int(i)]) for r, i in zip(g["run_id"], g["index"], strict=True)]
            )
            g = g.assign(over=over)
            nm = g[normal.to_numpy()]
            em = e[(e["method"] == method) & (e["rule"] == rule)]
            eo = e_over.loc[em.index] if len(em) else pd.Series(dtype=bool)
            rows.append(
                {
                    "dataset": ds,
                    "method": method,
                    "rule": rule,
                    "fa_all": float(nm["alarm"].mean()) if len(nm) else np.nan,
                    "fa_excl": float(nm[~nm["over"]]["alarm"].mean())
                    if (~nm["over"]).any()
                    else np.nan,
                    "recall_all": float(em["early"].mean()) if len(em) else np.nan,
                    "recall_excl": float(em[~eo.to_numpy()]["early"].mean())
                    if len(em) and (~eo).any()
                    else np.nan,
                    "overlap_windows": n_over,
                    "test_windows": n_test,
                    "overlap_episodes": int(eo.sum()) if len(eo) else 0,
                    "intervals": len(intervals),
                    "margin_s": a.margin,
                }
            )
    out = pd.DataFrame(rows)
    order = {"sit-forecast": 0, "sit-level": 1}
    out = out.sort_values(
        ["dataset", "rule", "method"],
        key=lambda s: s.map(order).fillna(9) if s.name == "method" else s,
    )
    out.to_csv(RESULTS / "harness_sensitivity.csv", index=False)
    print(out.round(3).to_string(index=False))


if __name__ == "__main__":
    main()
