"""Production-workload replay plans from BurstGPT arrivals (Mode B of the BurstGPT study).

    python scripts/gpu_experiment/replay_plan.py --csv data/external/burstgpt/BurstGPT_3.csv \
        --start-day 80 --duration 1200 --target-rps 4.0 --out plan.jsonl

A contiguous segment of real arrivals (submission times and token counts) is cut from the trace
and turned into the load generator's request plan. Every transformation is recorded next to the
plan (``plan.jsonl.transform.json``) because each one changes offered load:

- **time compression**: the segment is the shortest stretch starting at ``start-day`` that holds
  ``target-rps x duration`` requests, compressed (or stretched) by the factor that maps it onto
  ``duration`` seconds. Burstiness *within* the segment (inter-arrival ratios) is preserved
  exactly; the absolute rate is not.
- **length caps**: request and response tokens are capped at the engine's limits (``max_in``,
  ``max_out``) and floored at 1; the number of capped requests is recorded, because caps shorten
  exactly the long requests that drive tails.
- **failures**: requests with zero response tokens (the trace's failures) are kept with one
  output token, so that arrivals are unchanged; their share is recorded.

Replayed latencies are measurements of our server under these arrivals, never of the original
service.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd


def build(
    df: pd.DataFrame,
    start_day: float,
    duration_s: float,
    target_rps: float,
    max_in: int = 4096,
    max_out: int = 1024,
    model: str | None = None,
) -> tuple[list[dict], dict]:
    t = df["Timestamp"].to_numpy(float)
    t0 = float(t.min()) + start_day * 86400.0
    sel = df[(df["Timestamp"] >= t0)]
    if model:
        sel = sel[sel["Model"] == model]
    n = int(round(target_rps * duration_s))
    seg = sel.iloc[: n + 1]
    if len(seg) < n + 1:
        raise ValueError("the trace has too few requests after start_day for this plan")
    ts = seg["Timestamp"].to_numpy(float)
    span = float(ts[-1] - ts[0])
    factor = duration_s / span if span > 0 else 1.0
    rin = seg["Request tokens"].to_numpy(int)[:n]
    rout = seg["Response tokens"].to_numpy(int)[:n]
    n_in = np.clip(rin, 1, max_in)
    n_out = np.clip(rout, 1, max_out)
    plan = [
        {"rid": k, "t_offset": float((ts[k] - ts[0]) * factor), "n_in": int(n_in[k]),
         "n_out": int(n_out[k])}
        for k in range(n)
    ]  # fmt: skip
    gaps = np.diff(ts[: n + 1])
    transform = {
        "source": "BurstGPT v2.0 BurstGPT_3.csv",
        "segment_start_s": float(ts[0]),
        "segment_span_s": span,
        "time_factor": factor,
        "requests": n,
        "model_filter": model,
        "capped_in": int((rin > max_in).sum()),
        "capped_out": int((rout > max_out).sum()),
        "zero_response_kept_as_one_token": int((rout == 0).sum()),
        "interarrival_cv": float(gaps.std() / gaps.mean()) if gaps.mean() > 0 else float("nan"),
        "caps": {"max_in": max_in, "max_out": max_out},
    }
    return plan, transform


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--csv", type=Path, required=True)
    ap.add_argument("--start-day", type=float, required=True)
    ap.add_argument("--duration", type=float, default=1200.0)
    ap.add_argument("--target-rps", type=float, required=True)
    ap.add_argument("--model", choices=["ChatGPT", "GPT-4"])
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    df = pd.read_csv(a.csv, usecols=["Timestamp", "Model", "Request tokens", "Response tokens"])
    plan, tr = build(df, a.start_day, a.duration, a.target_rps, model=a.model)
    a.out.write_text("\n".join(json.dumps(r) for r in plan) + "\n")
    Path(str(a.out) + ".transform.json").write_text(json.dumps(tr, indent=1))
    print(json.dumps(tr, indent=1))


if __name__ == "__main__":
    main()
