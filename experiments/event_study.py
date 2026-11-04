"""Descriptive event study: how the latency distribution moves around breach onsets.

    python -m experiments.event_study

No detector is involved. For every eligible breach episode, each window quantile's log-ratio to
its run's median over normal windows is recorded from 8 windows before the onset to 2 after, as is
the p90 - p75 spread's. If contention first widened the distribution and only then lifted the
tail (the pre-tail hypothesis), the spread's log-ratio would rise before, or faster than, the
p95's in the windows just before the onset; under a proportional slowdown both rise together.
Exploratory (deviation D3, item 8; extended to RCAEval). Episodes: TEST runs of the testbed
(summarized alone and pooled with the REPLICATION runs once they exist) and TEST cases
(repetition 3) of RCAEval, each with its dataset's SLO.

A second view aligns the same curves on the onsets of the injected disturbances instead
(testbed: each logged noisy-neighbor episode; RCAEval: the logged fault injection), which tests
the hypothesis where it is stated: if contention first widens the distribution, the spread
should become unusual before the p95 does. For each injection with a clean approach (the
preceding windows determined and not in breach) it records the first window, from the one in
which the injection started, in which the p95 and the spread each exceed their own 95th
percentile over the run's normal windows. Exploratory (deviation D3, item 12; specified before
any testbed TEST result was computed, after the RCAEval results were known).

Outputs:

- ``results/testbed/event_study.csv`` and ``results/rcaeval/event_study.csv``: one row per
  episode and offset ``k`` (windows relative to the onset).
- ``results/summary/event_study.csv``: per dataset and offset, the median and quartiles of each
  curve over episodes, and the share of episodes whose spread log-ratio exceeds their p95
  log-ratio.
- ``results/{testbed,rcaeval}/injection_study.csv`` and ``injection_first.csv``: the
  injection-aligned curves and, per injection, the first window each statistic is unusual;
  ``results/summary/injection_study.csv`` (as ``event_study.csv``) and
  ``results/summary/injection_first.csv`` (per dataset: which statistic was unusual first).
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from scipy.stats import binomtest

from experiments.data import (
    N_MIN,
    REPO,
    TESTBED_DIR,
    WIDTH_S,
    Run,
    load_campaign,
    load_rcaeval_case,
)
from experiments.evaluate import labels
from sit.labels import WindowClass

RESULTS = REPO / "results"
PROBS = (0.5, 0.75, 0.9, 0.95)
CURVES = ("q50", "q75", "q90", "q95", "spread")
BEFORE, AFTER = 8, 2
INJ_BEFORE, INJ_AFTER = 4, 8  # injection-aligned view: one clean minute before, two after
UNUSUAL_Q = 0.95  # "unusual": above this quantile of the statistic over the run's normal windows
SPREAD_FLOOR = 1e-3  # relative to the run's normal spread, as the spread feature's epsilon


#: (curve summary, first-crossing summary) of each dataset's injection-aligned view, filled by
#: :func:`testbed` and :func:`rcaeval` and written by :func:`main`.
INJECTION: list[tuple[pd.DataFrame, dict[str, Any]]] = []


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


def injection_profiles(
    runs: list[Run], slo: float, before: int = INJ_BEFORE, after: int = INJ_AFTER
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Curves aligned on injected disturbances, and the first window each statistic is unusual.

    ``k = 0`` is the window in which the injection started. An injection is used when its
    ``before`` preceding windows are determined and not in breach. Curves are log-ratios to the
    run's normal median, as in :func:`episode_profiles`. For ``k >= 0`` the first window in which
    the p95, and the p90 - p75 spread, exceed their own ``UNUSUAL_Q`` quantile over the run's
    normal windows is recorded (missing if neither does within ``after`` windows), and so is the
    offset of the first eligible breach onset within ``after`` windows of the injection
    (``breach_k``, missing if none), to single out the injections that led to a breach.
    """
    prof: list[dict[str, Any]] = []
    first_rows: list[dict[str, Any]] = []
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
        thr = {
            "q95": float(np.nanquantile(q[0.95][normal], UNUSUAL_Q)),
            "spread": float(np.nanquantile(spread[normal], UNUSUAL_Q)),
        }
        n_win = len(r.series)
        onsets = sorted(ep.onset for ep in lab.episodes if ep.eligible)
        for e in r.episodes:
            k0 = int(np.floor(float(e["start"]) / WIDTH_S))
            if k0 - before < 0 or k0 >= n_win:
                continue
            if not all(n[t] >= N_MIN and not breach[t] for t in range(k0 - before, k0)):
                continue
            first: dict[str, float] = {"q95": np.nan, "spread": np.nan}
            for k in range(-before, after + 1):
                t = k0 + k
                if t >= n_win:
                    break
                usable = bool(n[t] >= N_MIN)
                row: dict[str, Any] = {"run_id": r.run_id, "onset": k0, "k": k}
                for p in PROBS:
                    row[f"q{round(p * 100)}"] = _log_ratio(
                        float(q[p][t]) if usable else np.nan, base[p]
                    )
                sv = float(spread[t]) if usable else np.nan
                floor = SPREAD_FLOOR * base_spread
                row["spread"] = _log_ratio(max(sv, floor), base_spread) if usable else np.nan
                row["floored"] = bool(usable and np.isfinite(sv) and sv < floor)
                prof.append(row)
                if k >= 0 and usable:
                    for c, val in (("q95", float(q[0.95][t])), ("spread", sv)):
                        if np.isnan(first[c]) and np.isfinite(val) and val > thr[c]:
                            first[c] = float(k)
            after_onsets = [o - k0 for o in onsets if 0 <= o - k0 <= after]
            first_rows.append(
                {
                    "run_id": r.run_id,
                    "onset": k0,
                    "kind": str(e.get("kind", "")),
                    "first_q95": first["q95"],
                    "first_spread": first["spread"],
                    "breach_k": float(after_onsets[0]) if after_onsets else np.nan,
                }
            )
    cols = ["run_id", "onset", "k", *CURVES, "floored"]
    first_cols = ["run_id", "onset", "kind", "first_q95", "first_spread", "breach_k"]
    return pd.DataFrame(prof, columns=cols), pd.DataFrame(first_rows, columns=first_cols)


def _order_counts(a: pd.Series, b: pd.Series) -> tuple[int, int, int, float]:
    """Spread first, p95 first, same window, and the two-sided sign test on the decided ones."""
    spread_first = int(((a < b) | (a.notna() & b.isna())).sum())
    p95_first = int(((b < a) | (b.notna() & a.isna())).sum())
    decided = spread_first + p95_first
    p = float(binomtest(spread_first, decided).pvalue) if decided else np.nan
    return spread_first, p95_first, int((a == b).sum()), p


def first_summary(first: pd.DataFrame, dataset: str) -> dict[str, Any]:
    """Which statistic became unusual first after the injections of one dataset.

    Besides the counts over all injections: the same counts over the injections after which
    both statistics became unusual, with the median paired lag (p95's first window minus the
    spread's; positive: the spread was first); the spread-first injections after which the p95
    never became unusual; and, over the injections followed by an eligible breach onset within
    the view (``breach_k``), the counts and how many windows before that onset the p95 became
    unusual.
    """
    a, b = first["first_spread"], first["first_q95"]
    spread_first, p95_first, same, p = _order_counts(a, b)
    both = a.notna() & b.notna()
    b_sf, b_pf, b_same, b_p = _order_counts(a[both], b[both])
    lag = (b - a)[both]
    out: dict[str, Any] = {
        "dataset": dataset,
        "injections": len(first),
        "spread_first": spread_first,
        "p95_first": p95_first,
        "same_window": same,
        "neither": int((a.isna() & b.isna()).sum()),
        "sign_test_p": p,
        "median_first_q95": float(b.median()) if b.notna().any() else np.nan,
        "median_first_spread": float(a.median()) if a.notna().any() else np.nan,
        "both": int(both.sum()),
        "both_spread_first": b_sf,
        "both_p95_first": b_pf,
        "both_same": b_same,
        "both_sign_test_p": b_p,
        "median_paired_lag": float(lag.median()) if len(lag) else np.nan,
        "spread_first_p95_never": int((a.notna() & b.isna()).sum()),
    }
    if "breach_k" in first:
        br = first[first["breach_k"].notna()]
        ba, bb = br["first_spread"], br["first_q95"]
        r_sf, r_pf, r_same, _ = _order_counts(ba, bb)
        lead = (br["breach_k"] - bb)[bb.notna() & (bb <= br["breach_k"])]
        out.update(
            {
                "breach": len(br),
                "breach_spread_first": r_sf,
                "breach_p95_first": r_pf,
                "breach_same": r_same,
                "breach_p95_before_onset": len(lead),
                "breach_p95_lead_min": float(lead.min()) if len(lead) else np.nan,
                "breach_p95_lead_max": float(lead.max()) if len(lead) else np.nan,
            }
        )
    return out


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
    test = set(meta.get("splits", {}).get("test", []))
    rep = set(meta.get("replication_splits", []))
    ids = test | rep
    runs = load_campaign(root, run_ids=ids)
    found = {r.run_id for r in runs}
    if found != ids:  # the evaluation's runs must all be here (same campaign folder)
        raise RuntimeError(f"runs in meta.json but not in {root}: {sorted(ids - found)}")
    slo = float(meta["slo_conv_s"])
    df = episode_profiles(runs, slo)
    df.to_csv(results / "testbed" / "event_study.csv", index=False)
    prof, first = injection_profiles(runs, slo)
    prof.to_csv(results / "testbed" / "injection_study.csv", index=False)
    first.to_csv(results / "testbed" / "injection_first.csv", index=False)
    # The TEST runs alone (the primary analysis' units) and, once they exist, TEST + REPLICATION.
    views = [("testbed-conv", test)] + ([("testbed-pooled", ids)] if rep else [])
    out = []
    for ds, sel in views:
        out.append(summarize(df[df["run_id"].isin(sel)], ds))
        INJECTION.append(
            (
                summarize(prof[prof["run_id"].isin(sel)], ds),
                first_summary(first[first["run_id"].isin(sel)], ds),
            )
        )
    return pd.concat(out, ignore_index=True)


def rcaeval(results: Path = RESULTS, root: Path | None = None) -> list[pd.DataFrame]:
    root = root or _rcaeval_dir()
    meta_path = results / "rcaeval" / "meta.json"
    if not meta_path.exists() or not (root / "cases.parquet").exists():
        return []
    meta = json.loads(meta_path.read_text())
    frames, out = [], []
    inj_frames: list[tuple[pd.DataFrame, pd.DataFrame]] = []
    for system in ("ob", "tt"):
        if system not in meta:
            continue
        test = sorted(meta[system]["inject_rel_s"])  # exactly the evaluation's TEST cases
        missing = [c for c in test if not (root / c / "traces.parquet").exists()]
        if missing:
            raise RuntimeError(f"RCAEval TEST cases missing under {root}: {missing}")
        runs = [load_rcaeval_case(root / c, "test", system) for c in test]
        slo = float(meta[system]["slo_s"])
        df = episode_profiles(runs, slo).assign(system=system)
        frames.append(df)
        out.append(summarize(df, f"rcaeval-{system}"))
        prof, first = injection_profiles(runs, slo)
        inj_frames.append((prof.assign(system=system), first.assign(system=system)))
        name = f"rcaeval-{system}"
        INJECTION.append((summarize(prof, name), first_summary(first, name)))
    if frames:
        pd.concat(frames, ignore_index=True).to_csv(
            results / "rcaeval" / "event_study.csv", index=False
        )
        pd.concat([p for p, _ in inj_frames], ignore_index=True).to_csv(
            results / "rcaeval" / "injection_study.csv", index=False
        )
        pd.concat([f for _, f in inj_frames], ignore_index=True).to_csv(
            results / "rcaeval" / "injection_first.csv", index=False
        )
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.parse_args()
    INJECTION.clear()
    parts = [s for s in [testbed(), *rcaeval()] if s is not None and len(s)]
    if not parts:
        print("no evaluation results to study")
        return
    out = pd.concat(parts, ignore_index=True)
    (RESULTS / "summary").mkdir(parents=True, exist_ok=True)
    out.to_csv(RESULTS / "summary" / "event_study.csv", index=False)
    cols = ["dataset", "k", "episodes", "q95_median", "spread_median", "spread_gt_p95_share"]
    print(out[out["k"].between(-4, 0)][cols].round(3).to_string(index=False))
    if INJECTION:
        curves = pd.concat([c for c, _ in INJECTION if len(c)], ignore_index=True)
        curves.to_csv(RESULTS / "summary" / "injection_study.csv", index=False)
        firsts = pd.DataFrame([f for _, f in INJECTION])
        firsts.to_csv(RESULTS / "summary" / "injection_first.csv", index=False)
        print(firsts.round(3).to_string(index=False))


if __name__ == "__main__":
    main()
