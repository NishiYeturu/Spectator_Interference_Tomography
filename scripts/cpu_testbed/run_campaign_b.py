"""Run Campaign B on the CPU testbed (docs/PROTOCOL_B.md).

Campaign B repeats the design of the first campaign with a denser interference schedule, so that
each run holds several short, separated disturbances (more independently informative breach
episodes), fresh trace segments (seeds 201 and up, disjoint from the first campaign's 1-24 and
101-104) and new splits. Runs execute one at a time in the order listed, because splits are by
time, and write to ``data/testbed/<campaign>/<run_id>/``. Re-running skips finished runs.

    python scripts/cpu_testbed/run_campaign_b.py --model M --server-bin S --llama-dir L \
        [--only b-01 b-02 ...]

Each run's interference schedule is drawn before the run by ``interferer.make_schedule`` with
the parameters in ``SCHEDULE`` and the run's seed, saved next to the run, and passed to
``run_one.py`` with ``--schedule-file``; the injected episodes are logged as in the first
campaign. Everything else (server, client, trace, request lengths, warm-up) is unchanged.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from dataclasses import asdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))

from interferer import make_schedule  # noqa: E402

#: Interference schedule of Campaign B (PROTOCOL_B.md, section 3): at least five clean windows
#: before every disturbance, shorter plateaus and stronger peaks than the first campaign.
SCHEDULE = {
    "warmup_s": 150.0,
    "mean_gap_s": 105.0,
    "min_gap_s": 75.0,
    "tail_s": 60.0,
    "kinds": ("cpu", "membw"),
    "ramps": (0.0, 15.0, 30.0, 60.0),
    "plateau": (15.0, 45.0),
    "intensity": (0.6, 1.0),
}

#: (run_id, seed, rate req/s, split). CAL-A selects configurations and CAL-B calibrates thresholds,
#: as in the first campaign. The pilot ran before the protocol was committed, only to check that the
#: schedule is feasible; it is excluded from every analysis.
RUNS: list[tuple[str, int, float, str]] = (
    [("b-pilot", 299, 2.5, "pilot")]
    + [(f"b-{i:02d}", 200 + i, 2.5, "train") for i in range(1, 5)]
    + [(f"b-{i:02d}", 200 + i, 2.5, "cal_a") for i in range(5, 8)]
    + [(f"b-{i:02d}", 200 + i, 2.5, "cal_b") for i in range(8, 10)]
    + [(f"b-{i:02d}", 200 + i, 2.5, "test") for i in range(10, 24)]
)

COMMON = {"duration": 1200, "length_scale": 32, "parallel": 8, "threads": 2, "workers": 1}


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--campaign", default="campaign-2026-11b")
    ap.add_argument("--model", required=True)
    ap.add_argument("--server-bin", required=True)
    ap.add_argument("--llama-dir", required=True)
    ap.add_argument("--only", nargs="*", help="run ids to execute (default: all but the pilot)")
    a = ap.parse_args()
    out = REPO / "data" / "testbed" / a.campaign
    out.mkdir(parents=True, exist_ok=True)
    sched_dir = out / "schedules"
    sched_dir.mkdir(exist_ok=True)
    (out / "campaign.json").write_text(
        json.dumps(
            {
                "runs": [
                    {"run_id": r, "seed": s, "trace": "conv", "rate": q, "split": sp}
                    for r, s, q, sp in RUNS
                ],
                "model": Path(a.model).name,
                "schedule": {
                    k: list(v) if isinstance(v, tuple) else v for k, v in SCHEDULE.items()
                },
                **COMMON,
            },
            indent=1,
        )
    )
    for run_id, seed, rate, split in RUNS:
        if a.only is not None and run_id not in a.only:
            continue
        if a.only is None and split == "pilot":
            continue
        if (out / run_id / "manifest.json").exists():
            print(f"skip {run_id} (done)", flush=True)
            continue
        if (out / run_id).exists():
            (out / run_id).rename(out / f"{run_id}.failed-{int(time.time())}")
        sched = make_schedule(seed, COMMON["duration"], **SCHEDULE)  # type: ignore[arg-type]
        sfile = sched_dir / f"{run_id}.json"
        sfile.write_text(json.dumps([asdict(e) for e in sched], indent=1))
        cmd = [
            sys.executable,
            str(HERE / "run_one.py"),
            "--run-id", run_id,
            "--seed", str(seed),
            "--trace", "conv",
            "--rate", str(rate),
            "--duration", str(COMMON["duration"]),
            "--length-scale", str(COMMON["length_scale"]),
            "--parallel", str(COMMON["parallel"]),
            "--threads", str(COMMON["threads"]),
            "--workers", str(COMMON["workers"]),
            "--model", a.model,
            "--server-bin", a.server_bin,
            "--llama-dir", a.llama_dir,
            "--schedule-file", str(sfile),
            "--out-dir", str(out),
        ]  # fmt: skip
        t = time.time()
        print(f"start {run_id} split={split} episodes={len(sched)} at {time.strftime('%H:%M:%S')}",
              flush=True)  # fmt: skip
        subprocess.run(cmd, check=False)
        print(f"end {run_id} after {time.time() - t:.0f}s", flush=True)


if __name__ == "__main__":
    main()
