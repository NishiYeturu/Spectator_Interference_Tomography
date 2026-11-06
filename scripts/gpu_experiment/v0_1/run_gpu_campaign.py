"""v0.1 (superseded by matrix.py and run_cell.py; kept for the record, not maintained). Pre-registered GPU replication campaign (same splits as the CPU testbed).

Rates must be re-sized on the target GPU with a short pilot (quiet utilisation near 75%), and the
chosen rates recorded in docs/DEVIATIONS.md before the first evaluation run.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]  # moved into scripts/gpu_experiment/v0_1/


def plan(rate_conv: float, rate_code: float, minimum: bool) -> list[dict[str, object]]:
    if minimum:  # minimum viable run: 2 train, 1 cal-a, 1 cal-b, 2 test
        layout = [("train", 2), ("cal_a", 1), ("cal_b", 1), ("test", 2)]
        runs, i = [], 1
        for split, n in layout:
            for _ in range(n):
                runs.append(
                    {
                        "run_id": f"gconv-{i:02d}",
                        "seed": 200 + i,
                        "trace": "conv",
                        "rate": rate_conv,
                        "split": split,
                    }
                )
                i += 1
        return runs
    runs = []
    layout = [("train", 4), ("cal_a", 2), ("cal_b", 2), ("test", 8)]
    i = 1
    for split, n in layout:
        for _ in range(n):
            runs.append(
                {
                    "run_id": f"gconv-{i:02d}",
                    "seed": 200 + i,
                    "trace": "conv",
                    "rate": rate_conv,
                    "split": split,
                }
            )
            i += 1
    runs.append(
        {
            "run_id": "gcode-01",
            "seed": 301,
            "trace": "code",
            "rate": rate_code,
            "split": "shift_cal",
        }
    )
    for j in range(2, 5):
        runs.append(
            {
                "run_id": f"gcode-{j:02d}",
                "seed": 300 + j,
                "trace": "code",
                "rate": rate_code,
                "split": "shift_test",
            }
        )
    return runs


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--rate-conv", type=float, required=True)
    ap.add_argument("--rate-code", type=float, required=True)
    ap.add_argument("--model", default="Qwen/Qwen2.5-7B-Instruct")
    ap.add_argument("--minimum", action="store_true", help="6-run minimum viable campaign")
    ap.add_argument("--campaign", default="gpu-campaign")
    a = ap.parse_args()
    out = REPO / "data" / "testbed" / a.campaign
    out.mkdir(parents=True, exist_ok=True)
    runs = plan(a.rate_conv, a.rate_code, a.minimum)
    (out / "campaign.json").write_text(json.dumps({"runs": runs, "model": a.model}, indent=1))
    for r in runs:
        if (out / str(r["run_id"]) / "manifest.json").exists():
            continue
        subprocess.run(
            [
                sys.executable,
                str(HERE / "run_one_gpu.py"),
                "--run-id",
                str(r["run_id"]),
                "--seed",
                str(r["seed"]),
                "--trace",
                str(r["trace"]),
                "--rate",
                str(r["rate"]),
                "--model",
                a.model,
                "--out-dir",
                str(out),
            ],
            check=False,
        )


if __name__ == "__main__":
    main()
