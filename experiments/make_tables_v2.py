"""Numbers and tables of the v0.2 manuscript, generated from committed results only.

    python -m experiments.make_tables_v2

Writes ``paper/generated/numbers_v2.tex`` (one macro per number, used as ``\\res{Name}``) and
``paper/generated/v2_*.tex`` (tables). A result that does not exist yet (Campaign B before its
last run, benchmarks before they are run) leaves its macros undefined, so the PDF shows a visible
"NOT YET RUN" marker instead of a number. Nothing here is typed by hand.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from experiments.data import REPO

RES = REPO / "results"
GEN = REPO / "paper" / "generated"
PROD = RES / "production"
macros: dict[str, str] = {}
#: how detectors are named in running text
METHOD_NAMES = {"page-hinkley": "Page--Hinkley", "cusum": "CUSUM", "ewma": "EWMA",
                "holt": "Holt", "static": "the static threshold", "zscore": "the z-score",
                "gbt": "GBT", "sit-forecast": "SIT-forecast", "sit-level": "SIT-level",
                "sit-spread": "the spread-only detector"}  # fmt: skip
#: the registered z-score is degenerate (finding N16; results/remediation/zscore.json)
ZS_LABEL = "zscore (registered)$^{\\ddagger}$"


def m(name: str, value: Any) -> None:
    if not name.isalpha():
        raise ValueError(f"macro names must be letters only: {name}")
    macros[name] = str(value)


def num(x: float, d: int = 1) -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "--"
    return f"{x:,.{d}f}".replace(",", "{,}")


def integer(x: float) -> str:
    return f"{round(float(x)):,}".replace(",", "{,}")


def pct(x: float, d: int = 1) -> str:
    return num(100.0 * x, d)


def pval(p: float) -> str:
    if p < 0.001:
        return "<0.001"
    if p < 0.01:
        return f"{p:.3f}"
    s = f"{p:.2f}"
    if p < 0.05 <= float(s):  # never round a p-value below 0.05 up to "0.05"
        s = f"{p:.3f}"
    return s


def load_json(p: Path) -> Any:
    return json.loads(p.read_text()) if p.exists() else None


def eq_macros(prefix: str, eq: dict[str, Any]) -> None:
    m(prefix + "Eligible", integer(eq["n"]))
    m(prefix + "OnlyForecast", integer(eq["only_forecast"]))
    m(prefix + "OnlyLevel", integer(eq["only_level"]))
    m(prefix + "Both", integer(eq["both"]))
    m(prefix + "RecallForecast", pct(eq["recall_forecast"]))
    m(prefix + "RecallLevel", pct(eq["recall_level"]))
    m(prefix + "McNemarP", pval(eq["mcnemar_p"]))
    m(prefix + "Upper", pct(eq["upper95_p_only_forecast"]))
    m(prefix + "EquivalenceShown", "shown" if eq["equivalence_shown"] else "not shown")


def calib_summary(cal: pd.DataFrame) -> pd.DataFrame:
    ch = cal[cal["rule"] == "track-chain"].copy()
    ch["err"] = (ch["fa_rate"] - ch["alpha"]).abs()
    return (
        ch.groupby("dataset")
        .agg(n_normal=("n_normal", "max"), max_err=("err", "max"))
        .reset_index()
    )


def production(name: str, prefix: str) -> None:
    root = PROD / name / "test"
    if not (root / "equivalence.json").exists():
        return
    eq = load_json(root / "equivalence.json")
    eq_macros(prefix, eq["pooled"])
    f = eq["first_episode_per_day"]
    m(prefix + "FirstN", integer(f["n"]))
    m(prefix + "FirstUpper", pct(f["upper95_p_only_forecast"]))
    paired = pd.read_csv(root / "paired.csv")
    pooled = paired[paired["scope"] == "pooled"].set_index("other")
    if "sit-level" in pooled.index:
        r = pooled.loc["sit-level"]
        m(prefix + "Diff", pct(r["recall_diff"]))
        m(prefix + "DiffLo", pct(r["diff_lo"]))
        m(prefix + "DiffHi", pct(r["diff_hi"]))
        m(prefix + "LeadBoth", integer(r["lead_n_both"]))
        m(prefix + "LeadP", pval(r["wilcoxon_p"]))
    if "static" in pooled.index:
        m(prefix + "StaticRecall", pct(pooled.loc["static", "recall_other"]))
        m(prefix + "StaticP", pval(pooled.loc["static", "mcnemar_p_holm"]))
    cal = pd.read_csv(root / "calibration.csv")
    cs = calib_summary(cal)
    dense = cs.sort_values("n_normal").iloc[-1]
    m(prefix + "DenseNormal", integer(dense["n_normal"]))
    m(prefix + "DenseMaxErr", num(100 * dense["max_err"], 2))
    if len(cs) > 1:
        sparse = cs.sort_values("n_normal").iloc[:-1]
        m(prefix + "SparseNormalMin", integer(sparse["n_normal"].min()))
        m(prefix + "SparseNormalMax", integer(sparse["n_normal"].max()))
        m(prefix + "SparseMaxErr", num(100 * sparse["max_err"].max(), 0))
    # HP1 as registered: chained tracking within 3 points of every target, for every detector,
    # in each stratum.
    m(prefix + "HPOneHeld", integer(int((cs["max_err"] <= 0.03).sum())))
    m(prefix + "HPOneStrata", integer(len(cs)))
    # Thresholds fixed on the days just before TEST (split-conformal and PAC, calibrated on
    # CAL-B) at alpha = 0.05: the largest realized rate anywhere and the size of its stratum, and
    # the split-conformal range over detectors in the densest stratum. Native defaults are not
    # calibrated on those days and are left out.
    fx = cal[(cal["alpha"] == 0.05) & cal["rule"].isin(["split", "pac"])]
    top = fx.loc[fx["fa_rate"].idxmax()]
    m(prefix + "FixedFAMax", pct(top["fa_rate"], 0))
    m(prefix + "FixedFAMaxNormal", integer(top["n_normal"]))
    sp = fx[(fx["rule"] == "split") & (fx["dataset"] == dense["dataset"])]
    m(prefix + "DenseSplitFAMin", pct(sp["fa_rate"].min(), 1))
    m(prefix + "DenseSplitFAMax", pct(sp["fa_rate"].max(), 1))
    dp = fx[(fx["rule"] == "pac") & (fx["dataset"] == dense["dataset"])]
    m(prefix + "DensePACFAMin", pct(dp["fa_rate"].min(), 1))
    m(prefix + "DensePACFAMax", pct(dp["fa_rate"].max(), 1))
    # Which detector the largest rate belongs to, and what the others did in that stratum
    # (statistics review, finding 1: the maximum is one detector's).
    st = fx[fx["dataset"] == top["dataset"]]
    m(prefix + "FixedTopMethod", METHOD_NAMES.get(top["method"], top["method"]))
    others = st[st["method"] != top["method"]]
    m(prefix + "FixedTopOthersMin", pct(others["fa_rate"].min(), 1))
    m(prefix + "FixedTopOthersMax", pct(others["fa_rate"].max(), 1))
    ss = st[st["rule"] == "split"]
    over = ss[ss["fa_rate"] > 2 * 0.05]
    m(prefix + "FixedTopSplitOverN", integer(len(over)))
    m(prefix + "FixedTopSplitOverMin", pct(over["fa_rate"].min(), 0) if len(over) else "--")
    m(prefix + "FixedTopPACMax", pct(st[st["rule"] == "pac"]["fa_rate"].max(), 1))
    # Per-run tracking, the registered primary rule, realizes its own rate in the densest stratum.
    tr = cal[
        (cal["rule"] == "track") & (cal["alpha"] == 0.05) & (cal["dataset"] == dense["dataset"])
    ]
    tr = tr.set_index("method")
    for meth, mac in (("sit-forecast", "Forecast"), ("sit-level", "Level")):
        if meth in tr.index:
            m(prefix + "DenseTrackFA" + mac, pct(tr.loc[meth, "fa_rate"], 1))
    rows = []
    for d in sorted(p for p in root.iterdir() if (p / "meta.json").exists()):
        meta = load_json(d / "meta.json")
        c = meta["counts"]["test"]
        st = eq["per_stratum"].get(d.name, {})
        cd = cs.set_index("dataset").loc[d.name] if d.name in set(cs["dataset"]) else None
        rows.append({
            "Stratum": " / ".join(str(v).split("/")[-1] if k == "model" else str(v)
                                  for k, v in meta.get("stratum", {"name": d.name}).items()
                                  if k != "chute_id").replace("_", "\\_"),
            "Days": c["days"], "Determined": integer(c["determined"]), "Requests": integer(c["requests"]),
            "SLO (s)": num(meta["slo_s"], 1),
            "Normal": integer(cd["n_normal"]) if cd is not None else "--",
            "Max chained error (pts)": num(100 * cd["max_err"], 1) if cd is not None else "--",
            "Eligible": integer(st.get("n", 0)),
        })  # fmt: skip
    table(f"v2_{name}_strata", pd.DataFrame(rows), "l" + "r" * 7)
    ord_ = [
        "sit-level",
        "static",
        "gbt",
        "ewma",
        "zscore",
        "page-hinkley",
        "holt",
        "sit-spread",
        "cusum",
    ]
    rows = []
    for o in ord_:
        if o in pooled.index:
            r = pooled.loc[o]
            rows.append({"Detector": ZS_LABEL if o == "zscore" else o,
                         "Early recall (\\%)": pct(r["recall_other"]),
                         "SIT-forecast minus it (pts, 95\\% CI)": f"{pct(r['recall_diff'])} [{pct(r['diff_lo'])}, {pct(r['diff_hi'])}]",
                         "Only SIT-forecast / only it": f"{int(r['mcnemar_only_a'])} / {int(r['mcnemar_only_b'])}",
                         "McNemar $p$ (Holm)": pval(r["mcnemar_p_holm"])})  # fmt: skip
    table(f"v2_{name}_hp3", pd.DataFrame(rows), "lrrrr")
    sens = []
    for sub, label in (("test", "Primary"), ("test-w900", "900 s windows"), ("test-w60", "60 s windows"),
                       ("test-q0.8", "SLO quantile 0.8"), ("test-q0.95", "SLO quantile 0.95")):  # fmt: skip
        e = load_json(PROD / name / sub / "equivalence.json")
        if not e:
            continue
        p = e["pooled"]
        if not p.get("n"):
            continue
        # The coding agent's registered rule needs the hour-cluster bound below the margin too.
        shown = p.get("equivalence_shown_cp_and_hour_clusters", p["equivalence_shown"])
        row = {"Run": label, "Eligible": integer(p["n"]),
               "Only F / only L": f"{p['only_forecast']} / {p['only_level']}",
               "McNemar $p$": pval(p["mcnemar_p"]),
               "Recall F / L (\\%)": f"{pct(p['recall_forecast'])} / {pct(p['recall_level'])}",
               "Bound (pts)": pct(p["upper95_p_only_forecast"]) + (" (shown)" if shown else "")}  # fmt: skip
        tag = {"test": "Primary", "test-w900": "WNineHundred", "test-w60": "WSixty",
               "test-q0.8": "QEight", "test-q0.95": "QNinetyFive"}[sub]  # fmt: skip
        m(f"{prefix}Sens{tag}Upper", pct(p["upper95_p_only_forecast"]))
        m(f"{prefix}Sens{tag}OnlyForecast", integer(p["only_forecast"]))
        m(f"{prefix}Sens{tag}OnlyLevel", integer(p["only_level"]))
        m(f"{prefix}Sens{tag}Shown", "shown" if shown else "not shown")
        if name == "ghcp":
            hb = p.get("upper95_design_effect_utc_hour")
            row["Hour clusters (pts)"] = pct(hb) if hb is not None else "--"
            a = e["per_stratum"].get("ghcp-Model-A", {})
            row["Model A: F / L (eligible)"] = (
                f"{a['only_forecast']} / {a['only_level']} ({integer(a['n'])})"
                if a.get("n")
                else "--"
            )
        sens.append(row)
    table(f"v2_{name}_sensitivity", pd.DataFrame(sens), "lrrrrr" + ("rr" if name == "ghcp" else ""))


def robustness(name: str, prefix: str) -> None:
    """Dependence checks and the chained-tracking comparison (post hoc for FreeInference and
    BurstGPT; the hour-cluster condition is registered for the coding-agent trace)."""
    root = PROD / name / "test"
    r = load_json(root / "robustness.json")
    eq = load_json(root / "equivalence.json")
    if not r or not eq:
        return
    for key, mac in (("cluster_calendar_day", "Day"), ("cluster_stratum_day", "RunDay"),
                     ("cluster_utc_hour", "Hour")):  # fmt: skip
        c = r.get(key)
        if not c:
            continue
        m(prefix + "Deff" + mac, pct(c["design_effect_upper95"]))
        m(prefix + "Boot" + mac, pct(c["bootstrap_upper95"]))
        m(prefix + "Icc" + mac, num(c["icc"], 2))
        m(prefix + "DesignEffect" + mac, num(c["design_effect"], 2))
        m(prefix + "Clusters" + mac, integer(c["clusters"]))
        m(prefix + "MaxCluster" + mac, integer(c["largest_cluster_only_forecast"]))
    f = r.get("fragility")
    if f:
        m(prefix + "OneMore", pct(f["upper95_with_one_more_only_forecast"]))
    ch = r.get("chained_tracking") or {}
    if ch.get("n"):
        m(prefix + "ChainOnlyForecast", integer(ch["only_forecast"]))
        m(prefix + "ChainOnlyLevel", integer(ch["only_level"]))
        m(prefix + "ChainRecallForecast", pct(ch["recall_forecast"]))
        m(prefix + "ChainRecallLevel", pct(ch["recall_level"]))
        m(prefix + "ChainUpper", pct(ch["upper95_p_only_forecast"]))
        m(prefix + "ChainP", pval(ch["mcnemar_p"]))
    p = eq["pooled"]
    if p.get("n"):
        m(prefix + "EqP", pval(p["equivalence_p"]))
        if "equivalence_shown_cp_and_hour_clusters" in p:
            m(prefix + "EquivalenceDependence",
              "shown" if p["equivalence_shown_cp_and_hour_clusters"] else "not shown")  # fmt: skip
    per = {k: v for k, v in eq["per_stratum"].items() if v.get("n")}
    if per:
        dense = max(per, key=lambda k: per[k]["n"])
        m(prefix + "DenseEligible", integer(per[dense]["n"]))
        m(prefix + "DenseEqP", pval(per[dense]["equivalence_p"]))
        m(prefix + "DenseEqHolmP", pval(per[dense]["equivalence_p_holm_strata"]))
        m(prefix + "DenseUpper", pct(per[dense]["upper95_p_only_forecast"]))


def gbt_seed_range(name: str, prefix: str) -> None:
    """GBT's ten seeds against SIT-forecast (seed 0 is the registered one)."""
    p = PROD / name / "test" / "gbt_seeds.csv"
    if not p.exists():
        return
    g = pd.read_csv(p)
    m(prefix + "GbtRecallMin", pct(g["recall_gbt"].min()))
    m(prefix + "GbtRecallMax", pct(g["recall_gbt"].max()))
    m(prefix + "GbtPMin", pval(g["mcnemar_p"].min()))
    m(prefix + "GbtSeedsDistinct", integer(g["recall_gbt"].nunique()))
    m(prefix + "GbtSeedsSig", integer((g["mcnemar_p"] < 0.05).sum()))
    beat = (g["mcnemar_p"] < 0.05) & (g["only_gbt"] > g["only_forecast"])
    m(prefix + "GbtSeedsBeat", integer(int(beat.sum())))


def guarantee() -> None:
    """The exploratory practical-value study (experiments/production/guarantee.py)."""
    s = load_json(PROD / "guarantee" / "summary.json")
    chk = load_json(PROD / "guarantee" / "replay_check.json")
    if not s:
        return
    m("GUKFive", integer(s["normal_windows_for"]["5pts"]))
    m("GUKTwo", integer(s["normal_windows_for"]["2pts"]))
    if chk:
        exact = all(
            v["alarms_equal"] and v["thresholds_equal"] for c in chk.values() for v in c.values()
        )
        m("GUReplayStrata", integer(len(chk)))
        m("GUReplayExact", "exactly" if exact else "not exactly")
        m(
            "GUCheckpointRestores",
            integer(sum(c["checkpoint-every-6h"]["restores"] for c in chk.values())),
        )
    d = s["strata"].get("fi-deepseek-v4-flash-A")
    if d:
        m("GUDenseK", integer(d["K"]))
        m("GUDensePerDay", integer(d["normal_per_day"]))
        m("GUDenseErr", num(100 * d["abs_error"], 2))
        m("GUDenseBound", num(100 * d["bound"], 1))
        m("GUDenseBoundData", num(100 * d["bound_data"], 1))
        m("GUDaysFive", num(d["days_to_5pts"], 1))
        m("GUDaysTwo", num(d["days_to_2pts"], 0))
        m("GUDailyLo", pct(d["daily_fa_p10"], 1))
        m("GUDailyMed", pct(d["daily_fa_p50"], 1))
        m("GUDailyHi", pct(d["daily_fa_p90"], 1))
        m("GUDailyMax", pct(d["daily_fa_max"], 1))
        m("GUDailyOverTwoAlpha", pct(d["daily_share_over_2alpha"], 0))
        m("GUDailyBoundMin", pct(d["daily_bound_min"], 0))
        i = d["init"]
        m("GUTopHours", num(i["top"]["hours_to_rejoin"], 0))
        m("GUTopUpdates", integer(i["top"]["updates_to_rejoin"]))
        m("GUTopFAWeek", pct(i["top"]["fa_first_week"], 1))
        m("GUBottomHours", num(i["bottom"]["hours_to_rejoin"], 1))
        m("GUBottomFAWeek", pct(i["bottom"]["fa_first_week"], 1))
        m("GUCalFAWeek", pct(i["calibrated"]["fa_first_week"], 1))
        r = d["restarts"]
        m("GUChainFA", pct(r["chained"]["fa"], 2))
        m("GUChainRecall", pct(r["chained"]["recall"], 1))
        m("GUWeeklyFA", pct(r["cold-weekly"]["fa"], 1))
        m("GUDailyFA", pct(r["cold-daily"]["fa"], 1))
        m("GUDailyRestartBound", pct(r["cold-daily"]["bound"], 0))
        for x in d["delays"]:
            if x["label_loss"] == 0 and round(x["delay_h"]) == 24:
                m("GUDayDelayFA", pct(x["fa"], 1))
                m("GUDayDelayRecall", pct(x["recall"], 1))
            if x["label_loss"] == 0.7:
                m("GULossFA", pct(x["fa"], 1))
    rows = []
    for tag, v in s["strata"].items():
        rows.append({"Stratum": tag.split("-", 1)[1], "Normal $K$": integer(v["K"]),
                     "Error (pts)": num(100 * v["abs_error"], 2),
                     "Bound, Thm 1 (pts)": num(100 * v["bound"], 1),
                     "Bound, implemented start": num(100 * v["bound_data"], 1),
                     "Days to $\\pm$5 pts": num(v["days_to_5pts"], 1),
                     "Daily FA, 10th--90th pct (\\%)": f"{pct(v['daily_fa_p10'], 1)}--{pct(v['daily_fa_p90'], 1)}"
                     if v["daily_days"] else "--"})  # fmt: skip
    table("v2_guarantee", pd.DataFrame(rows), "lrrrrrr")


def table(name: str, df: pd.DataFrame, cols: str) -> None:
    lines = [
        f"\\begin{{tabular}}{{{cols}}}",
        "\\toprule",
        " & ".join(df.columns) + " \\\\",
        "\\midrule",
    ]
    for _, r in df.iterrows():
        lines.append(" & ".join(str(v) for v in r.to_numpy()) + " \\\\")
    lines += ["\\bottomrule", "\\end{tabular}"]
    (GEN / f"{name}.tex").write_text("\n".join(lines) + "\n")


def gentd26() -> None:
    s = load_json(PROD / "gentd26" / "summary.json")
    if not s:
        return
    sh = s["shape"]
    m("GTLoadRatio", num(sh["load"]["p95_over_p50"], 1))
    m("GTInferenceRatio", num(sh["inference"]["p95_over_p50"], 1))
    m("GTEtwoeRatio", num(sh["e2e"]["p95_over_p50"], 1))
    m("GTLoadSpread", num(sh["load"]["spread_over_p50"], 2))
    m("GTInferenceSpread", num(sh["inference"]["spread_over_p50"], 2))
    m("GTWindows", integer(s["windows"]))
    m("GTSLO", num(s["slo_s"], 1))
    ev = pd.read_csv(PROD / "gentd26" / "event_study.csv").set_index("signal")
    m("GTOnsets", integer(ev["onsets"].iloc[0]))
    for sig, mac in (("e2e_p95", "GTPBefore"), ("e2e_spread", "GTSpreadBefore"), ("gpu_mem", "GTGpuMemBefore"),
                     ("queue_rt_p95", "GTQueueBefore")):  # fmt: skip
        m(mac, integer(ev.loc[sig, "exceeded_before_onset"]))


def theory() -> None:
    s = RES / "theory" / "mixture_summary.csv"
    if not s.exists():
        return
    df = pd.read_csv(s).set_index("scenario")
    m("THBodySpreadT", num(df.loc["body_with_slow_tail", "t_spread_up_25pct"], 3))
    m("THBodyPT", num(df.loc["body_with_slow_tail", "t_p95_up_25pct"], 3))
    fc = pd.read_csv(RES / "theory" / "mixture_first_crossing.csv")
    b = fc[fc["scenario"] == "body_with_slow_tail"].set_index("n")
    m("THSpreadFirstFifty", pct(b.loc[50, "spread_first"], 0))
    m("THPFirstFifty", pct(b.loc[50, "p95_first"], 0))
    m("THSpreadFirstThousand", pct(b.loc[1000, "spread_first"], 0))
    rows = []
    names = {"body_with_slow_tail": "Body stretch, slow class holds the top 8\\%",
             "body_only": "Body stretch, no slow class", "tail_growth": "Slow share 1\\% to 10\\%"}  # fmt: skip
    for sc, label in names.items():
        g = fc[fc["scenario"] == sc].set_index("n")
        rows.append({"Stress": label,
                     "Spread +25\\% at $t$": num(df.loc[sc, "t_spread_up_25pct"], 3),
                     "p95 +25\\% at $t$": num(df.loc[sc, "t_p95_up_25pct"], 3),
                     "Spread first (n = 50 / 200 / 1000)": " / ".join(pct(g.loc[n, "spread_first"], 0) for n in (50, 200, 1000)),
                     "p95 first": " / ".join(pct(g.loc[n, "p95_first"], 0) for n in (50, 200, 1000))})  # fmt: skip
    table("v2_mixture", pd.DataFrame(rows), "lrrrr")


def campaign_b() -> None:
    root = RES / "testbed-b"
    meta = load_json(root / "meta.json")
    if not meta:
        return
    m("TBBSLO", num(meta["slo_conv_s"], 2))
    eq = load_json(root / "equivalence.json")
    if eq:
        eq_macros("TBB", eq["pooled"])
        f = eq["first_episode_per_run"]
        m("TBBFirstN", integer(f["n"]))
        m("TBBFirstUpper", pct(f["upper95_p_only_forecast"]))
    cal = root / "calibration.csv"
    if cal.exists():
        cs = calib_summary(pd.read_csv(cal))
        m("TBBChainMaxErr", num(100 * cs["max_err"].max(), 1))
        m("TBBChainNormal", integer(cs["n_normal"].max()))
        # what Theorem 1 allows on this many normal windows, for comparison with the realized error
        m("TBBChainThmBound", num(100 * HP1_CONSTANT / cs["n_normal"].max(), 1))
    h4 = load_json(root / "hb4.json")
    if h4:
        a = h4["all"]
        m("TBBInjections", integer(a["injections"]))
        m("TBBSpreadFirst", integer(a["spread_first"]))
        m("TBBPFirst", integer(a["p95_first"]))
        m("TBBSameWindow", integer(a["same_window"]))
        m("TBBNeither", integer(a["neither"]))
        m("TBBSignP", pval(a["sign_test_p"]) if a["sign_test_p"] == a["sign_test_p"] else "--")
        s = h4.get("ramp_30_60") or {}
        if s:
            m("TBBSlowInjections", integer(s["injections"]))
            m("TBBSlowSpreadFirst", integer(s["spread_first"]))
            m("TBBSlowPFirst", integer(s["p95_first"]))
            sp = s["sign_test_p"]
            m("TBBSlowSignP", pval(sp) if sp == sp else "--")
    h5 = load_json(root / "hb5.json")
    if h5:
        m("TBBSketchDiff", num(100 * h5["share"], 2))
        m("TBBSketchWindows", integer(h5["windows"]))
    # HB3 against the two simplest detectors (paired.csv), and the dependence and chained checks
    # beside HB2 (robustness.json; the run-cluster design effect is not registered).
    p = root / "paired.csv"
    if p.exists():
        pr = pd.read_csv(p).set_index("other")
        hp = hb3_holm(pr)
        for other, mac in (("static", "Static"), ("sit-spread", "Spread"), ("gbt", "Gbt")):
            if other in pr.index:
                m("TBB" + mac + "Recall", pct(pr.loc[other, "recall_other"]))
                m("TBB" + mac + "OnlyF", integer(pr.loc[other, "mcnemar_only_a"]))
                m("TBB" + mac + "OnlyOther", integer(pr.loc[other, "mcnemar_only_b"]))
                m("TBB" + mac + "HolmP", pval(hp.loc[other]))
                m("TBB" + mac + "HolmNineP", pval(pr.loc[other, "mcnemar_p_holm"]))
    rob = load_json(root / "robustness.json") or {}
    ch = rob.get("chained_tracking") or {}
    if ch.get("n"):
        m("TBBChainOnlyForecast", integer(ch["only_forecast"]))
        m("TBBChainOnlyLevel", integer(ch["only_level"]))
        m("TBBChainP", pval(ch["mcnemar_p"]))
    rd = rob.get("cluster_stratum_day") or {}
    if rd:
        m("TBBBootRun", pct(rd["bootstrap_upper95"]))


def bench() -> None:
    p = RES / "bench" / "window_update.csv"
    if not p.exists():
        return
    wu = pd.read_csv(p)
    m("BenchUpdatePfifty", num(wu["p50_us"].median(), 0))
    m("BenchUpdatePninetynine", num(wu["p99_us"].median(), 0))
    m("BenchUpdateMax", num(wu["max_us"].max(), 0))
    ms = pd.read_csv(RES / "bench" / "many_streams.csv")
    big = ms.sort_values("streams").iloc[-1]
    m("BenchStreams", integer(big["streams"]))
    m("BenchStreamKiB", num(big["rss_added_kib_per_stream"], 1))
    m("BenchRoundMs", num(big["round_ms_median"], 0))
    sk = RES / "bench" / "sketch_agreement.csv"
    if sk.exists():
        s = pd.read_csv(sk).set_index("method")
        m("BenchSketchDiffMax", num(100 * s["share"].max(), 2))


def rules_table() -> None:
    """False-alarm range over detectors at alpha 0.05, per calibration rule and stratum."""
    frames = []
    for name, root in (("FreeInference", PROD / "freeinference" / "test"),
                       ("BurstGPT", PROD / "burstgpt" / "test"),
                       ("Coding agent", PROD / "ghcp" / "test"),
                       ("Campaign B", RES / "testbed-b")):  # fmt: skip
        p = root / "calibration.csv"
        if p.exists():
            frames.append(pd.read_csv(p).assign(source=name))
    if not frames:
        return
    cal = pd.concat(frames, ignore_index=True)
    cal = cal[cal["alpha"] == 0.05]
    order = ["native", "split", "pac", "track", "track-chain"]
    rows = []
    for (src, ds), g in cal.groupby(["source", "dataset"], sort=False):
        row = {
            "Source": src,
            "Stratum": str(ds).split("-", 1)[-1],
            "Normal": integer(g["n_normal"].max()),
        }
        for rule in order:
            x = g[g["rule"] == rule]["fa_rate"]
            row[rule] = f"{pct(x.min(), 1)}--{pct(x.max(), 1)}" if len(x) else "--"
        rows.append(row)
    table("v2_rules", pd.DataFrame(rows), "llr" + "r" * len(order))


def hb3_holm(pr: pd.DataFrame) -> pd.Series:
    """Campaign B's HB3 is registered over 'the eight other detectors' (PROTOCOL_B section 2):
    SIT-level is HB2's comparison, tested without correction. campaign_b.py wrote Holm over all
    nine into paired.csv (deviation C3); this recomputes it over the registered eight from the
    same uncorrected p-values. Indexed by detector; SIT-level carries its uncorrected p."""
    from experiments.stats import holm

    eight = [o for o in pr.index if o != "sit-level"]
    out = pd.Series(holm(pr.loc[eight, "mcnemar_p"].tolist()), index=eight, dtype=float)
    if "sit-level" in pr.index:
        out.loc["sit-level"] = float(pr.loc["sit-level", "mcnemar_p"])
    return out


def campaign_b_tables() -> None:
    root = RES / "testbed-b"
    p = root / "paired.csv"
    if p.exists():
        pooled = pd.read_csv(p).set_index("other")
        hp = hb3_holm(pooled)
        rows = []
        for o in pooled.index:
            r = pooled.loc[o]
            label = ("sit-level (HB2, uncorrected)" if o == "sit-level"
                     else ZS_LABEL if o == "zscore" else o)  # fmt: skip
            rows.append({"Detector": label, "Early recall (\\%)": pct(r["recall_other"]),
                         "SIT-forecast minus it (pts, 95\\% CI)": f"{pct(r['recall_diff'])} [{pct(r['diff_lo'])}, {pct(r['diff_hi'])}]",
                         "Only SIT-forecast / only it": f"{int(r['mcnemar_only_a'])} / {int(r['mcnemar_only_b'])}",
                         "McNemar $p$ (Holm over 8)": pval(hp.loc[o])})  # fmt: skip
        table("v2_tbb_hp3", pd.DataFrame(rows), "lrrrr")
    h4 = load_json(root / "hb4.json")
    if h4:
        rows = []
        for key, label in (
            ("all", "All"),
            ("ramp_0_15", "Ramp 0--15 s"),
            ("ramp_30_60", "Ramp 30--60 s"),
        ):
            a = h4[key]
            sp = a["sign_test_p"]
            rows.append({"Disturbances": label, "Used": integer(a["injections"]),
                         "Spread first": integer(a["spread_first"]), "p95 first": integer(a["p95_first"]),
                         "Same window": integer(a["same_window"]), "Neither": integer(a["neither"]),
                         "Sign test $p$": pval(sp) if sp == sp else "--"})  # fmt: skip
        table("v2_tbb_hb4", pd.DataFrame(rows), "lrrrrrr")


def campaign_b_sensitivity() -> None:
    """Campaign B's registered SLO sensitivity analyses (PROTOCOL_B section 5; reported, never
    primary): HB2 at the 80th and 95th percentiles of TRAIN-window p95 and at three times the
    median p95 of quiet TRAIN windows, beside the primary; and the primary SLO's ratio to that
    quiet median, which the protocol reports as its operational meaning."""
    from experiments.production import analyze as an

    base = load_json(RES / "testbed-b" / "meta.json")
    q3 = load_json(RES / "testbed-b-quiet3" / "meta.json")
    if base and q3:
        quiet = float(q3["slo_conv_s"]) / 3.0
        m("TBBQuietMedian", num(quiet, 2))
        m("TBBSLORatio", num(float(base["slo_conv_s"]) / quiet, 1))
    rows = []
    for sub, label, mac in (("testbed-b", "Primary (quantile 0.9)", ""),
                            ("testbed-b-slo80", "SLO quantile 0.8", "QEight"),
                            ("testbed-b-slo95", "SLO quantile 0.95", "QNinetyFive"),
                            ("testbed-b-quiet3", "3 $\\times$ quiet median", "Quiet")):  # fmt: skip
        root = RES / sub
        meta = load_json(root / "meta.json")
        if (root / "not_evaluable.json").exists():
            rows.append({"Run": label, "SLO (s)": "--", "Eligible": "--", "Only F / only L": "--",
                         "McNemar $p$": "--", "Recall F / L (\\%)": "--",
                         "Bound (pts)": "not evaluable"})  # fmt: skip
            continue
        if not meta or not (root / "episodes.csv").exists():
            continue
        eq = an.equivalence(an._primary(pd.read_csv(root / "episodes.csv")))
        if not eq.get("n"):
            continue
        if mac:
            eq_macros("TBB" + mac, eq)
        rows.append({"Run": label, "SLO (s)": num(meta["slo_conv_s"], 2), "Eligible": integer(eq["n"]),
                     "Only F / only L": f"{eq['only_forecast']} / {eq['only_level']}",
                     "McNemar $p$": pval(eq["mcnemar_p"]),
                     "Recall F / L (\\%)": f"{pct(eq['recall_forecast'])} / {pct(eq['recall_level'])}",
                     "Bound (pts)": pct(eq["upper95_p_only_forecast"]) + (" (shown)" if eq["equivalence_shown"] else "")})  # fmt: skip
    if rows:
        table("v2_tbb_sens", pd.DataFrame(rows), "lrrrrrr")


def reliability_table() -> None:
    p = RES / "reliability" / "summary.csv"
    if not p.exists():
        return
    s = pd.read_csv(p).set_index("scenario")
    labels = {"baseline": "No fault", "surge": "Rate x3 for 10 min", "missing": "30\\% of windows empty",
              "late": "Requests up to 30 s late", "skew": "Half the clocks 7 s ahead",
              "timeouts": "Latency censored at 2T", "restart-checkpoint": "Restart every 30 min, checkpoint",
              "restart-cold": "Restart every 30 min, cold", "storm": "Scores above range, 20 min",
              "quiet": "Scores below range, 1 h"}  # fmt: skip
    rows = []
    for k, lab in labels.items():
        if k not in s.index:
            continue
        r = s.loc[k]

        def g(c: str, d: int = 1, scale: float = 100.0, r: pd.Series = r) -> str:
            v = r.get(c, float("nan"))
            return "--" if v != v else num(scale * float(v), d)

        extra = {"missing": f"{g('windows_lost', 0)}\\% lost", "late": f"{g('requests_dropped_late', 2)}\\% dropped",
                 "timeouts": f"{g('censored_share', 2)}\\% censored",
                 "storm": f"longest run {g('longest_alarm_run', 0, 1)} (bound {g('prop6_bound', 0, 1)})",
                 "quiet": f"FA after {g('fa_rate_after', 1)}\\%"}.get(k, "")  # fmt: skip
        rows.append({"Fault": lab, "FA rate (\\%)": g("fa_rate"), "Early recall (\\%)": g("early_recall"),
                     "Fault measure": extra})  # fmt: skip
    table("v2_reliability", pd.DataFrame(rows), "lrrl")


def bench_table() -> None:
    p = RES / "bench" / "window_update.csv"
    if not p.exists():
        return
    rows = []
    for name, f in (("Detector update", "window_update.csv"), ("Request insert", "ingestion.csv")):
        d = pd.read_csv(RES / "bench" / f)
        rows.append({"Operation": name, "Repeats": integer(len(d)),
                     "p50 (\\textmu s)": num(d["p50_us"].median(), 1), "p95": num(d["p95_us"].median(), 1),
                     "p99": num(d["p99_us"].median(), 1), "p99.9": num(d["p99.9_us"].median(), 1),
                     "max": num(d["max_us"].max(), 0)})  # fmt: skip
    table("v2_bench", pd.DataFrame(rows), "lrrrrrr")


def hp2_table() -> None:
    """The primary comparison on every source, one row each, and per model on the coding agent:
    the main text's summary of HP2 (the per-source tables are in the appendix)."""
    rows: list[dict[str, str]] = []
    detail: list[dict[str, str]] = []

    gs = load_json(REM / "review_gh_stratified.json")

    def fa(cal: pd.DataFrame | None, ds: str | None) -> str:
        """Realized false-alarm rates of SIT-forecast / SIT-level, per-run tracking at 5%."""
        if cal is None:
            return "--"
        c = cal[(cal["rule"] == "track") & np.isclose(cal["alpha"], 0.05) & (cal["seed"] == 0)]
        if ds is not None:
            c = c[c["dataset"] == ds]
        out = []
        for meth in ("sit-forecast", "sit-level"):
            g = c[c["method"] == meth]
            n = g["n_normal"].sum()
            out.append(pct((g["fa_rate"] * g["n_normal"]).sum() / n) if n else "--")
        return " / ".join(out)

    def row(label: str, eq: dict[str, Any], rob: dict[str, Any] | None, ch: dict[str, Any] | None,
            fa_text: str, holm: float | None = None, chained_post_hoc: bool = False,
            clusters: str | None = None) -> None:  # fmt: skip
        if not eq or not eq.get("n"):
            return
        sd = (rob or {}).get("cluster_stratum_day") or {}
        p = pval(eq["mcnemar_p"]) + (f" ({pval(holm)})" if holm is not None else "")
        if clusters is None:
            clusters = (
                f"{pct(sd['design_effect_upper95'])} / {pct(sd['bootstrap_upper95'])}"
                if sd
                else "--"
            )
        chained = f"{ch['only_forecast']} / {ch['only_level']}" if ch and ch.get("n") else "--"
        if chained != "--" and chained_post_hoc:
            chained += "$^\\ast$"
        rows.append({
            "Source": label, "Eligible": integer(eq["n"]),
            "Only F / only L": f"{eq['only_forecast']} / {eq['only_level']}",
            "Early recall F / L (\\%)": f"{pct(eq['recall_forecast'])} / {pct(eq['recall_level'])}",
            "McNemar $p$": p, "Bound (pts)": pct(eq["upper95_p_only_forecast"]),
            "Clustered, Kish / bootstrap (pts)": clusters,
        })  # fmt: skip
        detail.append({
            "Source": label, "Eligible": integer(eq["n"]),
            "Both / only F / only L": f"{eq['both']} / {eq['only_forecast']} / {eq['only_level']}",
            "False alarms F / L (\\%)": fa_text,
            "Chained F / L": chained,
        })  # fmt: skip

    for label, root in (("Testbed, Campaign B (TTFT, 15 s)", RES / "testbed-b"),
                        ("FreeInference (TTFT, 300 s)", PROD / "freeinference" / "test"),
                        ("BurstGPT (end to end, 300 s)", PROD / "burstgpt" / "test"),
                        ("Coding agent (end to end, 15 s)", PROD / "ghcp" / "test"),
                        ("One-year trace (TTFT, 300 s)", PROD / "chutes" / "test")):  # fmt: skip
        eq, rob = load_json(root / "equivalence.json"), load_json(root / "robustness.json")
        if not eq:
            continue
        cal_p = root / "calibration.csv"
        cal = pd.read_csv(cal_p) if cal_p.exists() else None
        ghcp = root.parent.name == "ghcp"
        # The coding agent's run clusters are model-days, whose design effect mostly measures the
        # fixed difference between its two models (statistics review B6): report the day
        # bootstrap stratified by model instead.
        clusters = (f"-- / {pct(gs['bootstrap_upper95_stratified_by_model'])}$^\\S$"
                    if ghcp and gs else None)  # fmt: skip
        row(label, eq["pooled"], rob, (rob or {}).get("chained_tracking"), fa(cal, None),
            chained_post_hoc=not ghcp, clusters=clusters)  # fmt: skip
        if ghcp:
            per_ch = (rob or {}).get("chained_tracking_per_stratum", {})
            for ds, v in sorted(eq["per_stratum"].items()):
                row("\\quad " + ds.split("-", 1)[1].replace("-", " "), v, None, per_ch.get(ds),
                    fa(cal, ds), v.get("mcnemar_p_holm_strata"))  # fmt: skip
    if rows:
        table("v2_hp2", pd.DataFrame(rows), "lrrrrrr")
        table("v2_hp2_detail", pd.DataFrame(detail), "lrrrr")


def chutes_p4() -> None:
    """Study P4, the one-year serving trace: traffic, SLOs, the registration record and the
    registered day-level analysis (HP4-3)."""
    base = PROD / "chutes"
    dev = load_json(base / "dev.json")
    if dev:
        st = dev["strata"].values()
        med = [s["w300"]["requests_per_window_median"] for s in st]
        slo = [s["w300"]["slo_s"] for s in st]
        m("CUDevWindowMedMin", integer(min(med)))
        m("CUDevWindowMedMax", integer(max(med)))
        miss = [s["w300"]["without_ttft"] / s["w300"]["requests"] for s in st]
        m("CUDevMissMin", pct(min(miss), 0))
        m("CUDevMissMax", pct(max(miss), 0))
        m("CUSLOMin", num(min(slo), 1))
        m("CUSLOMax", num(max(slo), 0))
        m("CUStrata", integer(len(med)))
    rec = base / "TEST_READ.txt"
    if rec.exists():
        t = pd.Timestamp(rec.read_text().split("TEST read: ")[1].split(" at ")[0])
        m("CUTestReadTimeUTC", t.tz_convert("UTC").strftime("%H:%M:%S"))
    root = base / "test"
    calp = root / "calibration.csv"
    if calp.exists():
        cs = calib_summary(pd.read_csv(calp))
        m("CUChainMaxErr", num(100 * cs["max_err"].max(), 1))
        k_star = math.ceil(
            HP1_CONSTANT / 0.03
        )  # where Theorem 1 alone implies HP1 (see hp1_overall)
        m("CUHPOneImplied", integer(int((cs["n_normal"] >= k_star).sum())))
        m("CUHPOneTestedNormal", integer(int(cs.loc[cs["n_normal"] < k_star, "n_normal"].max()))
          if (cs["n_normal"] < k_star).any() else "--")  # fmt: skip
    summ = load_json(root / "summary.json")
    if summ:
        c = [v["counts"]["test"] for v in summ["strata"].values() if "counts" in v]
        m("CUTestRequests", num(sum(x["requests"] for x in c) / 1e6, 1))
        m("CUTestWindows", integer(sum(x["determined"] for x in c)))
    eq = load_json(root / "equivalence.json")
    if eq:
        f = eq["first_episode_per_day"]
        m("CUFirstOnlyForecast", integer(f["only_forecast"]))
        m("CUFirstOnlyLevel", integer(f["only_level"]))
        per = eq["per_stratum"]
        # the stratum with the largest discordance in either direction (secondary, Holm)
        top = max(per, key=lambda k: abs(per[k]["only_forecast"] - per[k]["only_level"]))
        m(
            "CUTopStratum",
            top.replace("cu-", "").replace("-tee", "").replace("qwen3-235b-2507", "Qwen3-235B"),
        )
        m("CUTopOnlyForecast", integer(per[top]["only_forecast"]))
        m("CUTopOnlyLevel", integer(per[top]["only_level"]))
        m("CUTopP", pval(per[top]["mcnemar_p"]))
        m("CUTopHolmP", pval(per[top]["mcnemar_p_holm_strata"]))
        busy = per["cu-deepseek-v3-0324-tee"]  # the most requests per window (dev.json)
        m("CUBusyEligible", integer(busy["n"]))
        m("CUBusyOnlyForecast", integer(busy["only_forecast"]))
        m("CUBusyOnlyLevel", integer(busy["only_level"]))
        m("CUBusyP", pval(busy["mcnemar_p"]))
        m("CUBusyUpper", pct(busy["upper95_p_only_forecast"]))
    pr = root / "paired.csv"
    if pr.exists():
        pp = pd.read_csv(pr)
        pp = pp[pp["scope"] == "pooled"].set_index("other")
        for o, mac in (("sit-spread", "Spread"), ("page-hinkley", "PH"), ("gbt", "Gbt")):
            m(f"CU{mac}RecallOther", pct(pp.loc[o, "recall_other"]))
            m(f"CU{mac}HolmP", pval(pp.loc[o, "mcnemar_p_holm"]))
    au = root / "auroc.csv"
    if au.exists():
        a = pd.read_csv(au).pivot(index="dataset", columns="method", values="auroc")
        m("CUAurocMin", num(a[["sit-forecast", "sit-level"]].min().min(), 2))
        m("CUAurocMax", num(a[["sit-forecast", "sit-level"]].max().max(), 2))
        m("CUAurocDiffMax", num((a["sit-forecast"] - a["sit-level"]).abs().max(), 3))
    if calp.exists():
        c = pd.read_csv(calp)
        c = c[(c["rule"] == "track") & np.isclose(c["alpha"], 0.05) & (c["seed"] == 0)]
        c = c[c["method"].isin(["sit-forecast", "sit-level"])]
        m("CUTrackFAMin", pct(c["fa_rate"].min(), 1))
        m("CUTrackFAMax", pct(c["fa_rate"].max(), 1))
    mf = load_json(REM / "matched_fa.json")
    if mf and "One-year trace" in mf:
        for kind, mac in (("matched_mean", "Mean"), ("matched_nominal", "Nominal")):
            k = mf["One-year trace"][kind]
            m(f"CUMatched{mac}OnlyForecast", integer(k["only_forecast"]))
            m(f"CUMatched{mac}OnlyLevel", integer(k["only_level"]))
    for sub, tag in (
        ("test-w60", "WSixty"),
        ("test-q0.8", "QEight"),
        ("test-q0.95", "QNinetyFive"),
    ):
        d2 = load_json(base / sub / "day_level.json")
        if d2:
            m(f"CUDaySens{tag}Upper", pct(d2["primary"]["theta_upper95"]))
            m(
                f"CUDaySens{tag}Shown",
                "concluded"
                if d2["primary"]["no_meaningful_gain_on_a_new_day"]
                else "not concluded",
            )
    ph = load_json(root / "posthoc.json")
    if ph:
        ws = {k: v for k, v in ph["window_sizes"].items() if k.startswith("cu-")}
        meds = [v["median_requests_per_window"] for v in ws.values()]
        m("CUWindowMedMin", integer(min(meds)))
        m("CUWindowMedMax", integer(max(meds)))
        m("CUBusyWindowMed", integer(ws["cu-deepseek-v3-0324-tee"]["median_requests_per_window"]))
        m(
            "CUWindowsOverThousand",
            integer(sum(v["share_windows_at_least_1000"] > 0.5 for v in ws.values())),
        )
        bp = ph["window_sizes"]["busiest_pre_onset"]
        m("CUBusyPreOnsetMed", integer(bp["median"]))
        m("CUBusyPreOnsetShareK", pct(bp["share_at_least_1000"], 0))
        mt = ph["missing_ttft"]
        sh = mt["share_by_split"]
        m("CUMissBusyTest", pct(sh["cu-deepseek-v3-0324-tee"]["test"], 0))
        m("CUMissBusyTrain", pct(sh["cu-deepseek-v3-0324-tee"]["train"], 0))
        m("CUMissVTwoTest", pct(sh["cu-deepseek-v3.2-tee"]["test"], 0))
        m("CUMissGptTest", pct(sh["cu-gpt-oss-120b-tee"]["test"], 0))
        m("CUMissQwenTest", pct(sh["cu-qwen3-235b-2507-tee"]["test"], 0))
        m("CUMissDayMax", pct(max(v["max"] for v in mt["test_day_share"].values()), 0))
        for cap in (10, 20):
            r = mt[f"primary_on_days_missing_at_most_{cap}pct"]
            tag = {10: "Ten", 20: "Twenty"}[cap]
            m(f"CUMiss{tag}N", integer(r["n"]))
            m(f"CUMiss{tag}Days", integer(r["stratum_days"]))
            m(f"CUMiss{tag}OnlyForecast", integer(r["only_forecast"]))
            m(f"CUMiss{tag}OnlyLevel", integer(r["only_level"]))
            m(f"CUMiss{tag}Upper", pct(r["upper95_p_only_forecast"]))
        mb = mt["busiest_missing_vs_breach_share"]
        m("CUMissBreachRho", num(mb["spearman"], 2))
        m("CUMissBreachP", pval(mb["p"]))
        ou = ph["operator_units"]
        m("CUOpFAPerDay", num(ou["track/sit-forecast"]["false_alarm_windows_per_stream_day"], 0))
        m(
            "CUOpChainFAPerDay",
            num(ou["track-chain/sit-forecast"]["false_alarm_windows_per_stream_day"], 0),
        )
        m("CUOpPrecForecast", num(ou["track/sit-forecast"]["precision"], 2))
        m("CUOpPrecStatic", num(ou["track/static"]["precision"], 2))
        m("CUOpLeadForecast", num(ou["track/sit-forecast"]["median_lead_s_of_run_medians"] / 60, 0))
        m("CUOpLeadStatic", num(ou["track/static"]["median_lead_s_of_run_medians"] / 60, 0))
        m("CUOpChainRecallStatic", pct(ou["track-chain/static"]["early_recall"]))
        m("CUOpChainRecallForecast", pct(ou["track-chain/sit-forecast"]["early_recall"]))
        bd = ph["busiest_detectors"]
        er, fa = bd["early_recall"], bd["realized_fa"]
        for meth, tag in (
            ("sit-forecast", "F"),
            ("sit-level", "L"),
            ("sit-spread", "Spread"),
            ("static", "Static"),
        ):
            m(f"CUBusyRecall{tag}", pct(er[meth]))
            m(f"CUBusyFA{tag}", pct(fa[meth]))
        m(
            "CUBusySpreadVsLevel",
            f"{bd['spread_vs_sit-level']['only_spread']} to {bd['spread_vs_sit-level']['only_other']}",
        )
        m("CUBusySpreadVsLevelP", pval(bd["spread_vs_sit-level"]["mcnemar_p"]))
        m(
            "CUBusySpreadVsStatic",
            f"{bd['spread_vs_static']['only_spread']} to {bd['spread_vs_static']['only_other']}",
        )
        m("CUBusySpreadVsStaticP", pval(bd["spread_vs_static"]["mcnemar_p"]))
        mc = ph["matched_config"].get("cu-qwen3-235b-2507-tee")
        if mc:
            r = mc["forecast_with_level_config"]
            m("CUMcQwen", f"{r['only_forecast']} to {r['only_level']}")
            m("CUMcQwenP", pval(r["mcnemar_p"]))
        m("CUMcStrata", integer(len(ph["matched_config"])))
        eqj = load_json(root / "equivalence.json")
        big = ("cu-deepseek-v3-0324-tee", "cu-gpt-oss-120b-tee", "cu-qwen3-235b-2507-tee")
        m("CUBigEligible", integer(sum(eqj["per_stratum"][k]["n"] for k in big)))
    ck = load_json(root / "day_level_checks.json")
    if ck:
        m("CUDayFinalUpper", pct(ck["test"]["final_time"]))
        m("CUDayReverseUpper", pct(ck["test"]["reverse_order"]))
        cov = ck["coverage_at_margin"]
        ident = [
            v["running_false_exclusion"]
            for k, v in cov.items()
            if "identical" in k or "all-or-nothing" in k
        ]
        m("CUDayCoverageMax", pct(max(ident), 1))
        step = cov["quiet days, then a block of high days (heterogeneous)"]
        m("CUDayStepRunning", pct(step["running_false_exclusion"], 0))
        m("CUDayStepFinal", pct(step["final_time_false_exclusion"], 0))
        m("CUDayCoverageSettings", integer(len(cov)))
    cr = load_json(root / "crossing.json")
    if cr:
        tot = cr["total"]
        for k, tag in (("spread_earlier", "SpreadEarlier"), ("p95_earlier", "PEarlier"),
                       ("same_window", "Same"), ("spread_only", "SpreadOnly"),
                       ("p95_only", "POnly"), ("neither", "Neither")):  # fmt: skip
            m(f"CUCross{tag}", integer(tot[k]))
        m("CUCrossSignP", pval(tot["sign_p_both_crossed"]))
        m("CUCrossBoth", integer(tot["spread_earlier"] + tot["p95_earlier"]))
    c60 = load_json(root / "crossing_w60.json")
    if c60:
        tot = c60["total"]
        m("CUCrossSixtySpreadEarlier", integer(tot["spread_earlier"]))
        m("CUCrossSixtyPEarlier", integer(tot["p95_earlier"]))
        m("CUCrossSixtySame", integer(tot["same_window"]))
        m(
            "CUCrossSixtyN",
            integer(
                sum(
                    tot[k]
                    for k in (
                        "spread_earlier",
                        "p95_earlier",
                        "same_window",
                        "spread_only",
                        "p95_only",
                        "neither",
                    )
                )
            ),
        )
        m("CUCrossSixtySignP", pval(tot["sign_p_both_crossed"]))
    dl = load_json(root / "day_level.json")
    if not dl:
        return
    rows = []
    for key, pre, label in (("primary", "CUDay", "Per run (registered)"),
                            ("chained_tracking", "CUDayChain", "Chained")):  # fmt: skip
        d = dl[key]
        m(pre + "Days", integer(d["days"]))
        m(pre + "Episodes", integer(d["episodes"]))
        m(pre + "OnlyForecastDays", integer(d["days_with_only_forecast"]))
        m(pre + "ThetaHat", pct(d["theta_hat"]))
        m(pre + "DeltaHat", pct(d["delta_hat"]))
        m(pre + "Upper", pct(d["theta_upper95"]))
        m(pre + "Shown", "concluded" if d["no_meaningful_gain_on_a_new_day"] else "not concluded")
        m(pre + "AnyUpper", pct(d["upper95_day_any_only_forecast"]))
        m(pre + "PluginUpper", pct(d["theta_upper95_plugin"]))
        m(pre + "ForecastWins", integer(d["days_forecast_wins"]))
        m(pre + "LevelWins", integer(d["days_level_wins"]))
        m(pre + "SignP", pval(d["sign_test_p"]))
        rows.append({
            "Tracking": label, "Days": integer(d["days"]), "Episodes": integer(d["episodes"]),
            "Daily share F / L (\\%)":
                f"{pct(d['theta_hat'])} / {pct(d['theta_hat'] - d['delta_hat'])}",
            "Bound on $\\theta$": pct(d["theta_upper95"]) if key == "primary" else "--",
            "Days with only F": integer(d["days_with_only_forecast"]),
            "Days F / L ahead ($p$)":
                f"{d['days_forecast_wins']} / {d['days_level_wins']} ({pval(d['sign_test_p'])})",
        })  # fmt: skip
    table("v2_chutes_day", pd.DataFrame(rows), "lrrrrrr")


def matched_fa_power_tables() -> None:
    """Post-hoc design checks: the primary comparison at matched realized false-alarm rates
    (``experiments/matched_fa.py``) and how informative each source's comparison could be
    (``experiments/power_sources.py``)."""
    mf = load_json(REM / "matched_fa.json")
    if mf:
        rows = []
        for name, r in mf.items():
            if not isinstance(r, dict):
                continue

            def cell(k: dict[str, Any]) -> str:
                return (f"{k['only_forecast']} / {k['only_level']} ({pval(k['mcnemar_p'])}; "
                        f"{pct(k['upper95_p_only_forecast'])})")  # fmt: skip

            reg = r["registered"]
            fa = reg["realized_fa_forecast_by_stratum"] + reg["realized_fa_level_by_stratum"]
            rows.append({"Source": name, "Eligible": integer(reg["n"]),
                         "Registered realized rates (\\%)": f"{pct(min(fa))}--{pct(max(fa))}",
                         "Registered": cell(reg), "Matched, mean rate": cell(r["matched_mean"]),
                         "Matched, 5\\%": cell(r["matched_nominal"])})  # fmt: skip
        table("v2_matched_fa", pd.DataFrame(rows), "lrrrrr")
    pw = load_json(REM / "power_sources.json")
    if pw:
        rows = []
        for name, r in pw.items():
            if not isinstance(r, dict):
                continue
            rows.append({"Source": name, "Eligible": integer(r["n"]),
                         "Only-L share (\\%)": pct(r["q_only_level"]),
                         "Most only-F episodes that still exclude 10 pts":
                             str(r["k_max"]) if r["k_max"] >= 0 else "none",
                         "P(exclude $|$ no gain)": num(r["p_conclude_no_gain"], 2),
                         "Gain detectable with 80\\% power (pts)":
                             pct(r["mde80"], 0) if r["mde80"] is not None else "$>$50"})  # fmt: skip
        table("v2_power", pd.DataFrame(rows), "lrrrrr")


def ghcp_models() -> None:
    """Per-model numbers of the coding-agent TEST run (registered per-stratum analyses, and
    descriptions of each model's TEST regime)."""
    root = PROD / "ghcp" / "test"
    eq = load_json(root / "equivalence.json")
    if not eq:
        return
    paired = pd.read_csv(root / "paired.csv")
    cal = pd.read_csv(root / "calibration.csv")
    convert = load_json(PROD / "ghcp" / "convert_all.json")
    days = PROD / "ghcp" / "days.csv"
    dd = pd.read_csv(days) if days.exists() else None
    per_chain = (load_json(root / "robustness.json") or {}).get("chained_tracking_per_stratum", {})
    weekend_eligible = 0
    for ds, v in sorted(eq["per_stratum"].items()):
        tag = ds.split("-")[-1]  # "A" or "B"
        p = f"GH{tag}"
        chs = per_chain.get(ds) or {}
        if chs.get("n"):  # HP2 under chained tracking, registered beside the primary (P3 section 4)
            m(p + "ChainOnlyForecast", integer(chs["only_forecast"]))
            m(p + "ChainOnlyLevel", integer(chs["only_level"]))
            m(p + "ChainP", pval(chs["mcnemar_p"]))
        m(p + "Eligible", integer(v["n"]))
        m(p + "Both", integer(v["both"]))
        m(p + "OnlyForecast", integer(v["only_forecast"]))
        m(p + "OnlyLevel", integer(v["only_level"]))
        m(p + "RecallForecast", pct(v["recall_forecast"]))
        m(p + "RecallLevel", pct(v["recall_level"]))
        m(p + "Upper", pct(v["upper95_p_only_forecast"]))
        m(p + "McNemarP", pval(v["mcnemar_p"]))
        m(p + "HolmP", pval(v["mcnemar_p_holm_strata"]))
        pr = paired[paired["scope"] == ds].set_index("other")
        for other, mac in (("static", "Static"), ("sit-spread", "Spread"), ("sit-level", "Level")):
            if other in pr.index:
                m(p + mac + "Recall", pct(pr.loc[other, "recall_other"]))
                m(p + mac + "OnlyF", integer(pr.loc[other, "mcnemar_only_a"]))
                m(p + mac + "OnlyOther", integer(pr.loc[other, "mcnemar_only_b"]))
                m(p + mac + "HolmNine", pval(pr.loc[other, "mcnemar_p_holm"]))
        c = cal[cal["dataset"] == ds]
        tr = c[(c["rule"] == "track") & (c["alpha"] == 0.05)].set_index("method")
        m(p + "Normal", integer(c["n_normal"].max()))
        for meth, mac in (("sit-forecast", "FAForecast"), ("sit-level", "FALevel"), ("sit-spread", "FASpread"),
                          ("cusum", "FACusum"), ("static", "FAStatic")):  # fmt: skip
            m(p + mac, pct(tr.loc[meth, "fa_rate"], 1))
        ch = c[c["rule"] == "track-chain"]
        m(p + "MaxErr", num(100 * (ch["fa_rate"] - ch["alpha"]).abs().max(), 1))
        m(p + "ThmBound", num(100 * ch["thm1_bound"].max(), 0))
        # Episodes: mean length of eligible episodes (minutes) and the day holding most
        # forecast-only ones, from the SIT-forecast and SIT-level rows of the primary rule.
        ep = pd.read_csv(root / ds / "episodes.csv")
        ep = ep[(ep["rule"] == "track") & (ep["alpha"] == 0.05) & ep["eligible"]]
        f = ep[ep["method"] == "sit-forecast"].set_index(["run_id", "onset"])
        lv = ep[ep["method"] == "sit-level"].set_index(["run_id", "onset"])
        j = f[["early", "end"]].join(lv[["early"]], rsuffix="_level", how="inner")
        length_min = (j["end"] - j.index.get_level_values("onset") + 1) * 15.0 / 60.0
        m(p + "MeanLenMin", num(length_min.mean(), 1))
        only = j[j["early"] & ~j["early_level"]]
        if len(only):
            m(p + "OnlyForecastTopDay", integer(only.groupby(level="run_id").size().max()))
        weekend_eligible += int(sum(j.index.get_level_values("run_id").str.endswith(d).sum()
                                    for d in ("2026-06-06", "2026-06-07")))  # fmt: skip
        if dd is not None:
            g = dd[dd["model"] == ds.split("-", 1)[1].replace("-", " ")].set_index("date")
            for date, mac in (("2026-06-01", "Mon"), ("2026-06-02", "Tue"), ("2026-06-03", "Wed"),
                              ("2026-06-04", "Thu"), ("2026-06-05", "Fri")):  # fmt: skip
                if date in g.index and pd.notna(g.loc[date, "share_p95_above_slo_15s"]):
                    m(p + "Breach" + mac, pct(g.loc[date, "share_p95_above_slo_15s"], 0))
                    m(p + "CompTok" + mac, integer(g.loc[date, "p50_completion_tokens"]))
                    m(p + "MsTok" + mac, num(g.loc[date, "p50_ms_per_completion_token"], 1))
                    m(p + "Pfifty" + mac, num(g.loc[date, "p50_s"], 1))
    m("GHWeekendEligible", integer(weekend_eligible))
    if convert:
        week = [convert[d]["calls"] for d in sorted(convert) if d < "2026-06-06"]
        wkd = [convert[d]["calls"] for d in ("2026-06-06", "2026-06-07")]
        m("GHCalls", integer(sum(v["calls"] for v in convert.values())))
        m("GHSessions", integer(sum(v["sessions"] for v in convert.values())))
        m("GHWeekendTraffic", pct(sum(wkd) / len(wkd) / (sum(week) / len(week)), 0))
    # Episode lengths by outcome, on TEST and on the rehearsal (post hoc; episode_lengths.py).
    el = PROD / "episode_lengths.csv"
    if el.exists():
        e = pd.read_csv(el)
        e = e[e["trace"] == "ghcp"].set_index(["source", "stratum", "outcome"])
        outcomes = (("only SIT-forecast", "OnlyF"), ("only SIT-level", "OnlyL"), ("both", "Both"),
                    ("neither", "Neither"))  # fmt: skip
        for src, sm in (("test", ""), ("rehearsal", "Reh")):
            for ds in ("ghcp-Model-A", "ghcp-Model-B"):
                for outcome, om in outcomes:
                    if (src, ds, outcome) in e.index:
                        r = e.loc[(src, ds, outcome)]
                        p = f"GH{ds.split('-')[-1]}{sm}{om}"
                        m(p + "Count", integer(r["episodes"]))
                        m(p + "LenMin", num(r["mean_minutes"], 1))


def spread_static_table() -> None:
    """The spread-only detector against the static p95 threshold, paired on every eligible episode
    of every production analysis (post hoc): SIT-spread as registered and selected
    (experiments/production/spread_vs_static.py; macros SS*) and an unsmoothed current-window
    p90-p75 spread (experiments/production/spread_raw.py; macros SR*)."""
    trace_name = {
        "freeinference": "FreeInference",
        "burstgpt": "BurstGPT",
        "ghcp": "Coding agent",
        "chutes": "One-year trace",
    }
    run_name = {"test": "Primary", "test-w900": "900 s windows", "test-w60": "60 s windows",
                "test-q0.8": "SLO quantile 0.8", "test-q0.95": "SLO quantile 0.95"}  # fmt: skip
    for csv, name, key in (("spread_vs_static.csv", "v2_spread_static", "SS"),
                           ("spread_raw.csv", "v2_spread_raw", "SR")):  # fmt: skip
        p = PROD / csv
        if not p.exists():
            continue
        d = pd.read_csv(p)
        rows = []
        for _, r in d.iterrows():
            rows.append({"Source": trace_name[r["trace"]], "Run": run_name[r["analysis"]],
                         "Eligible": integer(r["eligible"]),
                         "Recall spread / p95 (\\%)": f"{pct(r['recall_spread'])} / {pct(r['recall_static'])}",
                         "Only spread / only p95": f"{int(r['only_spread'])} / {int(r['only_static'])}",
                         "McNemar $p$": pval(r["mcnemar_p"]),
                         "False alarms (\\%)": f"{pct(r['fa_spread'])} / {pct(r['fa_static'])}"})  # fmt: skip
            pre = (
                key
                + {"freeinference": "FI", "burstgpt": "BG", "ghcp": "GH", "chutes": "CU"}[
                    r["trace"]
                ]
            )
            pre += {"test": "", "test-w60": "Sixty", "test-w900": "NineHundred", "test-q0.8": "QEight",
                    "test-q0.95": "QNinetyFive"}[r["analysis"]]  # fmt: skip
            m(pre + "OnlySpread", integer(r["only_spread"]))
            m(pre + "OnlyStatic", integer(r["only_static"]))
            m(pre + "RecallSpread", pct(r["recall_spread"]))
            m(pre + "RecallStatic", pct(r["recall_static"]))
            m(pre + "P", pval(r["mcnemar_p"]))
        table(name, pd.DataFrame(rows), "llrrrrr")
        # Counts and ranges over the analyses, for prose.
        sig = d["mcnemar_p"] < 0.05
        m(key + "Analyses", integer(len(d)))
        m(key + "SpreadWins", integer(int((sig & (d["only_spread"] > d["only_static"])).sum())))
        m(key + "StaticWins", integer(int((sig & (d["only_static"] > d["only_spread"])).sum())))
        for trace, mac in (("freeinference", "FI"), ("burstgpt", "BG"), ("ghcp", "GH"),
                           ("chutes", "CU")):  # fmt: skip
            g = d[d["trace"] == trace]
            if len(g):
                m(key + mac + "PMax", pval(g["mcnemar_p"].max()))
                m(key + mac + "PMin", pval(g["mcnemar_p"].min()))
                m(key + mac + "Analyses", integer(len(g)))
                m(
                    key + mac + "SpreadAhead",
                    integer(int((g["only_spread"] > g["only_static"]).sum())),
                )


def ghcp_secondary() -> None:
    """The coding agent's registered secondary analysis (60 s, nine models) and its SLO
    sensitivity runs (15 s, the 80th and 95th percentiles of TRAIN-window p95)."""
    for sub, tag in (("test-w60", "Sixty"), ("test-q0.8", "QEight"), ("test-q0.95", "QNinetyFive")):
        root = PROD / "ghcp" / sub
        eq = load_json(root / "equivalence.json")
        if not eq or not eq["pooled"].get("n"):
            continue
        pre = "GH" + tag
        p = eq["pooled"]
        eq_macros(pre, p)
        if "equivalence_shown_cp_and_hour_clusters" in p:
            m(pre + "HourUpper", pct(p["upper95_design_effect_utc_hour"]))
            m(pre + "EquivalenceDependence",
              "shown" if p["equivalence_shown_cp_and_hour_clusters"] else "not shown")  # fmt: skip
        a = eq["per_stratum"].get("ghcp-Model-A", {})
        if a.get("n"):
            m(pre + "AEligible", integer(a["n"]))
            m(pre + "AOnlyForecast", integer(a["only_forecast"]))
            m(pre + "AOnlyLevel", integer(a["only_level"]))
        rob = load_json(root / "robustness.json") or {}
        ch = rob.get("chained_tracking") or {}
        if ch.get("n"):
            m(pre + "ChainOnlyForecast", integer(ch["only_forecast"]))
            m(pre + "ChainOnlyLevel", integer(ch["only_level"]))
        paired = pd.read_csv(root / "paired.csv")
        pooled = paired[paired["scope"] == "pooled"].set_index("other")
        for other, mac in (("static", "Static"), ("sit-spread", "Spread"), ("cusum", "Cusum")):
            if other in pooled.index:
                m(pre + mac + "Recall", pct(pooled.loc[other, "recall_other"]))
                m(pre + mac + "HolmP", pval(pooled.loc[other, "mcnemar_p_holm"]))
        if tag != "Sixty":
            continue
        # HP1 at 60 s: chained tracking per stratum, against the 3-point criterion.
        cs = calib_summary(pd.read_csv(root / "calibration.csv"))
        held, fail = cs[cs["max_err"] <= 0.03], cs[cs["max_err"] > 0.03]
        m(pre + "Strata", integer(len(cs)))
        m(pre + "HeldStrata", integer(len(held)))
        m(pre + "FailStrata", integer(len(fail)))
        if len(held):
            m(pre + "HeldMaxErr", num(100 * held["max_err"].max(), 1))
            m(pre + "HeldNormalMin", integer(held["n_normal"].min()))
        if len(fail):
            m(pre + "FailNormalMax", integer(fail["n_normal"].max()))
            m(pre + "FailMaxErr", num(100 * fail["max_err"].max(), 0))


def hp1_overall() -> None:
    """HP1 across every production stratum of the primary analyses and the coding agent's 60 s
    secondary: how many strata held (chained tracking within 3 points of every target for every
    detector), and the normal-window counts that separate those that held from those that failed."""
    frames = []
    for name, sub in (("freeinference", "test"), ("burstgpt", "test"), ("ghcp", "test"),
                      ("ghcp", "test-w60")):  # fmt: skip
        p = PROD / name / sub / "calibration.csv"
        if p.exists():
            frames.append(calib_summary(pd.read_csv(p)))
    if not frames:
        return
    cs = pd.concat(frames, ignore_index=True)
    held, fail = cs[cs["max_err"] <= 0.03], cs[cs["max_err"] > 0.03]
    m("HPOneAllStrata", integer(len(cs)))
    m("HPOneAllHeld", integer(len(held)))
    m("HPOneAllFailed", integer(len(fail)))
    if len(held):
        m("HPOneHeldNormalMin", integer(held["n_normal"].min()))
    if len(fail):
        m("HPOneFailNormalMax", integer(fail["n_normal"].max()))
    # Where Theorem 1 alone implies HP1 (review E, W2): with the registered B/eta = 50 and H = 4,
    # the worst constant over the targets 1%..20% is 50 + 5 * 0.99 = 54.95, so K normal windows
    # bound every target's error by 54.95 / K, at most 3 points once K >= 1,832.
    k_star = math.ceil(HP1_CONSTANT / 0.03)
    m("HPOneConstant", num(HP1_CONSTANT, 2))
    m("HPOneImpliedK", integer(k_star))
    m("HPOneImpliedStrata", integer(int((cs["n_normal"] >= k_star).sum())))
    m("HPOneHeldNotImplied", integer(int((held["n_normal"] < k_star).sum())))


#: Theorem 1's constant for the registered tracker at its worst target (alpha = 0.01 of 1%..20%):
#: B/eta + (H + 1) max(alpha, 1 - alpha) with eta = 0.02 B and H = 4.
HP1_CONSTANT = 1 / 0.02 + (4 + 1) * 0.99


def fi_lengths() -> None:
    """FreeInference's forecast-only episodes, for the same post-hoc length comparison."""
    el = PROD / "episode_lengths.csv"
    if not el.exists():
        return
    e = pd.read_csv(el)
    f = e[(e["trace"] == "freeinference") & (e["outcome"] == "only SIT-forecast")]
    if len(f):
        mean_w = (f["episodes"] * f["mean_windows"]).sum() / f["episodes"].sum()
        m("FIOnlyFCount", integer(f["episodes"].sum()))
        m("FIOnlyFMeanWindows", num(mean_w, 1))


def ghcp_days_table() -> None:
    """Each day of the two 15 s strata (descriptive, post hoc; experiments/production/ghcp_days.py)."""
    p = PROD / "ghcp" / "days.csv"
    if not p.exists():
        return
    d = pd.read_csv(p)
    d = d[d["model"].isin(["Model A", "Model B"])]
    split = {"train": "TRAIN", "cal_a": "CAL-A", "cal_b": "CAL-B", "test": "TEST"}
    wday = dict(zip([f"2026-06-0{k}" for k in range(1, 8)],
                    ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"], strict=True))  # fmt: skip

    def i(x: float) -> str:
        return "--" if pd.isna(x) else integer(x)

    def q(x: float, dig: int = 0) -> str:
        return "--" if pd.isna(x) else pct(x, dig)

    rows = []
    for _, r in d.iterrows():
        rows.append({"Model": str(r["model"]).split()[-1], "Day": f"{wday[r['date']]} ({split.get(r['split'], '')})",
                     "Calls": i(r["calls"]), "Errors (\\%)": q(r["error_share"], 1),
                     "p50 / p95 (s)": f"{num(r['p50_s'], 1)} / {num(r['p95_s'], 1)}",
                     "Output tokens": i(r["p50_completion_tokens"]),
                     "ms per token": num(r["p50_ms_per_completion_token"], 1),
                     "Determined windows": i(r["determined_15s"]),
                     "p95 above SLO (\\%)": q(r["share_p95_above_slo_15s"])})  # fmt: skip
    table("v2_ghcp_days", pd.DataFrame(rows), "llrrrrrrr")


def ghcp_development() -> None:
    """Development-data facts the coding-agent design rests on (results/production/ghcp/dev.json):
    the share of 15 s windows with at least n_min calls, per split, for the two primary strata."""
    d = load_json(PROD / "ghcp" / "dev.json")
    if not d:
        return
    shares = []
    for s in d.get("strata", []):
        if s.get("model") not in ("Model A", "Model B"):
            continue
        w = s["w15"]
        for split in ("train", "cal_a", "cal_b"):
            shares.append(w[split]["determined"] / w["windows"][split])
    if shares:
        m("GHDevFillMin", pct(min(shares), 0))
        m("GHDevFillMax", pct(max(shares), 0))


def provenance() -> None:
    """When the coding-agent TEST archives were first opened (written by the gap script)."""
    p = PROD / "ghcp" / "TEST_READ.txt"
    if p.exists():
        words = p.read_text().split()
        i = words.index("at")
        m("GHTestReadTime", words[i + 2])  # HH:MM:SS after the date
        # the same instant in UTC (the record is in MST, UTC-7), for the anonymous build
        local = pd.Timestamp(f"{words[i + 1]} {words[i + 2]}") + pd.Timedelta(hours=7)
        m("GHTestReadTimeUTC", local.strftime("%H:%M:%S"))


def counts() -> None:
    c = load_json(PROD / "freeinference" / "counts.json")
    if c:
        m("FIRequests", integer(c["requests"]))
        m("FISessions", integer(c["sessions"]))
        m("FIModels", integer(c["models"]))
        m("FIProviders", integer(len(c["providers"])))
    b = load_json(PROD / "burstgpt" / "counts.json")
    if b:
        m("BGRows", integer(b["rows"]))
        m("BGFailures", integer(b["failures"]))
        m("BGZeroShare", pct(b["zero_elapsed_share_of_successes"], 0))


DEP_LABEL = {"campaign_b": ("Campaign B", "TBB"), "freeinference": ("FreeInference", "FI"),
             "burstgpt": ("BurstGPT", "BG"), "coding_agent_15s": ("Coding agent, 15 s", "GH"),
             "coding_agent_60s": ("Coding agent, 60 s", "GHS")}  # fmt: skip
DEP_METHODS = ("cp_independent", "cp_kish", "bootstrap", "cr_t", "bb_profile", "hoeffding_clusters")


def dependence() -> None:
    """Post-hoc inference under dependence (audit F06, F07; experiments/dependence.py): every
    bound labelled with what it assumes, marked where the coverage simulation saw it fail."""
    b = RES / "dependence" / "bounds.csv"
    summ = load_json(RES / "dependence" / "summary.json")
    cov = RES / "dependence" / "coverage.csv"
    if not (b.exists() and summ and cov.exists()):
        return
    bounds, coverage = pd.read_csv(b), pd.read_csv(cov)
    rows = []
    for _, r in bounds.iterrows():
        name, _ = DEP_LABEL[r["analysis"]]
        keeps = summ["analyses"][r["analysis"]]["keeps_coverage_in_every_setting"]
        cells = []
        for meth in DEP_METHODS:
            ok = keeps.get(meth, {}).get(r["cluster"])
            # With one episode per cluster the beta-binomial profile bound wrongly excludes a
            # true 10-point gain too often by exact calculation (statistics review B7;
            # results/remediation/review_bb_episode.json), although the simulation never ran
            # the episode unit.
            if r["cluster"] == "episode" and meth == "bb_profile":
                ok = False
            mark = "" if ok is None or ok else "$^\\dagger$"
            cells.append(pct(r[meth]) + mark)
        rows.append({"Source": name, "Unit": r["cluster"], "Clusters": integer(r["clusters"]),
                     "Only F": integer(r["only_forecast"]),
                     "CP indep.": cells[0], "CP Kish": cells[1], "Bootstrap": cells[2],
                     "CR1-$t$": cells[3], "Beta-bin.": cells[4], "Hoeffding": cells[5]})  # fmt: skip
    table("v2_dependence", pd.DataFrame(rows), "llrrrrrrrr")
    for an, (_, pre) in DEP_LABEL.items():
        g = bounds[bounds["analysis"] == an].set_index("cluster")
        for unit in ("run", "day", "hour"):
            if unit in g.index:
                u = unit.capitalize()
                m(f"Dep{pre}Hoeff{u}", pct(g.loc[unit, "hoeffding_clusters"]))
                m(f"Dep{pre}Kish{u}", pct(g.loc[unit, "cp_kish"]))
                m(f"Dep{pre}Boot{u}", pct(g.loc[unit, "bootstrap"]))
                m(f"Dep{pre}Clusters{u}", integer(g.loc[unit, "clusters"]))
        c = coverage[coverage["analysis"] == an]
        for unit in ("run", "day", "hour"):
            cu = c[c["cluster"] == unit]
            if len(cu):
                u = unit.capitalize()
                m(f"Dep{pre}CPFalseMax{u}", pct(cu["exclusion_rate_cp_independent"].max()))
                m(f"Dep{pre}KishFalseMax{u}", pct(cu["exclusion_rate_cp_kish"].max()))
    m("DepSims", integer(coverage["sims"].iloc[0]))
    m("DepCoverageTol", pct(0.05 + 2 * math.sqrt(0.05 * 0.95 / float(coverage["sims"].iloc[0])), 2))


def sketch_validation() -> None:
    """Exact-versus-sketch operational validation on Campaign B (audit F08; post hoc)."""
    s = load_json(RES / "sketch_validation" / "summary.json")
    if not s:
        return
    v = s["variants"]
    ex, sk, skc, lo, loc = (v["exact / exact CAL-B"], v["sketch-0.01 / exact CAL-B"],
                            v["sketch-0.01 / variant CAL-B"], v["lower / exact CAL-B"],
                            v["lower / variant CAL-B"])  # fmt: skip
    m("SKWindows", integer(ex["windows"]))
    m("SKExactRecall", pct(ex["early_recall_vs_exact_truth"]))
    m("SKExactFA", pct(ex["fa_rate_vs_exact_truth"]))
    m("SKSketchDiff", integer(sk["alarm_diff"]))
    m("SKSketchRecall", pct(sk["early_recall_vs_exact_truth"]))
    m("SKSketchFA", pct(sk["fa_rate_vs_exact_truth"]))
    m("SKSketchLost", integer(sk["early_only_exact"]))
    m("SKSketchGained", integer(sk["early_only_variant"]))
    m("SKSketchP", pval(sk["early_mcnemar_p"]))
    m("SKCalRecall", pct(skc["early_recall_vs_exact_truth"]))
    m("SKCalFA", pct(skc["fa_rate_vs_exact_truth"]))
    m("SKCalLost", integer(skc["early_only_exact"]))
    m("SKCalP", pval(skc["early_mcnemar_p"]))
    m("SKLowerLost", integer(lo["early_only_exact"]))
    m("SKLowerCalLost", integer(loc["early_only_exact"]))
    m("SKPdevMedian", pct(-sk["p95_rel_diff_median"]))
    m("SKBreachBoth", integer(sk["breach_both"] + sk["breach_exact_only"]))
    m("SKBreachMissed", integer(sk["breach_exact_only"]))
    m("SKBreachSpurious", integer(sk["breach_variant_only"]))
    rows = []
    names = {"exact": "Exact (registered)", "lower": "Order statistic", "sketch-0.005": "DDSketch 0.5\\%",
             "sketch-0.01": "DDSketch 1\\% (HB5)", "sketch-0.02": "DDSketch 2\\%",
             "sketch-0.05": "DDSketch 5\\%"}  # fmt: skip
    setups = {"exact CAL-B": "exact, exact", "variant CAL-B": "exact, variant",
              "variant TRAIN and CAL-B": "variant, variant"}  # fmt: skip
    for r in v.values():
        rows.append({"Window quantile": names[r["variant"]], "TRAIN, CAL-B": setups[r["setup"]],
                     "Decisions changed": integer(r["alarm_diff"]),
                     "False alarms (\\%)": pct(r["fa_rate_vs_exact_truth"]),
                     "Early recall (\\%)": pct(r["early_recall_vs_exact_truth"]),
                     "Lost / gained": f"{r['early_only_exact']} / {r['early_only_variant']}",
                     "McNemar $p$": pval(r["early_mcnemar_p"]),
                     "Breach windows missed": integer(r["breach_exact_only"])})  # fmt: skip
    table("v2_sketch", pd.DataFrame(rows), "llrrrrrr")


def timestamp_sensitivity() -> None:
    """The coding-agent trace with timestamps read as call starts (audit F11; post hoc)."""
    root = PROD / "ghcp" / "test-tsstart"
    eq, sh = load_json(root / "equivalence.json"), load_json(root / "window_shift.json")
    if not (eq and sh):
        return
    p = eq["pooled"]
    m("GHTSEligible", integer(p["n"]))
    m("GHTSOnlyForecast", integer(p["only_forecast"]))
    m("GHTSOnlyLevel", integer(p["only_level"]))
    m("GHTSRecallForecast", pct(p["recall_forecast"]))
    m("GHTSRecallLevel", pct(p["recall_level"]))
    m("GHTSUpper", pct(p["upper95_p_only_forecast"]))
    m("GHTSMcNemarP", pval(p["mcnemar_p"]))
    m("GHTSShareMoved", pct(sh["share_changing_15s_window"], 0))
    m("GHTSShiftPninetyfive", integer(sh["p95_shift_windows"]))


REM = RES / "remediation"
ZS_SOURCES = (("campaign_b", "TBB", "Campaign B"), ("freeinference", "FI", "FreeInference"),
              ("burstgpt", "BG", "BurstGPT"), ("ghcp", "GH", "Coding agent"))  # fmt: skip


def remediation() -> None:
    """Post-hoc checks of the remediation (findings N16-N20; experiments/remediation_checks.py)."""
    z = load_json(REM / "zscore.json")
    if z:
        rows = []
        for key, pre, label in ZS_SOURCES:
            v = z["sources"][key]
            reg, cor = v["zscore"], v["zscore-corrected"]
            hr, hc = v["holm_registered"]["zscore"], v["holm_with_corrected_zscore"]["zscore"]
            for tag, w, h in (("Reg", reg, hr), ("Corr", cor, hc)):
                m(f"ZS{pre}{tag}Recall", pct(w["recall"]))
                m(f"ZS{pre}{tag}FA", pct(w["fa_rate"]))
                m(f"ZS{pre}{tag}OnlyF", integer(w["only_forecast"]))
                m(f"ZS{pre}{tag}OnlyZ", integer(w["only_z"]))
                m(f"ZS{pre}{tag}Holm", pval(h))
                m(f"ZS{pre}{tag}Range", integer(w["score_range_median"]))
            m(f"ZS{pre}Eligible", integer(v["eligible"]))
            m(f"ZS{pre}RecallForecast", pct(v["recall_forecast"]))
            rows.append({"Source": label, "Eligible": integer(v["eligible"]),
                         "SIT-forecast (\\%)": pct(v["recall_forecast"]),
                         "Registered (\\%)": pct(reg["recall"]),
                         "FA (\\%)": pct(reg["fa_rate"]),
                         "F / z": f"{reg['only_forecast']} / {reg['only_z']}",
                         "Holm $p$": pval(hr),
                         "Corrected (\\%)": pct(cor["recall"]),
                         "FA (\\%) ": pct(cor["fa_rate"]),
                         "F / z ": f"{cor['only_forecast']} / {cor['only_z']}",
                         "Holm $p$ ": pval(hc)})  # fmt: skip
        table("v2_zscore", pd.DataFrame(rows), "lrrrrrrrrrr")
        sig = [
            k
            for k, _, _ in ZS_SOURCES
            if z["sources"][k]["holm_with_corrected_zscore"]["zscore"] < 0.05
        ]
        m("ZSCorrSignificant", integer(len(sig)))
    b = load_json(REM / "bg_shift.json")
    if b:
        for key, tag in (("+1s", "One"), ("+2s", "Two")):
            v = b["shifts"][key]
            m(f"BGShift{tag}N", integer(v["n"]))
            m(f"BGShift{tag}OnlyF", integer(v["only_forecast"]))
            m(f"BGShift{tag}OnlyL", integer(v["only_level"]))
            m(f"BGShift{tag}Upper", pct(v["upper95_p_only_forecast"]))
            m(f"BGShift{tag}P", pval(v["mcnemar_p"]))
    iv = load_json(REM / "campaign_b_intervals.json")
    if iv:
        ld = iv["hb2_lead"]
        m("TBBLeadBoth", integer(ld["n_both"]))
        m("TBBLeadMedian", num(ld["median_diff_s"], 0))
        m("TBBLeadLo", num(ld["run_bootstrap_95"][0], 0))
        m("TBBLeadHi", num(ld["run_bootstrap_95"][1], 0))
        pr = pd.read_csv(RES / "testbed-b" / "paired.csv").set_index("other")
        m("TBBLeadP", pval(pr.loc["sit-level", "wilcoxon_p"]))
        au = pd.read_csv(RES / "testbed-b" / "auroc.csv").set_index("method")
        rows = []
        for meth, v in sorted(iv["hb3_auroc"].items(), key=lambda kv: -kv[1]["auroc"]):
            lo, hi = v["run_bootstrap_95"]
            rows.append({"Detector": ZS_LABEL if meth == "zscore" else meth,
                         "AUROC": num(v["auroc"], 3), "95\\% CI (runs)": f"[{num(lo, 3)}, {num(hi, 3)}]",
                         "Pre-breach windows": integer(au.loc[meth, "n_pre_breach"]),
                         "Normal windows": integer(au.loc[meth, "n_normal"])})  # fmt: skip
        table("v2_tbb_auroc", pd.DataFrame(rows), "lrrrr")
        for meth, tag in (("zscore", "Z"), ("gbt", "Gbt"), ("sit-forecast", "F"), ("sit-level", "L"),
                          ("static", "Static"), ("cusum", "Cusum")):  # fmt: skip
            v = iv["hb3_auroc"][meth]
            m(f"TBBAuroc{tag}", num(v["auroc"], 2))
            m(f"TBBAuroc{tag}Lo", num(v["run_bootstrap_95"][0], 2))
            m(f"TBBAuroc{tag}Hi", num(v["run_bootstrap_95"][1], 2))
    tr = load_json(REM / "tracker_reach.json")
    if tr:
        st = tr["strata"]
        m("TRTBBNever", integer(st["testbed-b"]["never_reached"]))
        m("TRTBBDetectors", integer(st["testbed-b"]["detectors"]))
        sparse = [
            v["never_reached"] for k, v in st.items() if k.startswith("fi-") and v["never_reached"]
        ]
        m("TRFISparseStrata", integer(len(sparse)))
        m("TRFISparseNeverMin", integer(min(sparse)))
        m("TRFISparseNeverMax", integer(max(sparse)))
    bu = load_json(REM / "boot_units.json")
    if bu:
        for key, tag in (("registered_runs_with_episodes", "Reg"), ("all_test_runs", "Runs"),
                         ("calendar_days", "Days")):  # fmt: skip
            v = bu[key]
            m(f"BU{tag}Lo", pct(v[1]))
            m(f"BU{tag}Hi", pct(v[2]))


SEN_TAGS = {"testbed-b": ("TBB", "Campaign B"), "fi-deepseek-v4-flash-A": ("FIA", "FreeInference, dense"),
            "bg-GPT-4-API": ("BGG", "BurstGPT, GPT-4/API"), "ghcp-Model-A": ("GHA", "Coding agent, Model A"),
            "ghcp-Model-B": ("GHB", "Coding agent, Model B"),
            "cu-deepseek-v3-0324-tee": ("CUA", "One-year, DeepSeek-V3-0324"),
            "cu-gpt-oss-120b-tee": ("CUB", "One-year, gpt-oss-120b"),
            "cu-qwen3-235b-2507-tee": ("CUC", "One-year, Qwen3-235B")}  # fmt: skip


def review() -> None:
    """Post-hoc checks prompted by the remediation's internal AI reviews (experiments/review_checks.py,
    experiments/theory_v2.py)."""
    sen = load_json(REM / "review_sensitivity.json")
    if sen:
        rows = []
        for st, (tag, label) in SEN_TAGS.items():
            v = sen["strata"].get(st)
            if not v:
                continue
            f, lv = v["sit-forecast"], v["sit-level"]
            for who, x in (("F", f), ("L", lv)):
                m(f"SEN{tag}Lift{who}", num(x["lift"], 1))
                m(f"SEN{tag}Auroc{who}", num(x["auroc"], 2))
                m(f"SEN{tag}PreRate{who}", pct(x["alarm_rate_pre_breach"]))
                m(f"SEN{tag}NormRate{who}", pct(x["alarm_rate_normal"]))
                m(f"SEN{tag}Recall{who}", pct(x["early_recall"]))
                m(f"SEN{tag}Chance{who}", pct(x["chance_early_recall"]))
            rows.append({"Stratum": label, "Pre-breach windows": integer(f["pre_breach_windows"]),
                         "Normal windows": integer(f["normal_windows"]),
                         "Alarms, pre-breach / normal (\\%), F": f"{pct(f['alarm_rate_pre_breach'])} / {pct(f['alarm_rate_normal'])}",
                         "Ratio F / L": f"{num(f['lift'], 1)} / {num(lv['lift'], 1)}",
                         "AUROC F / L": f"{num(f['auroc'], 2)} / {num(lv['auroc'], 2)}",
                         "Early recall F / L (\\%)": f"{pct(f['early_recall'])} / {pct(lv['early_recall'])}",
                         "Chance F / L (\\%)": f"{pct(f['chance_early_recall'])} / {pct(lv['chance_early_recall'])}"})  # fmt: skip
        table("v2_assay", pd.DataFrame(rows), "lrrrrrrr")
    pr = load_json(REM / "review_production.json")
    if pr:
        st = pr["strata"]
        bc = st["bg-ChatGPT-API"]
        m("BGChatNMedian", integer(bc["requests_per_window_median"]))
        m("BGChatNNinety", integer(bc["requests_per_window_p90"]))
        m("BGChatNMax", integer(bc["requests_per_window_max"]))
        m("BGChatNThousandShare", pct(bc["share_windows_1000_or_more"]))
        others = [v for k, v in st.items() if k != "bg-ChatGPT-API"]
        m("ProdOtherNMax", integer(max(v["requests_per_window_max"] for v in others)))
        for k, tag in (("fi-deepseek-v4-flash-A", "FIA"), ("bg-ChatGPT-API", "BGC"), ("bg-GPT-4-API", "BGG"),
                       ("ghcp-Model-A", "GHA"), ("ghcp-Model-B", "GHB")):  # fmt: skip
            m(f"Breach{tag}Share", pct(st[k]["test_breach_share"]))
        vac = [k for k, v in st.items() if k.startswith(("fi-", "bg-"))
               and all(x["tied_at_the_top"] == x["configurations"]
                       for mm, x in v["selection"].items() if mm != "sit-spread")]  # fmt: skip
        m("SelTiedStrata", integer(len(vac)))
        m("SelFIBGStrata", integer(sum(k.startswith(("fi-", "bg-")) for k in st)))
        m(
            "SelDenseCalAEligible",
            integer(st["fi-deepseek-v4-flash-A"]["selection"]["sit-forecast"]["cal_a_eligible"]),
        )
        m(
            "SelSameConfigAll",
            "yes" if all(v["forecasters_same_configuration"] for v in st.values()) else "no",
        )
    mc = load_json(REM / "review_matched_config.json")
    if mc:
        for rule, rt in (("track", ""), ("track-chain", "Chain")):
            x = mc[rule]["both_with_sit_level_configuration"]
            m(f"TBBMatched{rt}Both", integer(x["both"]))
            m(f"TBBMatched{rt}OnlyF", integer(x["only_forecast"]))
            m(f"TBBMatched{rt}OnlyL", integer(x["only_level"]))
    tb = load_json(REM / "review_testbed.json")
    if tb:
        pre, at = tb["onset_profile_median"]["-1"], tb["onset_profile_median"]["0"]
        m("TBBPreOnsetRatioMin", num(min(pre[k] for k in ("q50", "q75", "q90", "q95")), 1))
        m("TBBPreOnsetRatioMax", num(max(pre[k] for k in ("q50", "q75", "q90", "q95")), 1))
        m("TBBOnsetWaited", pct(at["waited_share"], 0))
        m("TBBAfterWaited", pct(tb["onset_profile_median"]["1"]["waited_share"], 0))
        m("TBBBreachPRatio", num(tb["shape_median"]["breach"]["p95_over_p50"], 2))
        m("TBBQuietPRatio", num(tb["shape_median"]["injection_free"]["p95_over_p50"], 2))
        m("TBBBreachWindows", integer(tb["breach_windows"]))
        m("TBBBreachExplained", integer(tb["breach_windows_within_an_injection_or_120s_after"]))
        m("TBBCommitsDuring", integer(tb["git_commits_during_runs"]))
        m("TBBCommitsTest", integer(len(tb["commits_inside_analysed_test_windows"])))
        m("TBBCommitsTestRuns", integer(len(tb["test_runs_with_commits_inside_analysed_windows"])))
        big = max(tb["commits_inside_analysed_test_windows"], key=lambda x: x["bytes_written"])
        m("TBBCommitMaxMB", num(big["bytes_written"] / 1e6, 0))
        rest = sorted(
            (x["bytes_written"] for x in tb["commits_inside_analysed_test_windows"]), reverse=True
        )
        m("TBBCommitNextKB", integer(rest[1] / 1e3 if len(rest) > 1 else 0))
    ld = load_json(REM / "review_lead.json")
    if ld:
        m("TBBLeadTied", integer(ld["tied_pairs"]))
        m("TBBLeadNonTied", integer(len(ld["non_tied_differences_s"])))
        m("TBBLeadExactP", pval(ld["wilcoxon_exact_p_on_non_tied"]))
    dc = load_json(REM / "review_day_concentration.json")
    if dc:
        m("FIDayConcP", pval(dc["p_value_within_strata"]))
    bb = load_json(REM / "review_bb_episode.json")
    if bb:
        m("BBEpisodeMax", pct(max(bb["n"].values())))
    ef = RES / "theory" / "efficiency_v2.csv"
    if ef.exists():
        e = pd.read_csv(ef)
        a, b = e[e["spread"] == "p90-p75"], e[e["spread"] == "p90-p50"]
        m("EffVTwoScaleMin", pct(a["gain_scale"].min()))
        m("EffVTwoScaleMax", pct(a["gain_scale"].max()))
        m("EffVTwoScalePFiftyMax", pct(b["gain_scale"].max(), 0))
        m("EffVTwoLocMin", pct(a["gain_location"].min(), 0))
        m("EffVTwoLocMax", pct(a["gain_location"].max(), 0))
        m("EffVTwoLocMCMin", pct(a["gain_location_mc_n50"].min(), 0))
        m("EffVTwoLocMCMax", pct(a["gain_location_mc_n50"].max(), 0))
        m("EffVTwoCorrMin", num(a["corr_level_spread"].min(), 2))
        m("EffVTwoCorrMax", num(a["corr_level_spread"].max(), 2))
        m("EffVTwoModels", integer(a["model"].nunique()))
        rows = [{"Latency model": r["model"], "Spread": r["spread"].replace("-", "$-$"),
                 "Correlation with p95": num(r["corr_level_spread"], 2),
                 "Scale change (\\%)": pct(r["gain_scale"]),
                 "Location change (\\%)": pct(r["gain_location"]),
                 "Location, $n = 50$ (\\%)": pct(r["gain_location_mc_n50"])}
                for _, r in e.iterrows()]  # fmt: skip
        table("v2_efficiency", pd.DataFrame(rows), "llrrrr")
    gs = load_json(REM / "review_gh_stratified.json")
    if gs:  # statistics review B6
        m("GHStratICCPooled", num(gs["icc_pooled"], 3))
        m("GHStratDeff", num(gs["design_effect_pooled"], 1))
        m("GHStratNeff", num(gs["effective_n_pooled"], 1))
        m("GHStratICCFixed", num(gs["icc_model_fixed_raw"], 3))
        m("GHStratBootUpper", pct(gs["bootstrap_upper95_stratified_by_model"]))
        m("GHStratDaysA", integer(gs["days_per_model"]["Model A"]))
        m("GHStratDaysB", integer(gs["days_per_model"]["Model B"]))
    ct = load_json(REM / "review_cluster_tests.json")
    if ct:  # statistics review B3
        tags = {"ghcp-15s-model-B static vs sit-forecast": "GHBStatic",
                "ghcp-15s-model-B sit-spread vs sit-forecast": "GHBSpread",
                "ghcp-15s-model-A sit-forecast vs sit-level": "GHAFL",
                "ghcp-60s static vs sit-forecast": "SixtyStatic",
                "ghcp-60s sit-spread vs sit-forecast": "SixtySpread",
                "freeinference sit-forecast vs sit-spread": "FIFS"}  # fmt: skip
        for label, tag in tags.items():
            r = ct["cases"].get(label)
            if not r:
                continue
            for cl, name in (("hour", "Hour"), ("run_id", "Run"), ("day", "Day")):
                m(f"CT{tag}{name}P", pval(r[f"signflip_p_{cl}"]))
                m(f"CT{tag}{name}K", integer(r[f"nonzero_clusters_{cl}"]))
    la = load_json(REM / "review_lookahead.json")
    if la:  # design review D11
        m("FILookaheadShare", pct(la["share_completed_in_a_later_window"]))
        m("FILookaheadMedianS", num(la["median_first_token_to_end_s"], 1))
    so = load_json(REM / "review_split_order.json")
    if so:  # design review D8
        m("TBBSLOWithoutBFour", num(so["slo_s_without_b04"], 2))
        m("TBBTestBeforeBFour", integer(len(so["test_runs_recorded_before_b04"])))
    mt = load_json(REM / "review_membw_timing.json")
    if mt:  # design review D10 (host-dependent timing)
        m("MembwIterMs", num(mt["membw_iteration_ms_median"], 0))
        m("MembwStepPts", num(mt["membw_duty_step_points"], 0))
        m("MembwDelivered", pct(mt["membw_commanded_0604_delivers"], 0))
        m("CPUIterMs", num(mt["cpu_iteration_ms_median"], 2))
    pc = load_json(REM / "positive_control.json")
    if pc:  # review E, W1: can the pipeline detect a planted spread lead?
        m("PCReproduced", "yes" if pc["delta_zero_reproduces_registered_split"] else "no")
        names = {0.25: "Quarter", 0.5: "Half", 1.0: "Full"}
        rows = []
        for r in pc["rows"]:
            if r["delta"] == 0.0:
                m("PCRecallLevel", pct(r["recall_level"]))
                continue
            tag = ("PCWiden" if r["mode"] == "widen" else "PCStretch") + names[r["delta"]]
            m(tag + "OnlyF", integer(r["only_forecast"]))
            m(tag + "OnlyL", integer(r["only_level"]))
            m(tag + "P", pval(r["mcnemar_p"]))
            m(tag + "RecallF", pct(r["recall_forecast"]))
            m(tag + "FAF", pct(r["fa_forecast"]))
            m(tag + "SpreadPct", num(100 * (r["pre_breach_spread_ratio_median"] - 1), 0))
            rows.append({"Plant": {"widen": "Widen (p90 toward p95)", "stretch": "Stretch (p50--p90 up)"}[r["mode"]],
                         "Strength": num(r["delta"], 2),
                         "Pre-breach spread (median change, \\%)": num(100 * (r["pre_breach_spread_ratio_median"] - 1), 0),
                         "Both / only F / only L": f"{r['both']} / {r['only_forecast']} / {r['only_level']}",
                         "McNemar $p$": pval(r["mcnemar_p"]),
                         "Early recall F / L (\\%)": f"{pct(r['recall_forecast'])} / {pct(r['recall_level'])}",
                         "False alarms F / L (\\%)": f"{pct(r['fa_forecast'])} / {pct(r['fa_level'])}"})  # fmt: skip
        table("v2_positive_control", pd.DataFrame(rows), "lrrrrrr")
    sh = load_json(REM / "review_spread_raw_holm.json")
    if sh:  # statistics review B9; review E, W3
        m("SRHolmSignificant", integer(sh["significant_after_holm"]))
        m("SRAheadNominal", integer(sh["spread_nominally_ahead"]))
        m("SRHolmMin", pval(min(r["holm_p"] for r in sh["rows"])))


def main() -> None:
    GEN.mkdir(parents=True, exist_ok=True)
    counts()
    provenance()
    ghcp_development()
    production("freeinference", "FI")
    production("burstgpt", "BG")
    production("ghcp", "GH")
    production("chutes", "CU")
    robustness("freeinference", "FI")
    robustness("burstgpt", "BG")
    robustness("ghcp", "GH")
    robustness("chutes", "CU")
    for name, prefix in (
        ("freeinference", "FI"),
        ("burstgpt", "BG"),
        ("ghcp", "GH"),
        ("chutes", "CU"),
    ):
        gbt_seed_range(name, prefix)
    chutes_p4()
    matched_fa_power_tables()
    ghcp_models()
    ghcp_secondary()
    hp1_overall()
    spread_static_table()
    fi_lengths()
    ghcp_days_table()
    hp2_table()
    guarantee()
    gentd26()
    theory()
    campaign_b()
    campaign_b_tables()
    campaign_b_sensitivity()
    bench()
    bench_table()
    rules_table()
    reliability_table()
    dependence()
    sketch_validation()
    timestamp_sensitivity()
    remediation()
    review()
    lines = ["% Generated by experiments/make_tables_v2.py from results/. Do not edit."]
    lines += [f"\\newcommand{{\\{k}}}{{{v}}}" for k, v in sorted(macros.items())]
    (GEN / "numbers_v2.tex").write_text("\n".join(lines) + "\n")
    print(f"{len(macros)} macros")


if __name__ == "__main__":
    main()
