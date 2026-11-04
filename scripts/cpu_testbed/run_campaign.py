"""Run the pre-registered CPU-testbed campaign (docs/PROTOCOL.md, section 3).

Runs execute one at a time, in the order listed, because the split is by time. Each run writes
to ``data/testbed/<campaign>/<run_id>/``. Re-running skips runs whose ``manifest.json`` exists,
so an interrupted campaign can resume.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]

# (run_id, seed, trace, rate req/s, split, model): "base" is --model, "shift" is --shift-model.
# The shift runs replaced the code-trace runs in deviation D4 (docs/DEVIATIONS.md).
RUNS: list[tuple[str, int, str, float, str, str]] = (
    [(f"conv-{i:02d}", i, "conv", 2.5, "train", "base") for i in range(1, 5)]
    + [(f"conv-{i:02d}", i, "conv", 2.5, "cal_a", "base") for i in range(5, 7)]
    + [(f"conv-{i:02d}", i, "conv", 2.5, "cal_b", "base") for i in range(7, 9)]
    + [(f"conv-{i:02d}", i, "conv", 2.5, "test", "base") for i in range(9, 17)]
    + [("shift-01", 101, "conv", 1.8, "shift_cal", "shift")]
    + [(f"shift-{i:02d}", 100 + i, "conv", 1.8, "shift_test", "shift") for i in range(2, 5)]
    # Deviation D5: a held-out replication set, run last so it is also the latest in time.
    + [(f"conv-{i:02d}", i, "conv", 2.5, "replication", "base") for i in range(17, 25)]
)

COMMON = {"duration": 1200, "length_scale": 32, "parallel": 8, "threads": 2, "workers": 1}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--campaign", default="campaign-2026-11")
    ap.add_argument("--model", required=True, help="model of the main runs")
    ap.add_argument("--shift-model", required=True, help="model of the SHIFT runs (H4)")
    ap.add_argument("--server-bin", required=True)
    ap.add_argument("--llama-dir", required=True)
    ap.add_argument("--only", nargs="*", help="run ids to execute (default: all)")
    a = ap.parse_args()
    out = REPO / "data" / "testbed" / a.campaign
    out.mkdir(parents=True, exist_ok=True)
    (out / "campaign.json").write_text(
        json.dumps(
            {
                "runs": [
                    {
                        "run_id": r,
                        "seed": s,
                        "trace": t,
                        "rate": q,
                        "split": sp,
                        "model": Path(a.model if m == "base" else a.shift_model).name,
                    }
                    for r, s, t, q, sp, m in RUNS
                ],
                **COMMON,
            },
            indent=1,
        )
    )
    for run_id, seed, trace, rate, split, model in RUNS:
        if a.only and run_id not in a.only:
            continue
        if (out / run_id / "manifest.json").exists():
            print(f"skip {run_id} (done)", flush=True)
            continue
        if (out / run_id).exists():
            # A crashed attempt: keep it for the record and retry under a suffixed id.
            (out / run_id).rename(out / f"{run_id}.failed-{int(time.time())}")
        cmd = [
            sys.executable,
            str(HERE / "run_one.py"),
            "--run-id",
            run_id,
            "--seed",
            str(seed),
            "--trace",
            trace,
            "--rate",
            str(rate),
            "--duration",
            str(COMMON["duration"]),
            "--length-scale",
            str(COMMON["length_scale"]),
            "--parallel",
            str(COMMON["parallel"]),
            "--threads",
            str(COMMON["threads"]),
            "--workers",
            str(COMMON["workers"]),
            "--model",
            a.model if model == "base" else a.shift_model,
            "--server-bin",
            a.server_bin,
            "--llama-dir",
            a.llama_dir,
            "--out-dir",
            str(out),
        ]
        t = time.time()
        print(f"start {run_id} split={split} at {time.strftime('%H:%M:%S')}", flush=True)
        subprocess.run(cmd, check=False)
        print(f"end {run_id} after {time.time() - t:.0f}s", flush=True)


if __name__ == "__main__":
    main()
