"""A positive control: can the registered pipeline detect a spread lead when one is planted?
(post hoc; review E, W1 and requested change 1)

    python -m experiments.positive_control              # writes results/remediation/positive_control.json

The registered comparison found no gain from the spread. That is informative only if the pipeline
(windowing, features, CAL-A selection, ridge forecasters, delayed-feedback tracking, early recall)
would have found a gain that existed. This script plants one in Campaign B's committed request
logs and runs the registered evaluation of SIT-forecast and SIT-level on the result.

The plant. In every run of every split, for each breach episode at the registered SLO, the H = 4
windows before its onset are modified, with a strength that grows toward the onset (delta * j / H
in the j-th window). Two kinds, both keeping every window's request count and p95 exactly, and so
every breach label and episode:

- ``widen`` (the intuition's direction): requests strictly between the order statistics that the
  interpolated p75 and p95 use move toward the lower p95 order statistic by that fraction of the
  gap. The p75 and p95 stay exactly as they were, the p90 rises, and so does the p90-p75 spread.
  In windows of a few dozen requests the room for this is small: the p90 and the p95 are a couple
  of order statistics apart.
- ``stretch``: requests between the window's p50 and p90 are stretched by 1 + strength and capped
  at the lower p95 order statistic. The body rises; near the cap the spread narrows.

SIT-level's inputs (the p95 level) are therefore identical to the registered run's; only
SIT-forecast's spread features change. Requests keep their observation times.

delta = 0 must reproduce the registered split of Campaign B exactly (checked). The plant uses the
future (it is placed before known onsets) by design: it is the signal the intuition describes, at a
known size, and says nothing about whether such a signal occurs in real data. Semi-synthetic.
"""

from __future__ import annotations

import argparse
import json
import math
from typing import Any

import numpy as np
import pandas as pd

from experiments.data import (
    REPO,
    TESTBED_WARMUP_S,
    WIDTH_S,
    Run,
    load_campaign,
    read_testbed_requests,
)
from experiments.evaluate import HORIZON, Splits, evaluate, labels, slo_rule
from experiments.registry import BY_NAME
from experiments.stats import mcnemar_exact
from sit.windows import windows_from_requests

CAMPAIGN_B = REPO / "data" / "testbed" / "campaign-2026-11b"
OUT = REPO / "results" / "remediation" / "positive_control.json"
NAMES = {"train": "train", "cal_a": "cal_a", "cal_b": "cal_b", "test": "test"}
DELTAS = (0.25, 0.5, 1.0)
MODES = ("widen", "stretch")
METHODS = ("sit-forecast", "sit-level")
NORMAL, PRE = 0, 1


def _window_index(t_obs: np.ndarray, t0: float) -> np.ndarray:
    return np.floor((t_obs - t0) / WIDTH_S).astype(np.int64)


def plant(
    ttft: np.ndarray, k: np.ndarray, onsets: list[int], delta: float, mode: str = "widen"
) -> np.ndarray:
    """Change the body of the H windows before each onset, keeping every window's p95 (see the
    module docstring). In the j-th of the H windows (j = 1..H) the strength is delta * j / H.

    ``widen``: every request strictly between the order statistics that the interpolated p75 and
    p95 use moves toward the lower p95 order statistic by that fraction of the gap (delta <= 1), so
    the p75 and the p95 stay exactly as they were and the p90, hence the spread, rises.
    ``stretch``: every request between the window's p50 and p90 is stretched by 1 + strength and
    capped at the lower p95 order statistic; the body rises, and near the cap the spread can
    narrow instead of widen.
    """
    out = ttft.astype(float).copy()
    if delta == 0.0:
        return out
    if mode == "widen" and not 0.0 < delta <= 1.0:
        raise ValueError("widen needs 0 < delta <= 1 (the fraction of the gap closed)")
    done: set[int] = set()
    for o in onsets:
        for j in range(1, HORIZON + 1):
            w = o - HORIZON + j - 1
            if w < 0 or w in done:
                continue
            done.add(w)
            idx = np.flatnonzero(k == w)
            n = len(idx)
            if n < 2:
                continue
            v = out[idx]
            order = np.argsort(v, kind="stable")
            k95 = math.floor(0.95 * (n - 1))  # lower order statistic of the interpolated p95
            cap = v[order[k95]]
            strength = delta * j / HORIZON
            if mode == "widen":
                k75 = math.ceil(0.75 * (n - 1))  # upper order statistic of the interpolated p75
                move = order[k75 + 1 : k95]
                v[move] = v[move] + strength * (cap - v[move])
            elif mode == "stretch":
                lo, hi = np.quantile(v, 0.5), np.quantile(v, 0.9)
                body = (v >= lo) & (v <= hi)
                v[body] = np.minimum(v[body] * (1.0 + strength), cap)
            else:
                raise ValueError(mode)
            out[idx] = v
    return out


def planted_runs(
    runs: list[Run], slo: float, delta: float, mode: str
) -> tuple[list[Run], dict[str, Any]]:
    """Every run rebuilt from its request log with the plant applied; checks that counts, p95s and
    labels are unchanged and reports how much the spread moved."""
    out, max_p95_diff, max_n_diff, spread_ratio = [], 0.0, 0, []
    for r in runs:
        obs, man = read_testbed_requests(CAMPAIGN_B / r.run_id)
        t0 = float(man["t_load_start"]) + TESTBED_WARMUP_S
        t1 = float(man["t_load_start"]) + float(man["duration_s"])
        t_obs = obs["t_obs"].to_numpy(float)
        ttft = obs["ttft"].to_numpy(float)
        onsets = [int(e.onset) for e in labels(r.series, slo).episodes]
        new = plant(ttft, _window_index(t_obs, t0), onsets, delta, mode)
        series = windows_from_requests(t_obs, new, WIDTH_S, t0=t0, t1=t1, run_id=r.run_id)
        a, b = r.series.quantile(0.95), series.quantile(0.95)
        both = np.isfinite(a) & np.isfinite(b)
        if not np.array_equal(np.isfinite(a), np.isfinite(b)):
            raise AssertionError(f"{r.run_id}: the plant changed which windows have a p95")
        max_p95_diff = max(max_p95_diff, float(np.max(np.abs(a[both] - b[both]), initial=0.0)))
        max_n_diff = max(max_n_diff, int(np.max(np.abs(r.series.n - series.n), initial=0)))
        lab = labels(r.series, slo)
        pre = lab.classes == PRE
        if pre.any():
            s0 = (r.series.quantile(0.9) - r.series.quantile(0.75))[pre]
            s1 = (series.quantile(0.9) - series.quantile(0.75))[pre]
            ok = np.isfinite(s0) & np.isfinite(s1) & (s0 > 0)
            spread_ratio += list(s1[ok] / s0[ok])
        out.append(Run(r.run_id, r.split, r.workload, series, r.episodes, extra=r.extra))
    if max_p95_diff != 0.0 or max_n_diff != 0:
        raise AssertionError(f"the plant moved a p95 ({max_p95_diff}) or a count ({max_n_diff})")
    check = {"max_abs_p95_change": max_p95_diff, "max_abs_count_change": max_n_diff,
             "pre_breach_spread_ratio_median": float(np.median(spread_ratio)) if spread_ratio else 1.0}  # fmt: skip
    return out, check


def evaluate_delta(runs: list[Run], slo: float, delta: float, mode: str) -> dict[str, Any]:
    planted, check = planted_runs(runs, slo, delta, mode)
    splits = Splits.from_runs(planted, NAMES)
    res = evaluate([BY_NAME[m] for m in METHODS], splits, slo, (0.05,), ("track",),
                   tag="testbed-conv")  # fmt: skip
    f = res.frames()
    ep = f["episodes"]
    ep = ep[(ep["rule"] == "track") & np.isclose(ep["alpha"], 0.05) & (ep["seed"] == 0)
            & ep["eligible"]]  # fmt: skip
    piv = ep.pivot_table(index=["run_id", "onset"], columns="method", values="early",
                         aggfunc="first")  # fmt: skip
    fc, lv = piv["sit-forecast"].astype(bool), piv["sit-level"].astype(bool)
    t = mcnemar_exact(fc, lv)
    runs_f = f["runs"]
    runs_f = runs_f[(runs_f["rule"] == "track") & np.isclose(runs_f["alpha"], 0.05)
                    & (runs_f["seed"] == 0)]  # fmt: skip
    fa = {m: float(g["fa_count"].sum() / g["n_normal"].sum()) for m, g in runs_f.groupby("method")}
    row: dict[str, Any] = {
        "mode": mode, "delta": delta, "eligible": len(piv), "both": t["both"], "only_forecast": t["only_a"],
        "only_level": t["only_b"], "neither": t["neither"], "mcnemar_p": t["p"],
        "recall_forecast": float(fc.mean()), "recall_level": float(lv.mean()),
        "fa_forecast": fa.get("sit-forecast"), "fa_level": fa.get("sit-level"),
        "chosen": res.chosen, **check,
    }  # fmt: skip
    w = f.get("windows")
    if w is not None and len(w):
        w = w[(w["rule"] == "track") & np.isclose(w["alpha"], 0.05) & (w["seed"] == 0)]
        for m in METHODS:
            g = w[w["method"] == m]
            pre = g[g["class"] == PRE]["alarm"].astype(bool)
            nor = g[g["class"] == NORMAL]["alarm"].astype(bool)
            row[f"lift_{m}"] = (
                float(pre.mean() / nor.mean()) if len(pre) and nor.mean() > 0 else None
            )
    print(json.dumps({k: v for k, v in row.items() if k != "chosen"}), flush=True)
    return row


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--deltas", type=float, nargs="+", default=list(DELTAS))
    ap.add_argument("--modes", nargs="+", default=list(MODES), choices=MODES)
    a = ap.parse_args()
    runs = load_campaign(CAMPAIGN_B, on_excluded="skip")
    slo = slo_rule(Splits.from_runs(runs, NAMES).train)
    rows = [evaluate_delta(runs, slo, 0.0, "widen")]
    rows += [evaluate_delta(runs, slo, d, m) for m in a.modes for d in a.deltas if d > 0]
    reg = json.loads((REPO / "results" / "testbed-b" / "equivalence.json").read_text())["pooled"]
    zero = next((r for r in rows if r["delta"] == 0.0), None)
    reproduced = zero is not None and (zero["only_forecast"], zero["only_level"], zero["both"]) == (
        reg["only_forecast"], reg["only_level"], reg["both"])  # fmt: skip
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"post_hoc": True, "semi_synthetic": True, "source": "campaign_b",
                               "slo_s": slo, "horizon": HORIZON,
                               "delta_zero_reproduces_registered_split": reproduced,
                               "rows": rows}, indent=1, default=float) + "\n")  # fmt: skip
    print("delta 0 reproduces the registered split:", reproduced)


if __name__ == "__main__":
    pd.set_option("display.width", 200)
    main()
