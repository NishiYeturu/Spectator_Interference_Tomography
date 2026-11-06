"""Coding-agent trace: what each day of each analysed model looked like (descriptive, post hoc).

Written after the registered TEST run, to describe the regimes the detectors met: one model's
TEST Friday was mostly above its SLO. For each model of the registered analyses and each UTC day
of observation it reports the calls, the error share, the median and 95th percentile of the
end-to-end duration of successful calls, their median prompt and completion tokens and the
median duration per completion token. For the two 15 s strata it adds the determined windows and
the share of them whose p95 is above the stratum's registered SLO. These are descriptions, not
tests, and say nothing about causes: end-to-end duration mixes service speed with response
length.

    python -m experiments.production.ghcp_days      # writes results/production/ghcp/days.csv
"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd

from experiments.data import N_MIN, REPO
from experiments.production.ghcp import (
    DATES,
    DAY_S,
    RAW,
    SPLIT_OF_DATE,
    T_END,
    T_FIRST,
    date_of,
    stratum_runs,
    to_records,
)

RES = REPO / "results" / "production" / "ghcp"
OUT = RES / "days.csv"
#: The nine models of the registered 60 s analysis; A and B are the 15 s primary strata.
MODELS = tuple(f"Model {c}" for c in "ABCDEFGHI")
PRIMARY = ("Model A", "Model B")
COLS = ["t_obs", "latency_s", "model", "result", "status_code", "prompt_tokens",
        "completion_tokens"]  # fmt: skip


def breach_share(calls: pd.DataFrame, model: str) -> dict[str, tuple[int, float]]:
    """Per UTC day: determined 15 s windows and the share whose p95 is above the SLO."""
    meta = json.loads((RES / "test" / f"ghcp-{model.replace(' ', '-')}" / "meta.json").read_text())
    slo = float(meta["slo_s"])
    g = calls[calls["model"] == model].assign(session="").reset_index(drop=True)
    out = {}
    for run in stratum_runs(to_records(g), model, width=15.0):
        det = run.series.n >= N_MIN
        p95 = run.series.quantile(0.95)
        out[str(run.extra["date"])] = (int(det.sum()), float((p95[det] > slo).mean()))
    return out


def main() -> None:
    frames = []
    for d in DATES:
        f = pd.read_parquet(RAW / "calls_all" / f"date={d}.parquet", columns=COLS)
        frames.append(f[f["model"].isin(MODELS)])
    calls = pd.concat(frames, ignore_index=True)
    calls = calls[(calls["t_obs"] >= T_FIRST) & (calls["t_obs"] < T_END)].reset_index(drop=True)
    day = np.floor((calls["t_obs"].to_numpy(float) - T_FIRST) / DAY_S).astype(np.int64)
    calls["date"] = np.array([date_of(T_FIRST + DAY_S * k) for k in range(len(DATES))])[day]
    ok = (calls["result"] == "Success") & (calls["status_code"] == "OK") & (calls["latency_s"] > 0)
    calls["ok"] = ok
    shares = {m: breach_share(calls, m) for m in PRIMARY}
    rows = []
    for (model, date), g in calls.groupby(["model", "date"], sort=True):
        s = g[g["ok"]]
        lat = s["latency_s"].to_numpy(float)
        comp = s["completion_tokens"].to_numpy(float)
        prompt = s["prompt_tokens"].to_numpy(float)
        per_tok = lat[comp > 0] / comp[comp > 0]
        det, share = shares.get(model, {}).get(date, (np.nan, np.nan))
        rows.append({
            "model": model, "date": date, "split": SPLIT_OF_DATE.get(date, ""),
            "calls": len(g), "error_share": 1.0 - len(s) / len(g),
            "p50_s": float(np.median(lat)) if len(lat) else np.nan,
            "p95_s": float(np.quantile(lat, 0.95)) if len(lat) else np.nan,
            "p50_prompt_tokens": float(np.nanmedian(prompt)) if len(prompt) else np.nan,
            "p50_completion_tokens": float(np.nanmedian(comp)) if len(comp) else np.nan,
            "p50_ms_per_completion_token": 1000.0 * float(np.median(per_tok)) if len(per_tok) else np.nan,
            "determined_15s": det, "share_p95_above_slo_15s": share,
        })  # fmt: skip
    out = pd.DataFrame(rows)
    out.to_csv(OUT, index=False, float_format="%.4g")
    with pd.option_context("display.width", 200, "display.max_columns", 20):
        print(out[out["model"].isin(PRIMARY)].to_string(index=False))


if __name__ == "__main__":
    main()
