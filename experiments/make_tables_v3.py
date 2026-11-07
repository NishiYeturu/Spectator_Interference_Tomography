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

from experiments.data import N_MIN, REPO
from experiments.make_tables_v2 import integer, load_json, num, pct, pval

RES = REPO / "results"
GEN = REPO / "paper" / "generated"
macros: dict[str, str] = {}


def m(name: str, value: Any) -> None:
    if not name.isalpha():
        raise ValueError(f"macro names must be letters only: {name}")
    macros[name] = str(value)


def missing_ttft() -> None:
    """The one-year trace with requests without a TTFT counted as slow (post hoc)."""
    root = RES / "production" / "chutes" / "test-missing-deadline"
    eq = load_json(root / "equivalence.json")
    if eq:
        p = eq["pooled"]
        m("CUMDEligible", integer(p["n"]))
        m("CUMDOnlyForecast", integer(p["only_forecast"]))
        m("CUMDOnlyLevel", integer(p["only_level"]))
        m("CUMDRecallForecast", pct(p["recall_forecast"]))
        m("CUMDRecallLevel", pct(p["recall_level"]))
        m("CUMDMcNemarP", pval(p["mcnemar_p"]))
        m("CUMDUpper", pct(p["upper95_p_only_forecast"]))
    day = load_json(root / "day_level.json")
    if day and "primary" in day:
        d = day["primary"]
        if d.get("theta_upper95") is not None:
            m("CUMDDayUpper", pct(d["theta_upper95"]))
        if d.get("days") is not None:
            m("CUMDDays", integer(d["days"]))
    summ = load_json(root / "summary.json")
    if summ:
        m("CUMDNotEvaluable", integer(sum("not_evaluable" in v for v in summ["strata"].values())))
    for prefix, folder in (("CUMD", root), ("CUReg", RES / "production" / "chutes" / "test")):
        got = breach_share(folder)
        if got is not None:
            m(prefix + "BreachShare", pct(got[0] / got[1]))
            m(prefix + "Determined", integer(got[1]))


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
        # p95 and n are properties of the window, the same under every detector and rule
        w = pd.read_parquet(wp, columns=["run_id", "index", "p95", "n"])
        w = w.drop_duplicates(["run_id", "index"])
        test_runs = set((load_json(root / tag / "meta.json") or {}).get("splits", {})
                        .get("test", []))  # fmt: skip
        w = w[w["run_id"].isin(test_runs) & (w["n"] >= N_MIN)]
        determined += len(w)
        breached += int((w["p95"] > v["slo_s"]).sum())
    return (breached, determined) if determined else None


def benchmarks() -> None:
    eng = load_json(RES / "bench-ops" / "engine_scaling.json")
    if eng:
        rates = [r["ingest_events_per_s"] for r in eng if r["streams"] >= 10]
        m("BOEventsMin", num(min(rates) / 1e6, 1))
        m("BOEventsMax", num(max(rates) / 1e6, 1))
        big = max(eng, key=lambda r: r["streams"])
        m("BOStateKB", integer(big["state_bytes_per_stream"] / 1000))
        m("BOCloseMs", num(big["advance_us_per_stream"] / 1000, 2))
        m("BOCloseAllS", num(big["advance_s_median"], 1))
        m("BOMaxStreams", integer(big["streams"]))
    ck = load_json(RES / "bench-ops" / "checkpoints.json")
    if ck:
        by = {r["streams"]: r for r in ck}
        if 1000 in by:
            m("BOCkptThousandS", num(by[1000]["save_s_median"], 1))
        top = max(by)
        m("BOCkptMaxS", num(by[top]["save_s_median"], 1))
    http = load_json(RES / "bench-ops" / "service_ingest.json")
    if http:
        always = next((r for r in http if r["fsync"] == "always"), None)
        if always:
            m("BOHttpRequests", integer(always["requests_per_s"]))
            m("BOHttpAckPNinetyNine", integer(always["ack_ms"]["p99"]))


def e1() -> None:
    rep = load_json(RES / "experiments" / "e1" / "report.json")
    if not rep:
        return
    names = {"A0": "None", "A1": "Conv", "A2": "SIT", "A3": "Both"}
    m("EOneEpisodes", integer(len(rep["episodes"])))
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


def drills() -> None:
    rows = []
    for p in sorted((RES / "drills").glob("*/summary.json")):
        s = json.loads(p.read_text())
        rows.append(s)
    if not rows:
        return
    m("DRRun", integer(len(rows)))
    m("DRPassed", integer(sum(s.get("verdict") == "pass" for s in rows)))
    f = [s["seconds_from_fault_start"] for s in rows]
    det = [min(x for x in (r.get("conventional_alert"), r.get("sit_alert"), r.get("incident"))
               if x is not None)
           for r in f if any(r.get(k) is not None for k in ("conventional_alert", "sit_alert"))]  # fmt: skip
    m("DRDetected", integer(len(det)))
    if det:
        m("DRDetectMedianS", integer(sorted(det)[len(det) // 2]))
    m("DRFailedActions", integer(sum(len(s["failed_actions"]) for s in rows)))
    m("DRFalsePositives", integer(sum(len(s["false_positive_alerts"]) for s in rows)))
    applied = [r["mitigation"] for r in f if r.get("mitigation") is not None]
    m("DRMitigated", integer(len(applied)))


def main() -> None:
    GEN.mkdir(parents=True, exist_ok=True)
    missing_ttft()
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
