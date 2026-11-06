"""Sketch-backed monitoring against exact-quantile SLO truth, Campaign B (audit F08; post hoc).

    python -m experiments.sketch_validation

HB5 (registered) compared SIT-forecast's alarm decisions on exact and DDSketch window quantiles and
failed its 1% criterion (2.55% of decisions differed). A deployed detector fed by sketches also
derives its *labels* from the sketch's p95, and those labels decide which windows count as normal
and update the threshold. Theorem 1 holds for the labels the detector computes; it says nothing
about false alarms judged against the exact SLO. This module measures that operational gap on the
Campaign B TEST runs, for window quantiles computed five ways:

- ``exact``: linear interpolation (the registered definition, and the truth here);
- ``lower``: the exact order statistic of rank floor(0.95 (n - 1)), which is what a DDSketch
  estimates, so ``exact`` against ``lower`` isolates the quantile definition;
- ``sketch-<eps>``: DDSketch with relative accuracy eps in {0.005, 0.01 (HB5), 0.02, 0.05}.

For each variant the detector is SIT-forecast with its registered configuration and per-run
tracking at alpha = 0.05, set up three ways: the registered model and exact CAL-B calibration (the
HB5 setting: only the TEST inputs change); the registered model calibrated on the variant's CAL-B
windows; and the model refit on the variant's TRAIN windows and calibrated on its CAL-B windows
(a deployment that uses the same quantile definition throughout). Reported:
the exact-versus-variant breach confusion matrix and window-class disagreement; alarm
disagreement with the exact detector; false alarms, early recall and lead times judged against
exact labels; the calibration the detector believes (its own labels) against the operational one;
disagreement by requests per window and by distance of the exact p95 from the SLO; and each
sketch's memory and time per window. HB5's registered result is unchanged.

Writes ``results/sketch_validation/{summary.json, variants.csv, near_slo.csv, by_count.csv}``.
"""

from __future__ import annotations

import json
import time
from dataclasses import replace
from typing import Any

import numpy as np
import pandas as pd

from experiments.data import (
    HORIZON,
    N_MIN,
    REPO,
    WIDTH_S,
    Run,
    load_campaign,
    read_testbed_requests,
)
from experiments.evaluate import Splits, fit, labels, make_calibrator, slo_rule
from experiments.registry import BY_NAME
from experiments.stats import mcnemar_exact
from sit.detector import Detector
from sit.labels import WindowClass
from sit.metrics import evaluate_alarms
from sit.sketch import DDSketch
from sit.windows import WindowSeries, windows_from_requests

ROOT = REPO / "data" / "testbed" / "campaign-2026-11b"
OUT = REPO / "results" / "sketch_validation"
NAMES = {"train": "train", "cal_a": "cal_a", "cal_b": "cal_b", "test": "test"}
EPS = (0.005, 0.01, 0.02, 0.05)
WARMUP_S = 150.0


def _requests(run: Run) -> tuple[np.ndarray, np.ndarray, float, float]:
    obs, man = read_testbed_requests(ROOT / run.run_id)
    t0 = float(man["t_load_start"]) + WARMUP_S
    t1 = float(man["t_load_start"]) + float(man["duration_s"])
    return obs["t_obs"].to_numpy(), obs["ttft"].to_numpy(), t0, t1


def variant_series(run: Run, variant: str) -> WindowSeries:
    if variant == "exact":
        return run.series
    t_obs, ttft, t0, t1 = _requests(run)
    if variant == "lower":
        return windows_from_requests(t_obs, ttft, WIDTH_S, t0=t0, t1=t1, method="lower",
                                     run_id=run.run_id)  # fmt: skip
    eps = float(variant.split("-", 1)[1])
    return windows_from_requests(t_obs, ttft, WIDTH_S, t0=t0, t1=t1, method="sketch", eps=eps,
                                 run_id=run.run_id)  # fmt: skip


def sketch_cost(runs: list[Run], eps: float) -> dict[str, float]:
    """Buckets per window and time per added request and per p95 query (this machine)."""
    buckets, adds, queries, n_req = [], 0.0, 0.0, 0
    for r in runs:
        t_obs, ttft, t0, _ = _requests(r)
        k = np.floor((t_obs - t0) / WIDTH_S).astype(int)
        for w in np.unique(k[k >= 0]):
            vals = ttft[k == w]
            sk = DDSketch(eps)
            a = time.perf_counter()
            for v in vals:
                sk.add(float(v))
            b = time.perf_counter()
            sk.quantile(0.95)
            c = time.perf_counter()
            adds += b - a
            queries += c - b
            n_req += len(vals)
            buckets.append(sk.num_buckets)
    return {"buckets_mean": float(np.mean(buckets)), "buckets_max": int(np.max(buckets)),
            "add_us_per_request": 1e6 * adds / max(n_req, 1),
            "p95_query_us": 1e6 * queries / max(len(buckets), 1)}  # fmt: skip


def run_variant(
    splits: Splits, model: Any, slo: float, variant: str, exact_cal: bool, truth: dict[str, Any],
    retrain: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:  # fmt: skip
    method = BY_NAME["sit-forecast"]
    if retrain is not None:  # the ridge refit on this variant's TRAIN windows (same configuration)
        train = [replace(r, series=variant_series(r, variant)) for r in splits.train]
        model = fit(method, retrain, train, slo, seed=0)
    cal_b = [replace(r, series=variant_series(r, "exact" if exact_cal else variant))
             for r in splits.cal_b]  # fmt: skip
    cal = make_calibrator("track", 0.05, method, model,
                          Splits(splits.train, splits.cal_a, cal_b, splits.test), slo)  # fmt: skip
    tot = {"windows": 0, "alarm_diff": 0, "fa": 0, "normal_exact": 0, "own_fa": 0,
           "own_normal": 0, "eligible": 0, "early": 0, "lead_s": [], "early_flags": []}  # fmt: skip
    rows = []
    for r in splits.test:
        s = variant_series(r, variant)
        det = Detector(model, cal, slo=slo, n_min=N_MIN, horizon=HORIZON)
        alarms = np.array([d.alarm for d in det.run(s)], dtype=bool)
        t = truth[r.run_id]
        m, eps = evaluate_alarms(alarms, t["classes"], t["episodes"], HORIZON, s.width)
        tot["windows"] += len(alarms)
        tot["alarm_diff"] += int((alarms != t["alarms"]).sum())
        tot["fa"] += int(m.fa_count)
        tot["normal_exact"] += int(m.n_normal)
        tot["own_fa"] += det.stats.false_alarms_applied
        tot["own_normal"] += det.stats.feedback_normal
        for ep, er in zip(t["episodes"], eps, strict=True):
            if ep.eligible:
                tot["eligible"] += 1
                tot["early"] += int(er.early)
                tot["early_flags"].append(bool(er.early))
                if er.early:
                    tot["lead_s"].append(er.lead_windows * s.width)
        p_e, p_v = r.series.quantile(0.95), s.quantile(0.95)
        det_ = r.series.n >= N_MIN
        lab_v = labels(s, slo).classes
        for i in range(len(s)):
            rows.append({"variant": variant, "run_id": r.run_id, "n": int(r.series.n[i]),
                         "determined": bool(det_[i]), "p95_exact": p_e[i], "p95_variant": p_v[i],
                         "breach_exact": bool(det_[i] and p_e[i] > slo),
                         "breach_variant": bool(det_[i] and p_v[i] > slo),
                         "class_exact": int(t["classes"][i]), "class_variant": int(lab_v[i])})  # fmt: skip
    return tot, rows


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    runs = load_campaign(ROOT, on_excluded="skip")
    splits = Splits.from_runs(runs, NAMES)
    slo = slo_rule(splits.train)
    chosen = json.loads((REPO / "results" / "testbed-b" / "meta.json").read_text())["chosen"]
    model = fit(BY_NAME["sit-forecast"], chosen["sit-forecast"], splits.train, slo, seed=0)
    exact_cal = make_calibrator("track", 0.05, BY_NAME["sit-forecast"], model, splits, slo)
    truth: dict[str, Any] = {}
    for r in splits.test:
        lab = labels(r.series, slo)
        det = Detector(model, exact_cal, slo=slo, n_min=N_MIN, horizon=HORIZON)
        alarms = np.array([d.alarm for d in det.run(r.series)], dtype=bool)
        _, er = evaluate_alarms(alarms, lab.classes, lab.episodes, HORIZON, r.series.width)
        truth[r.run_id] = {"classes": lab.classes, "episodes": lab.episodes, "alarms": alarms,
                           "early": [e.early for ep, e in zip(lab.episodes, er, strict=True)
                                     if ep.eligible]}  # fmt: skip
    exact_early = np.array([x for r in splits.test for x in truth[r.run_id]["early"]], dtype=bool)
    variants = ["exact", "lower", *(f"sketch-{e}" for e in EPS)]
    summary: dict[str, Any] = {"post_hoc": True, "slo_s": slo, "alpha": 0.05, "variants": {}}
    table, win_rows = [], []
    setups = (("exact CAL-B", True, False), ("variant CAL-B", False, False),
              ("variant TRAIN and CAL-B", False, True))  # fmt: skip
    for v in variants:
        for name, ecal, refit in setups:
            if v == "exact" and name != "exact CAL-B":
                continue
            cfg = chosen["sit-forecast"] if refit else None
            tot, rows = run_variant(splits, model, slo, v, ecal, truth, cfg)
            lead = np.asarray(tot.pop("lead_s"), dtype=float)
            flags = np.asarray(tot.pop("early_flags"), dtype=bool)
            mc = mcnemar_exact(exact_early, flags)
            rec = {"variant": v, "setup": name,
                   **tot,
                   "alarm_diff_share": tot["alarm_diff"] / tot["windows"],
                   "fa_rate_vs_exact_truth": tot["fa"] / max(tot["normal_exact"], 1),
                   "fa_rate_own_labels": tot["own_fa"] / max(tot["own_normal"], 1),
                   "early_recall_vs_exact_truth": tot["early"] / max(tot["eligible"], 1),
                   "early_only_exact": int(mc["only_a"]), "early_only_variant": int(mc["only_b"]),
                   "early_mcnemar_p": float(mc["p"]),
                   "lead_s_median": float(np.median(lead)) if lead.size else float("nan")}  # fmt: skip
            table.append(rec)
            if name == "exact CAL-B":
                win_rows += rows
    tab = pd.DataFrame(table)
    w = pd.DataFrame(win_rows)
    w = w[w["determined"]]
    conf = []
    for v, g in w.groupby("variant", sort=False):
        be, bv = g["breach_exact"], g["breach_variant"]
        rel = g["p95_variant"] / g["p95_exact"] - 1
        conf.append({"variant": v, "determined_windows": len(g),
                     "breach_both": int((be & bv).sum()), "breach_exact_only": int((be & ~bv).sum()),
                     "breach_variant_only": int((~be & bv).sum()), "breach_neither": int((~be & ~bv).sum()),
                     "class_disagreement_share": float((g["class_exact"] != g["class_variant"]).mean()),
                     "normal_exact_not_normal_variant": int(((g["class_exact"] == WindowClass.NORMAL) & (g["class_variant"] != WindowClass.NORMAL)).sum()),
                     "normal_variant_not_normal_exact": int(((g["class_variant"] == WindowClass.NORMAL) & (g["class_exact"] != WindowClass.NORMAL)).sum()),
                     "p95_rel_diff_median": float(rel.median()),
                     "p95_rel_diff_p05": float(rel.quantile(0.05)),
                     "p95_rel_diff_p95": float(rel.quantile(0.95))})  # fmt: skip
    confusion = pd.DataFrame(conf)
    w["flip"] = w["breach_exact"] != w["breach_variant"]
    w["dist"] = pd.cut((w["p95_exact"] / slo - 1).abs(), [0, 0.01, 0.02, 0.05, 0.1, np.inf],
                       right=False, labels=["<1%", "1-2%", "2-5%", "5-10%", ">=10%"])  # fmt: skip
    near = w.groupby(["variant", "dist"], observed=True)["flip"].agg(["sum", "count"]).reset_index()
    w["n_bin"] = pd.cut(w["n"], [N_MIN, 30, 40, 60, np.inf], right=False,
                        labels=["20-29", "30-39", "40-59", ">=60"])  # fmt: skip
    by_n = (
        w.groupby(["variant", "n_bin"], observed=True)["flip"].agg(["sum", "count"]).reset_index()
    )
    cost = {f"sketch-{e}": sketch_cost(splits.test, e) for e in EPS}
    out = tab.merge(confusion, on="variant", how="left")
    out.to_csv(OUT / "variants.csv", index=False)
    near.to_csv(OUT / "near_slo.csv", index=False)
    by_n.to_csv(OUT / "by_count.csv", index=False)
    summary["variants"] = {f"{r['variant']} / {r['setup']}": r for r in out.to_dict("records")}
    # Bucket counts are deterministic and stay in the summary; wall-clock costs are machine-specific
    # and go to timing.json, which the verification matrix restores after a re-run (as for every
    # other timing.json), so that a re-run can be compared byte for byte.
    timing_keys = ("add_us_per_request", "p95_query_us")
    summary["sketch_cost"] = {k: {f: v for f, v in c.items() if f not in timing_keys}
                              for k, c in cost.items()}  # fmt: skip
    (OUT / "summary.json").write_text(json.dumps(summary, indent=1, default=float))
    (OUT / "timing.json").write_text(json.dumps(
        {k: {f: c[f] for f in timing_keys} for k, c in cost.items()}, indent=1, default=float))  # fmt: skip
    cols = ["variant", "setup", "early_only_exact", "early_only_variant", "early_mcnemar_p",
            "alarm_diff_share", "fa_rate_vs_exact_truth",
            "fa_rate_own_labels", "early_recall_vs_exact_truth", "breach_exact_only",
            "breach_variant_only", "class_disagreement_share"]  # fmt: skip
    print(out[cols].round(4).to_string(index=False))
    print(json.dumps(cost, indent=1))


if __name__ == "__main__":
    main()
