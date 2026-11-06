"""The current window's p90-p75 spread against its p95, neither smoothed (post hoc, every trace).

Written after an internal review of the pairing in ``spread_vs_static.py``. There the spread-only
detector is SIT-spread as registered: an exponentially weighted average of the spread whose
smoothing constant (0.1-1) and lower quantile (p75 or p50) were selected on CAL-A, and on
FreeInference the selection chose the heaviest smoothing in every stratum. A loss of that detector
could therefore come from its smoothing rather than from what the spread carries. This pairs a
fixed, unsmoothed spread detector (smoothing constant 1, the current window's p90-p75 spread, the
same native rule) with the static p95 threshold, on the registered strata, splits, SLO rules and
window widths of every production analysis, calibrated as registered and tested under per-run
tracking at alpha = 0.05: exact McNemar per analysis, pooled over its strata, with no correction
across analyses, beside both detectors' realized false-alarm rates. The static detector's results
must equal those of the registered runs, which the output lets one check. Exploratory.

    python -m experiments.production.spread_raw   # writes results/production/spread_raw.csv
"""

from __future__ import annotations

from collections.abc import Callable

import pandas as pd

from experiments.data import REPO, Run
from experiments.evaluate import Splits, evaluate, slo_rule
from experiments.production import burstgpt as bg
from experiments.production import freeinference as fi
from experiments.production import ghcp
from experiments.production.run import BG_STRATA, FI_STRATA, GHCP_STRATA, NAMES
from experiments.registry import BY_NAME, Method, _spread, _three_sigma
from experiments.stats import complete_pivot, mcnemar_exact

OUT = REPO / "results" / "production" / "spread_raw.csv"
RAW = Method("spread-raw", [{"ewma": 1.0, "p_lo": 0.75}], _spread, _three_sigma)
STATIC = BY_NAME["static"]
Strata = dict[str, Callable[[], list[Run]]]


def pair(trace: str, analysis: str, strata: Strata, slo_q: float) -> dict[str, object]:
    eps, runs = [], []
    for tag, make_runs in strata.items():
        splits = Splits.from_runs(make_runs(), NAMES)
        slo = slo_rule(splits.train, slo_q)
        try:
            res = evaluate(
                [RAW, STATIC], splits, slo, (0.05,), ("track",), tag=tag, keep_methods=()
            )
        except ValueError as e:  # no normal CAL-B window to calibrate on, as in run.py
            if "calibration score" not in str(e):
                raise
            print(f"{trace} {analysis} {tag}: not evaluable ({e})", flush=True)
            continue
        f = res.frames()
        eps.append(f["episodes"])
        runs.append(f["runs"])
    ep = pd.concat(eps, ignore_index=True)
    ep = ep[ep["eligible"]]
    det = ep.pivot_table(
        index=["dataset", "run_id", "onset"], columns="method", values="early", aggfunc="first"
    )
    complete_pivot(det, ["spread-raw", "static"])
    a, b = det["spread-raw"].astype(bool), det["static"].astype(bool)
    t = mcnemar_exact(a, b)
    r = pd.concat(runs, ignore_index=True)
    fa = {m: g["fa_count"].sum() / g["n_normal"].sum() for m, g in r.groupby("method")}
    row = {
        "trace": trace,
        "analysis": analysis,
        "eligible": len(det),
        "recall_spread": float(a.mean()),
        "recall_static": float(b.mean()),
        "only_spread": t["only_a"],
        "only_static": t["only_b"],
        "both": t["both"],
        "neither": t["neither"],
        "mcnemar_p": t["p"],
        "fa_spread": float(fa["spread-raw"]),
        "fa_static": float(fa["static"]),
    }
    print(row, flush=True)
    return row


def freeinference() -> list[dict[str, object]]:
    rec = fi.load(fi.WEEKS)

    def strata(width: float) -> Strata:
        return {
            f"fi-{m}-{p}": (lambda m=m, p=p: fi.stratum_runs(rec, m, p, width=width))
            for m, p in FI_STRATA
        }

    out = [pair("freeinference", "test", strata(300.0), 0.9)]
    out.append(pair("freeinference", "test-w900", strata(900.0), 0.9))
    out += [pair("freeinference", f"test-q{q:g}", strata(300.0), q) for q in (0.8, 0.95)]
    return out


def burstgpt() -> list[dict[str, object]]:
    raw = bg.read(None)
    t0 = float(raw.attrs["t0"])
    rec = bg.to_records(raw)
    del raw

    def strata(width: float) -> Strata:
        return {
            f"bg-{m}-{lt.split()[0]}": (
                lambda m=m, lt=lt: bg.stratum_runs(rec, t0, m, lt, width=width)
            )
            for m, lt in BG_STRATA
        }

    out = [pair("burstgpt", "test", strata(300.0), 0.9)]
    out.append(pair("burstgpt", "test-w60", strata(60.0), 0.9))
    out += [pair("burstgpt", f"test-q{q:g}", strata(300.0), q) for q in (0.8, 0.95)]
    return out


def coding_agent() -> list[dict[str, object]]:
    calls = ghcp.load(ghcp.DATES, sub="calls_all")
    rec = ghcp.to_records(calls[calls["model"].isin(GHCP_STRATA[60.0])])
    del calls

    def strata(width: float) -> Strata:
        return {
            f"ghcp-{m.replace(' ', '-')}": (lambda m=m: ghcp.stratum_runs(rec, m, width=width))
            for m in GHCP_STRATA[width]
        }

    out = [pair("ghcp", "test", strata(15.0), 0.9)]
    out.append(pair("ghcp", "test-w60", strata(60.0), 0.9))
    out += [pair("ghcp", f"test-q{q:g}", strata(15.0), q) for q in (0.8, 0.95)]
    return out


def one_year() -> list[dict[str, object]]:
    """The one-year trace (Study P4), added in the final pass; needs the local extract."""
    from experiments.production import chutes as cu

    def strata(width: float) -> Strata:
        return {
            tag: (lambda tag=tag: cu.stratum_runs(tag, range(282, cu.TEST_DAYS[1]), width=width))
            for tag, *_rest in cu.STRATA
        }

    out = [pair("chutes", "test", strata(300.0), 0.9)]
    out.append(pair("chutes", "test-w60", strata(60.0), 0.9))
    out += [pair("chutes", f"test-q{q:g}", strata(300.0), q) for q in (0.8, 0.95)]
    return out


def main() -> None:
    import sys

    if sys.argv[1:] == ["chutes"]:  # add or replace the one-year trace's rows only
        old = pd.read_csv(OUT)
        old = old[old["trace"] != "chutes"]
        out = pd.concat([old, pd.DataFrame(one_year())], ignore_index=True)
        out.to_csv(OUT, index=False, float_format="%.4g")
        print(out.to_string(index=False))
        return
    rows = freeinference() + burstgpt() + coding_agent() + one_year()
    out = pd.DataFrame(rows)
    out.to_csv(OUT, index=False, float_format="%.4g")
    with pd.option_context("display.width", 200, "display.max_columns", 20):
        print(out.to_string(index=False))


if __name__ == "__main__":
    main()
