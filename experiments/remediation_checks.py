"""Post-hoc checks added in the remediation of the external audit (all exploratory, none registered).

    python -m experiments.remediation_checks zscore         # a non-degenerate z-score baseline
    python -m experiments.remediation_checks bg-shift       # BurstGPT requests placed 1-2 s later
    python -m experiments.remediation_checks intervals      # Campaign B's registered intervals
    python -m experiments.remediation_checks tracker-reach  # did the 1% trackers reach the scores?
    python -m experiments.remediation_checks boot-units     # the recall-difference bootstrap units

Each writes ``results/remediation/<name>.json``. They qualify registered results and never replace
them; ``docs/REMEDIATION.md`` (findings N16-N21) says which finding each answers.

- ``zscore``: the registered z-score baseline keeps forward-filled levels in its rolling history,
  so after three or more undetermined windows its standard deviation collapses to the 1e-6 floor
  and its score reaches 1e5 or more, which also stretches its tracker's score range. The check
  re-runs the HB3/HP3 comparison of SIT-forecast against the registered z-score and against the
  library's corrected one (history over determined windows, sd floored at 0.01), per-run tracking
  at alpha = 0.05, and recomputes Holm's correction with the corrected z-score in place of the
  registered one.
- ``bg-shift``: BurstGPT records submission time and elapsed time in whole seconds, so
  ``Timestamp + Elapsed`` is the earliest possible completion; the true one lies up to 2 s later.
  The registered primary comparison is re-run with every request placed 1 s and 2 s later (2 s
  never counts a request before it completed).
- ``intervals``: PROTOCOL_B registers run-level bootstrap intervals for HB2-lead (the median lead
  difference) and for every detector's AUROC (HB3); they were not computed before.
- ``tracker-reach``: with fewer CAL-B normal windows than the split-conformal rank needs, the
  tracker starts at the top of its range and needs about 12.5/alpha normal windows without alarms
  to reach the largest calibration score; until then it raises no false alarm by construction.
- ``boot-units``: the registered recall-difference bootstrap resamples runs that hold an eligible
  episode; this compares resampling every TEST run and every calendar day.
"""

from __future__ import annotations

import argparse
import json
import math
from typing import Any

import numpy as np
import pandas as pd
from scipy.stats import mannwhitneyu

from experiments.data import REPO, load_campaign
from experiments.evaluate import Splits, evaluate, slo_rule
from experiments.production import analyze as an
from experiments.registry import BY_NAME, Method, _baseline, _grid, _own_native
from experiments.stats import cluster_bootstrap_recall_diff, complete_pivot, holm, mcnemar_exact
from sit.baselines import ZScore

RES = REPO / "results"
OUT = RES / "remediation"
NAMES = {"train": "train", "cal_a": "cal_a", "cal_b": "cal_b", "test": "test"}
CAMPAIGN_B = REPO / "data" / "testbed" / "campaign-2026-11b"
ZCORR = Method("zscore-corrected", _grid(window=[4, 8, 16, 32]), _baseline(ZScore), _own_native)


def _write(name: str, obj: Any) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{name}.json").write_text(json.dumps(obj, indent=1, default=float) + "\n")
    print(json.dumps(obj, indent=1, default=float)[:4000])


# --- sources ---------------------------------------------------------------------------------


def _strata(source: str) -> dict[str, Any]:
    """Run builders per stratum, exactly as the registered analyses build them."""
    if source == "campaign_b":
        return {"testbed-conv": lambda: load_campaign(CAMPAIGN_B, on_excluded="skip")}
    from experiments.production.run import BG_STRATA, FI_STRATA, GHCP_STRATA

    if source == "freeinference":
        from experiments.production import freeinference as fi

        rec = fi.load(fi.WEEKS)
        return {f"fi-{m}-{p}": (lambda m=m, p=p: fi.stratum_runs(rec, m, p)) for m, p in FI_STRATA}
    if source == "burstgpt":
        from experiments.production import burstgpt as bg

        raw = bg.read(None)
        t0 = float(raw.attrs["t0"])
        rec = bg.to_records(raw)
        return {
            f"bg-{m}-{lt.split()[0]}": (lambda m=m, lt=lt: bg.stratum_runs(rec, t0, m, lt))
            for m, lt in BG_STRATA
        }
    from experiments.production import ghcp

    models = GHCP_STRATA[15.0]
    calls = ghcp.load(ghcp.DATES, sub="calls_all")
    rec = ghcp.to_records(calls[calls["model"].isin(models)])
    return {
        f"ghcp-{m.replace(' ', '-')}": (lambda m=m: ghcp.stratum_runs(rec, m, width=15.0))
        for m in models
    }


def _evaluate(source: str, methods: list[Method], rules: tuple[str, ...]):  # type: ignore[no-untyped-def]
    eps, runs, chosen = [], [], {}
    for tag, make in _strata(source).items():
        sp = Splits.from_runs(make(), NAMES)
        slo = slo_rule(sp.train)
        res = evaluate(methods, sp, slo, (0.05,), rules, tag=tag, keep_methods=())
        f = res.frames()
        eps.append(f["episodes"])
        runs.append(f["runs"])
        chosen[tag] = res.chosen
        print(f"{source} {tag}: SLO {slo:.3f}, chosen {res.chosen}", flush=True)
    return pd.concat(eps, ignore_index=True), pd.concat(runs, ignore_index=True), chosen


# --- z-score -------------------------------------------------------------------------------


def _committed_paired(source: str) -> pd.DataFrame:
    path = {"campaign_b": RES / "testbed-b" / "paired.csv",
            "freeinference": RES / "production" / "freeinference" / "test" / "paired.csv",
            "burstgpt": RES / "production" / "burstgpt" / "test" / "paired.csv",
            "ghcp": RES / "production" / "ghcp" / "test" / "paired.csv"}[source]  # fmt: skip
    p = pd.read_csv(path)
    return p[p["scope"] == "pooled"] if "scope" in p.columns else p


def zscore() -> None:
    methods = [BY_NAME["sit-forecast"], BY_NAME["zscore"], ZCORR]
    out: dict[str, Any] = {"post_hoc": True, "rule": "track", "alpha": 0.05, "sources": {}}
    for source in ("campaign_b", "freeinference", "burstgpt", "ghcp"):
        ep, rr, chosen = _evaluate(source, methods, ("track",))
        prim = an._primary(ep)
        det = prim[prim["eligible"]].pivot_table(
            index=["dataset", "run_id", "onset"], columns="method", values="early", aggfunc="first"
        )
        complete_pivot(det, [m.name for m in methods])
        fa = rr[rr["rule"] == "track"].groupby("method")[["fa_count", "n_normal"]].sum()
        rng = rr[rr["rule"] == "track"].groupby("method")["score_range"].median()
        row: dict[str, Any] = {"eligible": len(det), "chosen": chosen,
                               "recall_forecast": float(det["sit-forecast"].mean())}  # fmt: skip
        for z in ("zscore", "zscore-corrected"):
            mc = mcnemar_exact(det["sit-forecast"].astype(bool), det[z].astype(bool))
            row[z] = {"recall": float(det[z].mean()), "only_forecast": mc["only_a"],
                      "only_z": mc["only_b"], "mcnemar_p": mc["p"],
                      "fa_rate": float(fa.loc[z, "fa_count"] / fa.loc[z, "n_normal"]),
                      "score_range_median": float(rng.loc[z])}  # fmt: skip
        # Holm over the registered family with the corrected z-score's p in place of the
        # registered z-score's (HB3: eight comparisons without SIT-level; HP3: nine with it).
        com = _committed_paired(source)
        fam = com[com["other"] != "sit-level"] if source == "campaign_b" else com
        p = dict(zip(fam["other"], fam["mcnemar_p"], strict=True))
        row["registered_zscore_p_check"] = float(p.get("zscore", math.nan))
        p_corr = {**p, "zscore": row["zscore-corrected"]["mcnemar_p"]}
        names = sorted(p_corr)
        row["holm_registered"] = dict(zip(names, holm([p[n] for n in names]), strict=True))
        row["holm_with_corrected_zscore"] = dict(
            zip(names, holm([p_corr[n] for n in names]), strict=True)
        )
        out["sources"][source] = row
    _write("zscore", out)


# --- BurstGPT placement -------------------------------------------------------------------------


def bg_shift() -> None:
    from experiments.production import burstgpt as bg
    from experiments.production.run import BG_STRATA

    raw = bg.read(None)
    t0 = float(raw.attrs["t0"])
    base = bg.to_records(raw)
    ok = base["status"].to_numpy() == "ok"
    methods = [BY_NAME["sit-forecast"], BY_NAME["sit-level"]]
    out: dict[str, Any] = {"post_hoc": True, "width_s": bg.WIDTH_S, "shifts": {}}
    for shift in (0.0, 1.0, 2.0):
        rec = base.assign(t_obs=base["t_obs"].to_numpy() + np.where(ok, shift, 0.0))
        eps = []
        for model, lt in BG_STRATA:
            tag = f"bg-{model}-{lt.split()[0]}"
            sp = Splits.from_runs(bg.stratum_runs(rec, t0, model, lt), NAMES)
            slo = slo_rule(sp.train)
            res = evaluate(methods, sp, slo, (0.05,), ("track",), tag=tag, keep_methods=())
            eps.append(res.frames()["episodes"])
            print(f"shift +{shift:.0f} s {tag}: SLO {slo:.1f}, chosen {res.chosen}", flush=True)
        eq = an.equivalence(an._primary(pd.concat(eps, ignore_index=True)))
        out["shifts"][f"+{shift:.0f}s"] = eq
    committed = json.loads((RES / "production" / "burstgpt" / "test" / "equivalence.json")
                           .read_text())["pooled"]  # fmt: skip
    keys = ("n", "only_forecast", "only_level", "both", "neither")
    out["shift_0_reproduces_committed"] = all(out["shifts"]["+0s"][k] == committed[k] for k in keys)
    _write("bg_shift", out)


# --- registered intervals of Campaign B ------------------------------------------------------


def intervals(n_boot: int = 2000, seed: int = 0) -> None:
    ep = pd.read_csv(RES / "testbed-b" / "episodes.csv")
    win = pd.read_parquet(RES / "testbed-b" / "windows.parquet")
    prim = an._primary(ep)
    el = prim[prim["eligible"]]
    lead = el.pivot_table(index=["run_id", "onset"], columns="method", values="lead_s",
                          aggfunc="first")  # fmt: skip
    det = el.pivot_table(index=["run_id", "onset"], columns="method", values="early",
                         aggfunc="first")  # fmt: skip
    complete_pivot(det, ["sit-forecast", "sit-level"])
    both = det["sit-forecast"].astype(bool) & det["sit-level"].astype(bool)
    d = (lead.loc[both, "sit-forecast"] - lead.loc[both, "sit-level"]).reset_index()
    d.columns = ["run_id", "onset", "diff"]
    rng = np.random.default_rng(seed)
    runs = d["run_id"].unique()
    boot = []
    for _ in range(n_boot):
        pick = rng.choice(runs, size=len(runs), replace=True)
        boot.append(
            float(np.median(np.concatenate([d.loc[d["run_id"] == r, "diff"] for r in pick])))
        )
    lead_out = {"n_both": len(d), "median_diff_s": float(np.median(d["diff"])),
                "run_bootstrap_95": [float(np.percentile(boot, 2.5)), float(np.percentile(boot, 97.5))]}  # fmt: skip
    pw = an._primary(win)
    au = {}
    runs_w = pw["run_id"].unique()
    for method, g in pw.groupby("method"):
        g = g[np.isfinite(g["score"].to_numpy(float)) & g["class"].isin([0, 1])]

        def auc(x: pd.DataFrame) -> float:
            pos = x.loc[x["class"] == 1, "score"].to_numpy(float)
            neg = x.loc[x["class"] == 0, "score"].to_numpy(float)
            if not len(pos) or not len(neg):
                return math.nan
            return float(mannwhitneyu(pos, neg).statistic / (len(pos) * len(neg)))

        by_run = {r: g[g["run_id"] == r] for r in runs_w}
        vals = []
        r2 = np.random.default_rng(seed)
        for _ in range(n_boot):
            pick = r2.choice(runs_w, size=len(runs_w), replace=True)
            vals.append(auc(pd.concat([by_run[r] for r in pick])))
        vals = [v for v in vals if math.isfinite(v)]
        au[method] = {"auroc": auc(g), "run_bootstrap_95": [float(np.percentile(vals, 2.5)),
                                                            float(np.percentile(vals, 97.5))]}  # fmt: skip
    committed = pd.read_csv(RES / "testbed-b" / "auroc.csv").set_index("method")["auroc"]
    for m, v in au.items():
        v["matches_committed_point"] = bool(math.isclose(v["auroc"], committed[m], rel_tol=1e-12))
    _write("campaign_b_intervals", {"registered_in": "PROTOCOL_B section 2 (HB2-lead, HB3)",
                                    "computed": "2026-11-05, remediation (registered, not computed before)",
                                    "hb2_lead": lead_out, "hb3_auroc": au})  # fmt: skip


# --- did the 1% trackers reach the scores? ----------------------------------------------------


def tracker_reach() -> None:
    prod = sorted(
        p for d in ("freeinference", "burstgpt", "ghcp") for p in (RES / "production" / d / "test").iterdir()
        if (p / "runs.csv").exists()
    )  # fmt: skip
    dirs = [RES / "testbed-b", *prod]
    out: dict[str, Any] = {"post_hoc": True, "alpha": 0.01, "strata": {}}
    for d in dirs:
        r = pd.read_csv(d / "runs.csv")
        r = r[np.isclose(r["alpha"], 0.01) & (r["seed"] == 0)]
        split_inf = r[r["rule"] == "split"].groupby("method")["tau_start"].first().apply(
            lambda x: not math.isfinite(float(x)))  # fmt: skip
        ch = r[r["rule"] == "track-chain"].groupby("method")[["fa_count", "n_normal"]].sum()
        rows = {}
        for m in ch.index:
            top = bool(split_inf.get(m, False))
            k, fa = int(ch.loc[m, "n_normal"]), int(ch.loc[m, "fa_count"])
            rows[m] = {"starts_at_top": top, "normal_windows": k, "false_alarms": fa,
                       "never_reached_scores": bool(top and fa == 0 and k < 12.5 / 0.01)}  # fmt: skip
        name = "testbed-b" if d.name == "testbed-b" else d.name
        out["strata"][name] = {"detectors": len(rows),
                               "never_reached": sum(v["never_reached_scores"] for v in rows.values()),
                               "detail": rows}  # fmt: skip
    _write("tracker_reach", out)


# --- bootstrap units ---------------------------------------------------------------------------


def boot_units(n_boot: int = 2000, seed: int = 0) -> None:
    out: dict[str, Any] = {"post_hoc": True}
    root = RES / "production" / "freeinference" / "test"
    eps = pd.concat([pd.read_csv(p / "episodes.csv") for p in sorted(root.iterdir())
                     if (p / "episodes.csv").exists()], ignore_index=True)  # fmt: skip
    runs = pd.concat([pd.read_csv(p / "runs.csv") for p in sorted(root.iterdir())
                      if (p / "runs.csv").exists()], ignore_index=True)  # fmt: skip
    prim = an._primary(eps)
    pair = prim[prim["method"].isin(["sit-forecast", "sit-level"])]
    point, lo, hi = cluster_bootstrap_recall_diff(pair, "sit-forecast", "sit-level", n_boot, seed)
    out["registered_runs_with_episodes"] = [point, lo, hi]
    el = pair[pair["eligible"]].pivot_table(index=["run_id", "onset"], columns="method",
                                            values="early", aggfunc="first").reset_index()  # fmt: skip
    el["day"] = el["run_id"].map(an.calendar_day)
    test_runs = runs[runs["rule"] == "track"]["run_id"].unique()

    def boot(units: np.ndarray, key: str) -> list[float]:
        groups = {u: el[el[key] == u] for u in units}
        rng = np.random.default_rng(seed)
        diffs = []
        for _ in range(n_boot):
            s = pd.concat([groups[u] for u in rng.choice(units, size=len(units), replace=True)])
            if len(s):
                diffs.append(
                    s["sit-forecast"].astype(float).mean() - s["sit-level"].astype(float).mean()
                )
        return [point, float(np.percentile(diffs, 2.5)), float(np.percentile(diffs, 97.5))]

    out["all_test_runs"] = [*boot(test_runs, "run_id"), len(test_runs)]
    days = np.array(sorted({an.calendar_day(r) for r in test_runs}))
    out["calendar_days"] = [*boot(days, "day"), len(days)]
    _write("boot_units", out)


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument(
        "check", choices=["zscore", "bg-shift", "intervals", "tracker-reach", "boot-units"]
    )
    a = ap.parse_args()
    {"zscore": zscore, "bg-shift": bg_shift, "intervals": intervals,
     "tracker-reach": tracker_reach, "boot-units": boot_units}[a.check]()  # fmt: skip


if __name__ == "__main__":
    main()
