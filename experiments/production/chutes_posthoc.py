"""Post-hoc checks of Study P4 prompted by the final AI review passes (none registered).

    python -m experiments.production.chutes_posthoc

1. **Missing TTFTs.** Share of requests without a finite TTFT per stratum and split, and per TEST
   day. Requests without one are excluded from the windows by the registered rule, so if they are
   failures their rise makes TEST p95s statistics of the requests that got a first token. The
   primary comparison is repeated on the stratum-days whose missing share is at most 10% and 20%,
   and the busiest stream's daily missing share is correlated with its daily share of breached
   windows.
2. **Window sizes on TEST.** Median requests (with a TTFT) per window by stratum, and in the busiest
   stream the share of the four windows before each eligible onset with at least 1,000 requests.
3. **Operator units** at alpha = 0.05 under per-run and chained tracking: false-alarm windows per
   stream-day, precision of alarms (share of alarms in pre-breach windows among alarms in pre-breach
   and normal windows), early recall and median lead, for SIT-forecast, SIT-level, the static p95
   threshold and the spread-only detector.
4. **The busiest stream's detectors** (exploratory): every detector's early recall and realized
   rate there, and the spread-only detector paired with SIT-level and the static threshold.
5. **Matched configuration.** In the strata where selection gave SIT-forecast and SIT-level
   different configurations, SIT-forecast is refitted with SIT-level's configuration (registered
   pipeline, per-run tracking at 0.05) and compared with SIT-level on the same episodes, as was done
   for Campaign B.

Needs the local extract for 1, 2 (part) and 4. Output:
``results/production/chutes/test/posthoc.json``.
"""

from __future__ import annotations

import dataclasses
import json
from typing import Any

import numpy as np
import pandas as pd
from scipy.stats import binomtest, spearmanr

from experiments.data import N_MIN, REPO
from experiments.dependence import cp_upper
from experiments.evaluate import Splits, evaluate, slo_rule
from experiments.production import chutes as cu
from experiments.registry import BY_NAME

ROOT = REPO / "results" / "production" / "chutes" / "test"
BUSY = "cu-deepseek-v3-0324-tee"
NAMES = {"train": "train", "cal_a": "cal_a", "cal_b": "cal_b", "test": "test"}


def _pairs(ep: pd.DataFrame) -> pd.DataFrame:
    e = ep[
        (ep["rule"] == "track") & np.isclose(ep["alpha"], 0.05) & (ep["seed"] == 0) & ep["eligible"]
    ]
    return e.pivot_table(
        index=["run_id", "onset"], columns="method", values="early", aggfunc="first"
    )


def _compare(f: np.ndarray, lv: np.ndarray) -> dict[str, Any]:
    b, c = int((f & ~lv).sum()), int((~f & lv).sum())
    return {"n": len(f), "only_forecast": b, "only_level": c,
            "mcnemar_p": float(binomtest(b, b + c, 0.5).pvalue) if b + c else 1.0,
            "upper95_p_only_forecast": cp_upper(b, len(f))}  # fmt: skip


def missing() -> dict[str, Any]:
    rows = []
    for tag, *_ in cu.STRATA:
        for d in range(282, cu.TEST_DAYS[1]):
            raw = cu.load_day(tag, d)
            if raw.empty:
                continue
            t = raw["ttft"].to_numpy(float)
            ok = np.isfinite(t) & (t >= 0)
            rows.append({"stratum": tag, "day": d, "split": cu.split_of_day(d), "n": len(t),
                         "missing": int((~ok).sum())})  # fmt: skip
    df = pd.DataFrame(rows)
    by = df.groupby(["stratum", "split"])[["n", "missing"]].sum()
    shares = (by["missing"] / by["n"]).unstack("split").round(4).to_dict(orient="index")
    test = df[df["split"] == "test"].assign(share=lambda x: x["missing"] / x["n"])
    share = {f"{r.stratum}/day{r.day:03d}": r.share for r in test.itertuples()}
    pairs = pd.concat(_pairs(pd.read_csv(p)) for p in sorted(ROOT.glob("cu-*/episodes.csv")))
    pairs = pairs.reset_index()
    pairs["missing_share"] = pairs["run_id"].map(share)
    out: dict[str, Any] = {"share_by_split": shares,
                           "test_day_share": test.groupby("stratum")["share"].describe().round(3).to_dict(orient="index")}  # fmt: skip
    for cap in (0.10, 0.20):
        sel = pairs[pairs["missing_share"] <= cap]
        f, lv = (
            sel["sit-forecast"].astype(bool).to_numpy(),
            sel["sit-level"].astype(bool).to_numpy(),
        )
        out[f"primary_on_days_missing_at_most_{int(cap * 100)}pct"] = _compare(f, lv) | {
            "stratum_days": int(sel["run_id"].nunique())
        }
    # the busiest stream: daily missing share against the daily share of breached windows
    w = pd.read_parquet(ROOT / BUSY / "windows.parquet")
    w = w[(w["method"] == "sit-forecast") & (w["rule"] == "track") & np.isclose(w["alpha"], 0.05)]
    det = w[w["n"] >= N_MIN]
    breach = det.groupby("run_id")["class"].apply(lambda s: float((s == 2).mean()))
    ms = breach.index.map(share)
    rho, p = spearmanr(ms, breach.to_numpy())
    out["busiest_missing_vs_breach_share"] = {
        "days": len(breach),
        "spearman": float(rho),
        "p": float(p),
    }
    return out


def window_sizes() -> dict[str, Any]:
    out: dict[str, Any] = {}
    for d in sorted(ROOT.glob("cu-*")):
        w = pd.read_parquet(d / "windows.parquet")
        w = w[
            (w["method"] == "sit-forecast") & (w["rule"] == "track") & np.isclose(w["alpha"], 0.05)
        ]
        out[d.name] = {"median_requests_per_window": float(w["n"].median()),
                       "median_determined": float(w.loc[w["n"] >= N_MIN, "n"].median()),
                       "share_windows_at_least_1000": float((w["n"] >= 1000).mean())}  # fmt: skip
    # the four windows before each eligible onset in the busiest stream
    w = pd.read_parquet(ROOT / BUSY / "windows.parquet")
    w = w[(w["method"] == "sit-forecast") & (w["rule"] == "track") & np.isclose(w["alpha"], 0.05)]
    ep = pd.read_csv(ROOT / BUSY / "episodes.csv")
    ep = ep[(ep["method"] == "sit-forecast") & (ep["rule"] == "track") & np.isclose(ep["alpha"], 0.05)
            & (ep["seed"] == 0) & ep["eligible"]]  # fmt: skip
    nmap = w.set_index(["run_id", "index"])["n"]
    pre = [nmap.get((r.run_id, r.onset - k)) for r in ep.itertuples() for k in range(1, 5)]
    pre_n = np.array([x for x in pre if x is not None], dtype=float)
    out["busiest_pre_onset"] = {"windows": len(pre_n), "median": float(np.median(pre_n)),
                                "share_at_least_1000": float((pre_n >= 1000).mean())}  # fmt: skip
    return out


def operator_units() -> dict[str, Any]:
    out: dict[str, Any] = {}
    runs = pd.concat(pd.read_csv(p) for p in sorted(ROOT.glob("cu-*/runs.csv")))
    runs = runs[np.isclose(runs["alpha"], 0.05) & (runs["seed"] == 0)]
    for rule in ("track", "track-chain"):
        for m in ("sit-forecast", "sit-level", "static", "sit-spread"):
            g = runs[(runs["method"] == m) & (runs["rule"] == rule)]
            if g.empty:
                continue
            alarms_pre = g["alarms_pre_breach"].sum()
            fa = g["fa_count"].sum()
            out[f"{rule}/{m}"] = {
                "false_alarm_windows_per_stream_day": float(fa / len(g)),
                "precision": float(alarms_pre / (alarms_pre + fa))
                if alarms_pre + fa
                else float("nan"),
                "early_recall": float(g["early_detected"].sum() / g["n_eligible"].sum()),
                "median_lead_s_of_run_medians": float(g["lead_median_s"].median()),
            }
    return out


def matched_config() -> dict[str, Any]:
    out: dict[str, Any] = {}
    for d in sorted(ROOT.glob("cu-*")):
        meta = json.loads((d / "meta.json").read_text())
        cf, cl = meta["chosen"]["sit-forecast"], meta["chosen"]["sit-level"]
        if cf == cl:
            continue
        runs = cu.stratum_runs(d.name, range(282, cu.TEST_DAYS[1]))
        splits = Splits.from_runs(runs, NAMES)
        slo = slo_rule(splits.train, 0.9)
        methods = [
            dataclasses.replace(BY_NAME[m], grid=[cl]) for m in ("sit-forecast", "sit-level")
        ]
        res = evaluate(methods, splits, slo, (0.05,), ("track",), tag=d.name)
        ep = pd.DataFrame(res.episodes)
        pv = _pairs(ep)
        f = pv["sit-forecast"].astype(bool).to_numpy()
        lv = pv["sit-level"].astype(bool).to_numpy()
        reg = _pairs(pd.read_csv(d / "episodes.csv"))
        out[d.name] = {"forecast_config_registered": cf, "level_config": cl,
                       "registered": _compare(reg["sit-forecast"].astype(bool).to_numpy(),
                                              reg["sit-level"].astype(bool).to_numpy()),
                       "forecast_with_level_config": _compare(f, lv)}  # fmt: skip
        print(d.name, out[d.name], flush=True)
    return out


def busiest_detectors() -> dict[str, Any]:
    """Exploratory: in the busiest stream (the largest windows), every detector's early recall and
    realized rate under per-run tracking at 0.05, and the spread-only detector paired with
    SIT-level and with the static p95 threshold (exact McNemar, no correction)."""
    ep = pd.read_csv(ROOT / BUSY / "episodes.csv")
    pv = _pairs(ep)
    cal = pd.read_csv(ROOT / "calibration.csv")
    cal = cal[(cal["dataset"] == BUSY) & (cal["rule"] == "track") & np.isclose(cal["alpha"], 0.05)
              & (cal["seed"] == 0)].set_index("method")  # fmt: skip
    out: dict[str, Any] = {"eligible": len(pv), "early_recall": {}, "realized_fa": {}}
    for m in pv.columns:
        out["early_recall"][m] = float(pv[m].astype(bool).mean())
        if m in cal.index:
            out["realized_fa"][m] = float(cal.loc[m, "fa_rate"])
    sp = pv["sit-spread"].astype(bool).to_numpy()
    for other in ("sit-level", "static", "sit-forecast"):
        o = pv[other].astype(bool).to_numpy()
        b, c = int((sp & ~o).sum()), int((~sp & o).sum())
        out[f"spread_vs_{other}"] = {"only_spread": b, "only_other": c,
                                     "mcnemar_p": float(binomtest(b, b + c, 0.5).pvalue) if b + c else 1.0}  # fmt: skip
    meta = json.loads((ROOT / BUSY / "meta.json").read_text())
    out["spread_config"] = meta["chosen"]["sit-spread"]
    return out


def main() -> None:
    res: dict[str, Any] = {"post_hoc": True}
    for name, fn in (("window_sizes", window_sizes), ("operator_units", operator_units),
                     ("busiest_detectors", busiest_detectors), ("missing_ttft", missing),
                     ("matched_config", matched_config)):  # fmt: skip
        res[name] = fn()
        print(name, json.dumps(res[name], default=float)[:1500], flush=True)
    (ROOT / "posthoc.json").write_text(json.dumps(res, indent=1, default=float))


if __name__ == "__main__":
    main()
