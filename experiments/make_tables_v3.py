"""Numbers of the v0.3 manuscript that v0.2 does not have, generated from committed results only.

    python -m experiments.make_tables_v3

Writes ``paper/generated/numbers_v3.tex`` (``\\res{Name}`` macros), read by ``paper/v3/main.tex``
after ``numbers_v2.tex``: the post hoc missing-TTFT sensitivity analysis of the one-year trace,
the platform's benchmarks, experiment E1 and the incident drills (appendix F). A result that does
not exist leaves its macros undefined, so the PDF shows a visible marker instead of a number.
Nothing here is typed by hand; v0.2's generator and numbers are unchanged.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow.parquet as pq

from experiments.data import N_MIN, REPO
from experiments.make_tables_v2 import integer, load_json, num, pct, pval, table

RES = REPO / "results"
GEN = REPO / "paper" / "generated"
macros: dict[str, str] = {}


def m(name: str, value: Any) -> None:
    if not name.isalpha():
        raise ValueError(f"macro names must be letters only: {name}")
    macros[name] = str(value)


def missing_ttft() -> None:
    """The one-year trace's post hoc missing-TTFT readings: ``CUMD`` counts a request without a
    TTFT as slow in what the detectors see and in the truth; ``CUML`` (final review 07) only in
    the truth, the detectors seeing measured TTFTs as registered."""
    chutes = RES / "production" / "chutes"
    for prefix, root in (("CUMD", chutes / "test-missing-deadline"),
                         ("CUML", chutes / "test-missing-labels")):  # fmt: skip
        eq = load_json(root / "equivalence.json")
        if eq:
            p = eq["pooled"]
            m(prefix + "Eligible", integer(p["n"]))
            m(prefix + "OnlyForecast", integer(p["only_forecast"]))
            m(prefix + "OnlyLevel", integer(p["only_level"]))
            m(prefix + "Both", integer(p["both"]))
            m(prefix + "RecallForecast", pct(p["recall_forecast"]))
            m(prefix + "RecallLevel", pct(p["recall_level"]))
            m(prefix + "McNemarP", pval(p["mcnemar_p"]))
            m(prefix + "Upper", pct(p["upper95_p_only_forecast"]))
        day = load_json(root / "day_level.json")
        if day and "primary" in day:
            d = day["primary"]
            if d.get("theta_upper95") is not None:
                m(prefix + "DayUpper", pct(d["theta_upper95"]))
            if d.get("days") is not None:
                m(prefix + "Days", integer(d["days"]))
        summ = load_json(root / "summary.json")
        if summ:
            m(prefix + "NotEvaluable",
              integer(sum("not_evaluable" in v for v in summ["strata"].values())))  # fmt: skip
    check = load_json(chutes / "test-missing-labels" / "consistency.json")
    if check:  # the labels-only variant's detectors decided exactly as the registered ones
        m("CUMLSameDecisions", "yes" if check["decisions_identical"] else "no")
        m("CUMLDecisionsCompared", integer(check["decisions_compared"]))
        m("CUMLSameEpisodes", "yes" if check["episodes_identical"] else "no")
        if "windows_compared" in check:  # final review 07, round 2: windows, not decisions
            m("CUMLWindowsCompared", integer(check["windows_compared"]))
            per = check["settings_compared_per_window"]
            m("CUMLSettingsCompared", integer(per[0]) if len(per) == 1 else "/".join(map(str, per)))
    chance = chance_recall(chutes / "test-missing-labels")
    if chance:
        m("CUMLChanceForecast", pct(chance["sit-forecast"]))
        m("CUMLChanceLevel", pct(chance["sit-level"]))
    for prefix, root in (("CUMD", chutes / "test-missing-deadline"),
                         ("CUML", chutes / "test-missing-labels")):  # fmt: skip
        busy = spread_vs_static(root / BUSIEST)
        if busy:
            m(prefix + "BusyEligible", integer(busy["n"]))
            m(prefix + "BusyRecallSpread", pct(busy["recall_spread"]))
            m(prefix + "BusyRecallStatic", pct(busy["recall_static"]))
            m(prefix + "BusySpreadVsStatic", f"{busy['only_spread']} to {busy['only_static']}")
            m(prefix + "BusySpreadVsStaticP", pval(busy["p"]))
    reg = load_json(chutes / "test" / "equivalence.json")
    if reg:  # the registered run's discordant episodes (final review 07: 26 is one side of them)
        m("CUDiscordant", integer(reg["pooled"]["only_forecast"] + reg["pooled"]["only_level"]))
    for prefix, folder in (("CUMD", chutes / "test-missing-deadline"),
                           ("CUML", chutes / "test-missing-labels"),
                           ("CUReg", chutes / "test")):  # fmt: skip
        got = breach_share(folder)
        if got is not None:
            m(prefix + "BreachShare", pct(got[0] / got[1]))
            m(prefix + "Determined", integer(got[1]))


SOURCE_NAMES = {"fi": "FreeInference", "bg": "BurstGPT", "ghcp": "Coding agent",
                "cu": "One-year trace"}  # fmt: skip


def perrun_bounds() -> None:
    """Theorem 1' per stratum, for the chained tracker and for per-run tracking (the registered
    primary setting: a fresh tracker in the CAL-B state each TEST day), beside the realized
    rates; final review 07 asked for them in Section 7. Exploratory, like the guarantee study it
    reads; the one-year trace's rows come from its post hoc run (``guarantee-chutes``)."""
    rows = []
    per_run: dict[str, list[float]] = {}
    for folder in ("guarantee", "guarantee-chutes"):
        s = load_json(RES / "production" / folder / "summary.json")
        if not s:
            continue
        for tag, v in s["strata"].items():
            src, name = tag.split("-", 1)
            ch, dy = v["restarts"]["chained"], v["restarts"]["cold-daily"]
            per_run.setdefault(src, []).append(dy["bound"])
            rows.append({"Source": SOURCE_NAMES[src], "Stratum": name,
                         "TEST days": integer(v["days"]), "Normal $K$": integer(v["K"]),
                         "Chained: FA (\\%)": pct(ch["fa"], 1),
                         "bound (pts)": num(100 * ch["bound"], 1),
                         "Per run: FA (\\%)": pct(dy["fa"], 1),
                         "bound (pts) ": num(100 * dy["bound"], 0)})  # fmt: skip
    if not rows:
        return
    table("v3_perrun", pd.DataFrame(rows), "llrrrrrr")
    allb = [b for v in per_run.values() for b in v]
    m("PRStrata", integer(len(allb)))
    m("PRVacuous", integer(sum(b >= 1 for b in allb)))
    m("PRUnderTen", integer(sum(b < 0.1 for b in allb)))
    m("PRMin", num(100 * min(allb), 0))
    if "cu" in per_run:
        m("CUPerRunMin", num(100 * min(per_run["cu"]), 0))
        m("CUPerRunMax", num(100 * max(per_run["cu"]), 0))
        cu = load_json(RES / "production" / "guarantee-chutes" / "replay_check.json")
        if cu:
            m("CUReplayExact", "exactly" if all(
                v["alarms_equal"] and v["thresholds_equal"] for c in cu.values() for v in c.values()
            ) else "not exactly")  # fmt: skip


#: the one-year trace's busiest stream (the registered post hoc analysis: chutes_posthoc.py)
BUSIEST = "cu-deepseek-v3-0324-tee"


def _primary_episodes(d: Path) -> pd.DataFrame:
    ep = pd.read_csv(d / "episodes.csv")
    keep = (ep["rule"] == "track") & (ep["alpha"].round(6) == 0.05) & (ep["seed"] == 0)
    return ep[keep & ep["eligible"].astype(bool)]


def spread_vs_static(d: Path) -> dict[str, Any] | None:
    """The spread-only detector against the static p95 threshold on one stratum's eligible
    episodes, per-run tracking at 0.05: early recalls and an exact McNemar test (final review 08,
    round 2: the busiest stream's comparison repeated under both missing-TTFT readings)."""
    from experiments.stats import mcnemar_exact

    if not (d / "episodes.csv").exists():
        return None
    ep = _primary_episodes(d)
    key = ["run_id", "onset"]
    a = ep[ep["method"] == "sit-spread"].set_index(key)["early"].astype(bool)
    b = ep[ep["method"] == "static"].set_index(key)["early"].astype(bool)
    a, b = a.align(b, join="inner")
    t = mcnemar_exact(a.to_numpy(), b.to_numpy())
    return {"n": len(a), "recall_spread": float(a.mean()), "recall_static": float(b.mean()),
            "only_spread": int(t["only_a"]), "only_static": int(t["only_b"]),
            "p": t["p"]}  # fmt: skip


def chance_recall(root: Path) -> dict[str, float] | None:
    """Early recall that alarms raised independently of the data at each forecaster's realized
    rate on normal TEST windows would reach, 1 - (1 - f)^H, pooled over the strata (per-run
    tracking at 0.05; the classes are the run's truth)."""
    from experiments.data import HORIZON

    out: dict[str, list[int]] = {"sit-forecast": [0, 0], "sit-level": [0, 0]}
    found = False
    for d in sorted(p for p in root.iterdir() if (p / "windows.parquet").exists()):
        w = pd.read_parquet(d / "windows.parquet",
                            columns=["method", "rule", "alpha", "seed", "class", "alarm"])  # fmt: skip
        w = w[(w["rule"] == "track") & (w["alpha"].round(6) == 0.05) & (w["seed"] == 0)
              & (w["class"] == 0)]  # fmt: skip
        for meth in out:
            g = w[w["method"] == meth]["alarm"].astype(bool)
            out[meth][0] += int(g.sum())
            out[meth][1] += len(g)
            found = found or len(g) > 0
    if not found:
        return None
    return {k: 1 - (1 - a / n) ** HORIZON for k, (a, n) in out.items() if n}


def breach_share(root: Path) -> tuple[int, int] | None:
    """Breached and determined TEST windows over the evaluable strata of one run."""
    summ = load_json(root / "summary.json")
    if not summ:
        return None
    breached = determined = 0
    for tag, v in summ["strata"].items():
        wp = root / tag / "windows.parquet"
        if "not_evaluable" in v or not wp.exists():
            continue
        # p95 and n are properties of the window, the same under every detector and rule; the
        # labels-only variant keeps the truth's apart from what the detectors saw
        cols = set(pq.read_schema(wp).names)
        p95, n = ("p95_truth", "n_truth") if "p95_truth" in cols else ("p95", "n")
        w = pd.read_parquet(wp, columns=["run_id", "index", p95, n])
        w = w.drop_duplicates(["run_id", "index"]).rename(columns={p95: "p95", n: "n"})
        test_runs = set((load_json(root / tag / "meta.json") or {}).get("splits", {})
                        .get("test", []))  # fmt: skip
        w = w[w["run_id"].isin(test_runs) & (w["n"] >= N_MIN)]
        determined += len(w)
        breached += int((w["p95"] > v["slo_s"]).sum())
    return (breached, determined) if determined else None


def benchmarks() -> None:
    """The platform's benchmark figures, from the third harness only (review 04: the first
    harness measured an uncommitted tree; its HTTP burst is not a capacity figure)."""
    d = RES / "bench-ops" / "v3"
    meta = load_json(d / "meta.json")
    if not meta or meta.get("dirty"):
        return
    m("BOCommit", meta["commit"][:7])
    eng = load_json(d / "engine.json")
    if eng:
        rates = [1e6 / r["ingest_us_per_event"]["median"] for r in eng if r["streams"] >= 10]
        m("BOEventsMin", num(min(rates) / 1e6, 2))
        m("BOEventsMax", num(max(rates) / 1e6, 2))
        big = max(eng, key=lambda r: r["streams"])
        m("BOStateKB", integer(big["state_bytes_per_stream"]["median"] / 1000))
        m("BOCloseMs", num(big["close_us_per_stream"]["median"] / 1000, 2))
        m("BOCloseAllS", num(big["close_s"]["median"], 2))
        m("BOMaxStreams", integer(big["streams"]))
    close = load_json(d / "close.json")
    if close:
        top = max((r for r in close if r["slow_streams"] == 0),
                  key=lambda r: r["requests_per_stream_per_window"])  # fmt: skip
        m("BOClosePerRequestUs", num(top["close_us_per_request"]["median"], 1))
        m("BOCloseRequestsPerWindow", integer(top["requests_per_stream_per_window"]))
    ck = load_json(d / "ckpt.json")
    if ck:
        by = {r["streams"]: r for r in ck}
        if 1000 in by:
            m("BOCkptThousandS", num(by[1000]["save"]["seconds"], 1))
        top_n = max(by)
        m("BOCkptMaxS", num(by[top_n]["save"]["seconds"], 1))
        m("BOCkptMaxStreams", integer(top_n))
    st = load_json(d / "stall.json")
    if st:  # the stream bound with traffic, closes, checkpoints and a backup (AUDIT_V3 I40)
        m("BOStallStreams", integer(st["streams"]))
        m("BOStallRate", integer(st["offered_req_per_s"]))
        m("BOStallCkptS", num(st["checkpoint_s_mean"], 2))
        m("BOStallCkptMB", integer((st["checkpoint_bytes"] or 0) / 1e6))
        m("BOStallWorstS", num(st["healthz_ms"]["max"] / 1000, 2))
    half = load_json(RES / "bench-ops" / "v3-stall-1000" / "stall.json")
    half_meta = load_json(RES / "bench-ops" / "v3-stall-1000" / "meta.json")
    if half and half_meta and not half_meta.get("dirty"):
        m("BOStallHalfStreams", integer(half["streams"]))
        m("BOStallHalfWorstS", num(half["healthz_ms"]["max"] / 1000, 2))
        m("BOStallHalfCkptS", num(half["checkpoint_s_mean"], 2))
    sus = load_json(d / "sustained.json")
    if sus:
        ok = [r for r in sus if all(r["pass"].values())]
        if ok:
            best = max(ok, key=lambda r: r["offered_req_per_s"])
            m("BOSustainedRate", integer(best["offered_req_per_s"]))
            m("BOSustainedMinutes", integer(best["elapsed_s"] / 60))


def e1() -> None:
    rep = load_json(RES / "experiments" / "e1" / "report.json")
    if not rep:
        return
    names = {"A0": "None", "A1": "Conv", "A2": "SIT", "A3": "Both"}
    m("EOneEpisodes", integer(len(rep["episodes"])))
    if "conventional_alert_firings" in rep:
        m("EOneConvFired", integer(rep["conventional_alert_firings"]))
    for arm, a in rep["arms"].items():
        k = "EOne" + names[arm]
        if a["episodes"]:
            m(k + "Episodes", integer(a["episodes"]))
            m(k + "BadMean", num(a["bad_ttft_mean"], 1))
            m(k + "BadMin", integer(a["bad_ttft_range"][0]))
            m(k + "BadMax", integer(a["bad_ttft_range"][1]))
            m(k + "Mitigated", integer(a["mitigated"]))
            if a["seconds_to_mitigation_mean"] is not None:
                m(k + "MitigationS", integer(a["seconds_to_mitigation_mean"]))
            m(k + "QuietWarnings", integer(a["sit_warnings_in_quiet"]))
    check = load_json(RES / "experiments" / "e1" / "check-k4-rate0.8.json")
    if check:
        m("EOneCheckMaxP", num(check["max_window_p95_ttft"], 2))
    outs = RES / "experiments" / "e1" / "outputs-eval.ndjson"
    if outs.exists():  # post hoc (review 03, M6; AUDIT_V3 I48): time before the model server
        worst: tuple[float, float] | None = None
        for line in outs.read_text().splitlines():
            r = json.loads(line)
            if r.get("type") != "WindowRecord" or r.get("stream") != "chat/stable":
                continue
            lat = r.get("latency") or {}
            t95 = ((lat.get("ttft") or {}).get("q") or {}).get("0.95")
            q95 = ((lat.get("queue") or {}).get("q") or {}).get("0.95")
            if t95 is None or q95 is None or t95 != t95 or q95 != q95:
                continue
            if worst is None or t95 > worst[0]:
                worst = (float(t95), float(q95))
        if worst is not None:
            m("EOneWorstTTFT", num(worst[0], 2))
            m("EOneWorstQueueP", num(worst[1], 2))
    e1_tracker()


def e1_tracker() -> None:
    """Why E1's SIT arm could not alarm (final review 08): the tracker started at the top of its
    range, where a clipped score never exceeds the threshold, and stayed near it."""
    root = RES / "experiments" / "e1"
    bundle = load_json(root / "detector.bundle")
    export = load_json(root / "export.json")
    outs = root / "outputs-eval.ndjson"
    if not bundle or not outs.exists():
        return
    cal = bundle["calibrator"]
    lo, hi, tau0 = float(cal["lo"]), float(cal["hi"]), float(cal["tau"])
    if export:
        m("EOneCalWindows", integer(export["cal"]["windows"]))
    m("EOneTauStartsAtTop", "yes" if tau0 >= hi else "no")
    taus, gaps, alarms = [], [], 0
    for line in outs.read_text().splitlines():
        r = json.loads(line)
        if r.get("type") != "WindowRecord" or r.get("threshold") is None:
            continue
        taus.append(float(r["threshold"]))
        sc = r.get("score")
        if sc is not None and sc == sc:
            gaps.append(float(r["threshold"]) - float(sc))
        alarms += bool(r.get("alarm"))
    if taus:
        m("EOneEvalWindows", integer(len(taus)))
        m("EOneTauFallPct", pct((hi - min(taus)) / (hi - lo)))
        m("EOneSITAlarms", integer(alarms))
    if gaps:
        m("EOneMinGap", num(min(gaps), 3))


def drills() -> None:
    """The drill records (``results/drills/<drill>/summary.json``; superseded runs are not
    counted) against the expectations the harness checks (``scripts/drills/drill.py``)."""
    import statistics
    import sys

    sys.path.insert(0, str(REPO / "scripts" / "drills"))
    from drill import EXPECT  # the expectations set before the drills ran

    rows = [json.loads(p.read_text()) for p in sorted((RES / "drills").glob("*/summary.json"))]
    if not rows:
        return
    m("DRRun", integer(len(rows)))
    m("DRPassed", integer(sum(s.get("verdict") == "pass" for s in rows)))
    want_alert = [s for s in rows if EXPECT.get(s["scenario"], {}).get("alerts_any")]
    m("DRExpectAlert", integer(len(want_alert)))
    m("DRExpectedAlertSeen", integer(sum(
        not any(u.startswith("none of the expected alerts") for u in s["unmet_expectations"])
        for s in want_alert)))  # fmt: skip
    f = [s["seconds_from_fault_start"] for s in rows]
    det = [min(x for x in (r.get("conventional_alert"), r.get("sit_alert"), r.get("incident"))
               if x is not None)
           for r in f if any(r.get(k) is not None for k in ("conventional_alert", "sit_alert"))]  # fmt: skip
    m("DRDetected", integer(len(det)))
    if det:
        m("DRDetectMedianS", integer(round(statistics.median(det))))
    on_purpose = {n for n, e in EXPECT.items()
                  if e.get("failed_action") or e.get("rolled_back") or e.get("interrupted")}  # fmt: skip
    m("DRFailedActions", integer(sum(len(s["failed_actions"]) for s in rows)))
    m("DRFailedActionsOnPurpose", integer(sum(len(s["failed_actions"]) for s in rows
                                              if s["scenario"] in on_purpose)))  # fmt: skip
    m("DRFalsePositives", integer(sum(len(s["false_positive_alerts"]) for s in rows)))
    applied = [r["mitigation"] for r in f if r.get("mitigation") is not None]
    m("DRMitigated", integer(len(applied)))
    m("DRRolledBack", integer(sum(any(a.get("event") == "rolled_back" for a in s.get("actions", []))
                                  for s in rows)))  # fmt: skip

    def undone_in_fault(s: dict[str, Any]) -> bool:  # the change was reverted while it mattered
        from datetime import datetime

        def ts(x: str) -> float:
            return datetime.fromisoformat(x.replace("Z", "+00:00")).timestamp()

        t0, t1 = ts(s["fault_start"]), ts(s["fault_end"])
        return any(a.get("event") == "drift" and t0 <= float(a.get("wall", 0)) <= t1
                   for a in s.get("actions", []))  # fmt: skip

    m("DRMitigationUndone", integer(sum(undone_in_fault(s) for s in rows
                                        if s["seconds_from_fault_start"].get("mitigation")
                                        is not None)))  # fmt: skip
    # Runs set aside are not counted above, but what they found stays visible (final review 08,
    # round 2): how many there are, and the false positives and reverted mitigations they saw.
    aside = [p for p in sorted((RES / "drills" / "superseded").iterdir()) if p.is_dir()]
    m("DRSetAside", integer(len(aside)))
    recs = [json.loads((p / "summary.json").read_text()) for p in aside
            if (p / "summary.json").exists()]  # fmt: skip
    m("DRSetAsideRecorded", integer(len(recs)))
    m("DRSetAsideFalsePositives", integer(sum(len(s["false_positive_alerts"]) for s in recs)))
    m("DRSetAsideMitigationUndone", integer(sum(
        undone_in_fault(s) for s in recs
        if s["seconds_from_fault_start"].get("mitigation") is not None)))  # fmt: skip
    counted = {s["scenario"] for s in rows}
    m("DRSetAsideNoRerun", integer(sum(s["scenario"] not in counted for s in recs)))


def main() -> None:
    GEN.mkdir(parents=True, exist_ok=True)
    missing_ttft()
    perrun_bounds()
    benchmarks()
    e1()
    drills()
    lines = ["% Generated by experiments/make_tables_v3.py from results/. Do not edit."]
    lines += [f"\\newcommand{{\\{k}}}{{{v}}}" for k, v in sorted(macros.items())]
    (GEN / "numbers_v3.tex").write_text("\n".join(lines) + "\n")
    print(f"{len(macros)} macros")
    for k, v in sorted(macros.items()):
        print(f"  {k} = {v}")


if __name__ == "__main__":
    main()
