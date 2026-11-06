"""Measure a serving engine's capacity in requests per second (GPU study, pilot step P2).

    python scripts/gpu_experiment/capacity.py --url http://HOST:8000/v1/completions \
        --model MODEL --out data/testbed/gpu-capacity/vllm-small [--start-rps 1 --factor 1.25]

The plan of every GPU run sets its arrival rate as a share of this capacity, so it is measured,
not assumed, once per (engine, model, GPU) before anything is registered. The engine must already
be running (start it as ``engines.EngineConfig(...).command()`` prints, warm it up) and nothing
else may load the GPU.

Procedure (``docs/PROTOCOL_GPU_PILOT.md``, P2). Steady arrivals from the baseline source (the
Azure 2023 conversation trace, the same request sizes and caps as the plan) at rates
``r_k = start_rps * factor**k``, one step of ``step_s`` seconds per rate, with the first
``warm_s`` seconds of each step not scored. For each step: the offered rate, the throughput (ok
completions inside the scored part per second), the p95 TTFT of ok requests sent in the scored
part, and the share of requests in the scored part that did not end ``ok``. The probe stops at
the first step that (a) has a p95 TTFT above ``ttft_factor`` times the first step's, (b) has a
throughput below ``min_gain`` times the previous step's, or (c) has an error share above
``max_error_share``; the capacity is the offered rate of the step before it. If the first step
already stops, the start rate is too high and the probe fails rather than guess; if no step stops
within ``max_steps``, it fails too. Writes ``steps.csv``, ``capacity.json`` and every step's
``requests.csv`` under ``--out``.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from arrivals import build_plan  # noqa: E402
from openai_loadgen import drive  # noqa: E402


def step_metrics(df: pd.DataFrame, t0: float, step_s: float, warm_s: float) -> dict[str, float]:
    """Scored-part metrics of one step's ``requests.csv`` (times are wall-clock seconds)."""
    lo, hi = t0 + warm_s, t0 + step_s
    sent = df[(df["t_sched"] >= lo) & (df["t_sched"] < hi)]
    ok = sent[sent["status"] == "ok"]
    done = df[(df["status"] == "ok") & (df["t_done"] >= lo) & (df["t_done"] < hi)]
    ttft = ok["ttft_ms"].to_numpy(float)
    return {
        "scored_requests": len(sent),
        "throughput_rps": len(done) / (step_s - warm_s),
        "p95_ttft_ms": float(np.quantile(ttft, 0.95)) if len(ttft) else math.nan,
        "error_share": float((sent["status"] != "ok").mean()) if len(sent) else math.nan,
    }


def stop_reason(
    k: int, m: dict[str, float], first: dict[str, float], prev: dict[str, float] | None,
    ttft_factor: float, min_gain: float, max_error_share: float,
) -> str | None:  # fmt: skip
    if not m["scored_requests"] or not math.isfinite(m["p95_ttft_ms"]):
        return "no scored ok request"
    if m["error_share"] > max_error_share:
        return f"error share {m['error_share']:.3f} > {max_error_share}"
    if k > 0 and m["p95_ttft_ms"] > ttft_factor * first["p95_ttft_ms"]:
        return f"p95 TTFT {m['p95_ttft_ms']:.0f} ms > {ttft_factor} x first step"
    if prev is not None and m["throughput_rps"] < min_gain * prev["throughput_rps"]:
        return f"throughput {m['throughput_rps']:.2f} < {min_gain} x previous step"
    return None


def probe(a: argparse.Namespace) -> dict[str, Any]:
    a.out.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, Any]] = []
    first: dict[str, float] | None = None
    prev: dict[str, float] | None = None
    for k in range(a.max_steps):
        rate = a.start_rps * a.factor**k
        cell = {"cell": "capacity", "source": "azure-2023-conv", "profile": "steady",
                "utilization": 1.0, "duration_s": a.step_s, "seed": a.seed + k,
                "max_out": a.max_out}  # fmt: skip
        plan, _ = build_plan(cell, rate)
        t0 = time.time() + 1.0
        out = a.out / f"step-{k:02d}" / "requests.csv"
        out.parent.mkdir(parents=True, exist_ok=True)
        asyncio.run(drive(plan, a.url, a.model, t0, out, a.seed + k, a.timeout))
        m = step_metrics(pd.read_csv(out), t0, a.step_s, a.warm_s)
        first = first or m
        reason = stop_reason(k, m, first, prev, a.ttft_factor, a.min_gain, a.max_error_share)
        rows.append({"step": k, "offered_rps": rate, **m, "stop": reason or ""})
        print(json.dumps(rows[-1]), flush=True)
        if reason:
            break
        prev = m
    steps = pd.DataFrame(rows)
    steps.to_csv(a.out / "steps.csv", index=False)
    last = rows[-1]
    if not last["stop"]:
        raise SystemExit(f"no stop within {a.max_steps} steps: raise --start-rps or --factor")
    if last["step"] == 0:
        raise SystemExit(f"the first step already stops ({last['stop']}): lower --start-rps")
    good = rows[-2]
    res = {
        "capacity_rps": good["offered_rps"],
        "throughput_at_capacity_rps": good["throughput_rps"],
        "p95_ttft_at_capacity_ms": good["p95_ttft_ms"],
        "stopped_at_step": last["step"],
        "stop_reason": last["stop"],
        "rule": {
            "ttft_factor": a.ttft_factor,
            "min_gain": a.min_gain,
            "max_error_share": a.max_error_share,
            "step_s": a.step_s,
            "warm_s": a.warm_s,
            "start_rps": a.start_rps,
            "factor": a.factor,
        },
        "url": a.url,
        "model": a.model,
        "source": "azure-2023-conv, steady",
    }
    (a.out / "capacity.json").write_text(json.dumps(res, indent=1))
    return res


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--url", required=True)
    ap.add_argument("--model", required=True, help="model name as served")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--start-rps", type=float, default=1.0)
    ap.add_argument("--factor", type=float, default=1.25)
    ap.add_argument("--step-s", type=float, default=180.0)
    ap.add_argument("--warm-s", type=float, default=30.0)
    ap.add_argument("--max-steps", type=int, default=30)
    ap.add_argument("--ttft-factor", type=float, default=3.0)
    ap.add_argument("--min-gain", type=float, default=1.05)
    ap.add_argument("--max-error-share", type=float, default=0.01)
    ap.add_argument("--max-out", type=int, default=1024, help="output-token cap, as in the plan")
    ap.add_argument("--timeout", type=float, default=120.0)
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args(argv)
    if not (a.start_rps > 0 and a.factor > 1 and 0 < a.warm_s < a.step_s):
        ap.error("need start-rps > 0, factor > 1 and 0 < warm-s < step-s")
    print(json.dumps(probe(a)))


if __name__ == "__main__":
    main()
