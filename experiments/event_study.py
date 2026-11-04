"""Descriptive event study: how the latency distribution moves around breach onsets.

    python -m experiments.event_study

No detector is involved. For every eligible breach episode, each window quantile's log-ratio to
its run's median over normal windows is recorded from 8 windows before the onset to 2 after, as is
the p90 - p75 spread's. If contention first widened the distribution and only then lifted the
tail (the pre-tail hypothesis), the spread's log-ratio would rise before, or faster than, the
p95's in the windows just before the onset; under a proportional slowdown both rise together.
Exploratory (deviation D3, item 8; extended to RCAEval). Episodes: TEST and REPLICATION runs of
the testbed, TEST cases (repetition 3) of RCAEval, each with its dataset's SLO.

Outputs:

- ``results/testbed/event_study.csv`` and ``results/rcaeval/event_study.csv``: one row per
  episode and offset ``k`` (windows relative to the onset).
- ``results/summary/event_study.csv``: per dataset and offset, the median and quartiles of each
  curve over episodes, and the share of episodes whose spread log-ratio exceeds their p95
  log-ratio.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from experiments.data import N_MIN, REPO, TESTBED_DIR, Run, load_campaign, load_rcaeval_case
from experiments.evaluate import labels
from sit.labels import WindowClass

RESULTS = REPO / "results"
PROBS = (0.5, 0.75, 0.9, 0.95)
CURVES = ("q50", "q75", "q90", "q95", "spread")
BEFORE, AFTER = 8, 2
SPREAD_FLOOR = 1e-3  # relative to the run's normal spread, as the spread feature's epsilon


def _rcaeval_dir() -> Path:
    return Path(os.environ.get("SIT_RCAEVAL_DIR", str(REPO / "data" / "external" / "rcaeval")))


def _log_ratio(v: float, base: float) -> float:
    return float(np.log(v / base)) if v > 0 and base > 0 and np.isfinite(v) else np.nan


def episode_profiles(
    runs: list[Run], slo: float, before: int = BEFORE, after: int = AFTER
) -> pd.DataFrame:
    """Rows (run_id, onset, k, q50, q75, q90, q95, spread, floored) for every eligible episode.

    Undetermined windows (fewer than ``N_MIN`` requests) and, before the onset, windows in
    breach (the end of an earlier episode) are left empty, so every value on the approach to an
    onset comes from a determined, non-breach window. A spread below ``SPREAD_FLOOR`` times the
    run's normal spread (at most a quarter of the window's requests strictly between p75 and
    p90, for example many requests at the timeout cap) is floored there instead of being
    dropped, and flagged. Runs without normal windows have no baseline and are skipped.
    """
    rows: list[dict[str, Any]] = []
    for r in runs:
        lab = labels(r.series, slo)
        normal = lab.classes == WindowClass.NORMAL
        if not normal.any():
            continue
        q = {p: r.series.quantile(p) for p in PROBS}
        n = r.series.n
        breach = lab.classes == WindowClass.IN_BREACH
        spread = q[0.9] - q[0.75]
        base = {p: float(np.nanmedian(q[p][normal])) for p in PROBS}
        base_spread = float(np.nanmedian(spread[normal]))
        for ep in lab.episodes:
            if not ep.eligible:
                continue
            for k in range(-before, after + 1):
                t = ep.onset + k
                if t < 0 or t >= len(r.series):
                    continue
                row: dict[str, Any] = {"run_id": r.run_id, "onset": ep.onset, "k": k}
                usable = bool(n[t] >= N_MIN) and not (k < 0 and bool(breach[t]))
                for p in PROBS:
                    v = float(q[p][t]) if usable else np.nan
                    row[f"q{round(p * 100)}"] = _log_ratio(v, base[p])
                sv = float(spread[t]) if usable else np.nan
                floored = bool(usable and np.isfinite(sv) and sv < SPREAD_FLOOR * base_spread)
                row["spread"] = _log_ratio(max(sv, SPREAD_FLOOR * base_spread), base_spread)
                if not usable:
                    row["spread"] = np.nan
                row["floored"] = floored
                rows.append(row)
    return pd.DataFrame(rows, columns=["run_id", "onset", "k", *CURVES, "floored"])


def summarize(df: pd.DataFrame, dataset: str) -> pd.DataFrame:
    """Per offset: median and quartiles of each curve, and P(spread rises more than p95)."""
    rows = []
    n_ep = df.groupby(["run_id", "onset"]).ngroups if len(df) else 0
    for k, g in df.groupby("k"):
        row: dict[str, Any] = {"dataset": dataset, "k": int(k), "episodes": n_ep, "n": len(g)}
        for c in CURVES:
            v = g[c].dropna()
            row[f"{c}_median"] = float(v.median()) if len(v) else np.nan
            row[f"{c}_q25"] = float(v.quantile(0.25)) if len(v) else np.nan
            row[f"{c}_q75"] = float(v.quantile(0.75)) if len(v) else np.nan
        row["floored"] = int(g["floored"].astype(bool).sum()) if "floored" in g else 0
        both = g[["spread", "q95"]].dropna()
        row["n_both"] = len(both)
        row["spread_gt_p95"] = int((both["spread"] > both["q95"]).sum())
        row["spread_gt_p95_share"] = (
            float((both["spread"] > both["q95"]).mean()) if len(both) else np.nan
        )
        rows.append(row)
    return pd.DataFrame(rows)


def testbed(results: Path = RESULTS, root: Path = TESTBED_DIR) -> pd.DataFrame | None:
    meta_path = results / "testbed" / "meta.json"
    if not meta_path.exists() or not (root / "campaign.json").exists():
        return None
    meta = json.loads(meta_path.read_text())
    ids = set(meta.get("splits", {}).get("test", [])) | set(meta.get("replication_splits", []))
    runs = load_campaign(root, run_ids=ids)
    found = {r.run_id for r in runs}
    if found != ids:  # the evaluation's runs must all be here (same campaign folder)
        raise RuntimeError(f"runs in meta.json but not in {root}: {sorted(ids - found)}")
    df = episode_profiles(runs, float(meta["slo_conv_s"]))
    df.to_csv(results / "testbed" / "event_study.csv", index=False)
    return summarize(df, "testbed-pooled" if meta.get("replication_splits") else "testbed-conv")


def rcaeval(results: Path = RESULTS, root: Path | None = None) -> list[pd.DataFrame]:
    root = root or _rcaeval_dir()
    meta_path = results / "rcaeval" / "meta.json"
    if not meta_path.exists() or not (root / "cases.parquet").exists():
        return []
    meta = json.loads(meta_path.read_text())
    frames, out = [], []
    for system in ("ob", "tt"):
        if system not in meta:
            continue
        test = sorted(meta[system]["inject_rel_s"])  # exactly the evaluation's TEST cases
        missing = [c for c in test if not (root / c / "traces.parquet").exists()]
        if missing:
            raise RuntimeError(f"RCAEval TEST cases missing under {root}: {missing}")
        runs = [load_rcaeval_case(root / c, "test", system) for c in test]
        df = episode_profiles(runs, float(meta[system]["slo_s"])).assign(system=system)
        frames.append(df)
        out.append(summarize(df, f"rcaeval-{system}"))
    if frames:
        pd.concat(frames, ignore_index=True).to_csv(
            results / "rcaeval" / "event_study.csv", index=False
        )
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.parse_args()
    parts = [s for s in [testbed(), *rcaeval()] if s is not None and len(s)]
    if not parts:
        print("no evaluation results to study")
        return
    out = pd.concat(parts, ignore_index=True)
    (RESULTS / "summary").mkdir(parents=True, exist_ok=True)
    out.to_csv(RESULTS / "summary" / "event_study.csv", index=False)
    cols = ["dataset", "k", "episodes", "q95_median", "spread_median", "spread_gt_p95_share"]
    print(out[out["k"].between(-4, 0)][cols].round(3).to_string(index=False))


if __name__ == "__main__":
    main()
