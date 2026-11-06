"""The GPU harness end to end on the CPU stand-in engine: plan, runs, campaign index, analysis.

    python scripts/gpu_experiment/dry_run.py --out-dir /tmp/gpu-dry

The runbook's steps (docs/GPU_EXPERIMENT.md), with the fake engine and time compressed by
``matrix.dry_run_plan`` (``time_scale``; windows, warm-up, timeout and interference shrink alike):

1. the plan: three characterization cells (a sinusoidal rate, overload and recovery, production
   replay from a synthetic file in BurstGPT's format) and four detection runs (TRAIN, CAL-A,
   CAL-B, TEST) with simulated interference (``fake-slow``: the fake engine slows down);
2. every run with ``run_cell.py`` on one host, except the TEST run, which takes the two-host path:
   a server-role process and a client-role process sharing T0, then ``--merge`` (with
   ``--allow-unverified-clock``: a container has no chrony, and the manifest records the override);
   a run whose treatment was not delivered is re-run once with ``--rerun``, as a campaign would,
   which keeps the first attempt under ``attempts/``;
3. a treatment check per run: requests sent per window (``requests.csv``) against the planned
   arrivals (``offered_load.csv``);
4. the campaign index and its per-block index (``campaign_index.py``);
5. the registered analysis, ``python -m experiments.run_eval testbed``, on the block, with
   ``SIT_TIME_SCALE`` so the loader uses the compressed windows; results go to ``<out>/results``.

Prints a JSON summary and exits non-zero if any step fails. Nothing here is a GPU measurement.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))

from campaign_index import write_index  # noqa: E402
from fidelity import treatment_fidelity  # noqa: E402
from matrix import dry_run_plan  # noqa: E402

PY = sys.executable


def synthetic_burstgpt(path: Path, seed: int = 0, n: int = 20000) -> None:
    """A file in BurstGPT's format (bursty arrivals, heavy-tailed sizes); its numbers are made up."""
    rng = np.random.default_rng(seed)
    gaps = rng.exponential(0.1, n) * rng.choice([0.2, 1.0, 4.0], n, p=[0.3, 0.5, 0.2])
    t = np.cumsum(gaps)
    with open(path, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["Timestamp", "Model", "Request tokens", "Response tokens"])
        for k in range(n):
            w.writerow(
                [f"{t[k]:.3f}", "ChatGPT", int(rng.lognormal(6, 1)), int(rng.lognormal(5, 1))]
            )


def treatment_check(run_dir: Path) -> dict[str, Any]:
    """Sends per window against the plan: the cell must produce the treatment it names
    (``fidelity.py``; the run's manifest records the same check)."""
    man = json.loads((run_dir / "manifest.json").read_text())
    return treatment_fidelity(run_dir, float(man["t_load_start"]))


def run(cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=REPO, text=True, capture_output=True, **kw)


def two_host_run(
    plan_path: Path, cell: dict[str, Any], out: Path, cap: float, port: int, rerun: bool = False
) -> dict:
    """The TEST run through the two-host path: server role, client role, merge."""
    t0 = time.time() + 12.0
    common = ["--plan", str(plan_path), "--run-id", cell["run_id"], "--capacity-rps", str(cap),
              "--t0", f"{t0:.3f}", *(["--rerun"] if rerun else [])]  # fmt: skip
    url = f"http://127.0.0.1:{port}/v1/completions"
    srv = subprocess.Popen(
        [PY, str(HERE / "run_cell.py"), "--role", "server", "--port", str(port), *common,
         "--out-dir", str(out / "server-side")],
        cwd=REPO, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )  # fmt: skip
    cli = run(
        [PY, str(HERE / "run_cell.py"), "--role", "client", "--url", url, "--ready-timeout", "30",
         *common, "--out-dir", str(out / "client-side")]
    )  # fmt: skip
    srv_out, _ = srv.communicate(timeout=600)
    if srv.returncode != 0 or cli.returncode != 0:
        raise RuntimeError(f"two-host run failed:\n{srv_out}\n{cli.stdout}\n{cli.stderr}")
    client_dir = out / "client-side" / cell["run_id"]
    started = [p.name for p in client_dir.iterdir() if p.name in ("server.log", "sysmon.csv")]
    if started:
        raise RuntimeError(f"the client role produced server-side files: {started}")
    merged = run(
        [PY, str(HERE / "run_cell.py"), "--merge", "--plan", str(plan_path), "--run-id",
         cell["run_id"], "--capacity-rps", str(cap), "--server-dir", str(out / "server-side"),
         "--client-dir", str(out / "client-side"), "--out-dir", str(out / "campaign"),
         "--allow-unverified-clock", *(["--rerun"] if rerun else [])]
    )  # fmt: skip
    if merged.returncode != 0:
        raise RuntimeError(merged.stderr)
    return {"server_role_dir": "server-side", "client_role_dir": "client-side"}


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--out-dir", type=Path, required=True)
    ap.add_argument("--time-scale", type=float, default=1 / 40)
    ap.add_argument("--capacity-rps", type=float, default=160.0)
    ap.add_argument("--port", type=int, default=18790)
    ap.add_argument("--skip-two-host", action="store_true")
    a = ap.parse_args()
    out: Path = a.out_dir.resolve()
    out.mkdir(parents=True, exist_ok=False)
    started = time.time()
    synthetic_burstgpt(out / "burstgpt_synthetic.csv")
    plan = dry_run_plan(a.time_scale, a.capacity_rps)
    plan_path = out / "gpu-plan.json"
    plan_path.write_text(json.dumps(plan, indent=1))
    campaign = out / "campaign"
    env = dict(os.environ, SIT_BURSTGPT_CSV=str(out / "burstgpt_synthetic.csv"))
    summary: dict[str, Any] = {"runs": {}, "time_scale": a.time_scale, "reruns": []}
    for cell in plan["runs"]:
        for attempt in (1, 2):  # a run whose sends missed the plan is re-run once, same seed
            rerun = attempt == 2  # run_cell.py --rerun keeps the first attempt under attempts/
            if cell["split"] == "test" and not a.skip_two_host:
                info = two_host_run(plan_path, cell, out, a.capacity_rps, a.port + 1, rerun)
                write_index(plan_path, campaign)
            else:
                r = subprocess.run(
                    [PY, str(HERE / "run_cell.py"), "--plan", str(plan_path), "--run-id",
                     cell["run_id"], "--capacity-rps", str(a.capacity_rps), "--port",
                     str(a.port), "--out-dir", str(campaign), *(["--rerun"] if rerun else [])],
                    cwd=REPO, env=env, text=True, capture_output=True,
                )  # fmt: skip
                if r.returncode != 0:
                    raise SystemExit(f"{cell['run_id']} failed:\n{r.stdout}\n{r.stderr}")
                info = {}
            man = json.loads((campaign / cell["run_id"] / "manifest.json").read_text())
            if attempt == 2 or not man.get("treatment_not_realized"):
                break
            summary["reruns"].append({"run_id": cell["run_id"],
                                      "reason": man["treatment_not_realized"]})  # fmt: skip
        summary["runs"][cell["run_id"]] = {
            "cell": cell["cell"],
            "split": cell["split"],
            **info,
            "treatment": treatment_check(campaign / cell["run_id"]),
        }
    index = json.loads((campaign / "campaign.json").read_text())
    summary["index_status"] = {r["run_id"]: r["status"] for r in index["runs"]}
    block = campaign / "blocks" / "fake-small"
    res = out / "results" / "fake-small"
    aenv = dict(os.environ, SIT_TESTBED_DIR=str(block), SIT_TIME_SCALE=repr(a.time_scale))
    r = subprocess.run(
        [PY, "-m", "experiments.run_eval", "testbed", "--primary-alpha-only", "--out", str(res)],
        cwd=REPO, env=aenv, text=True, capture_output=True,
    )  # fmt: skip
    if r.returncode != 0:
        raise SystemExit(f"analysis failed:\n{r.stdout}\n{r.stderr}")
    meta = json.loads((res / "meta.json").read_text())
    eps = list(csv.DictReader((res / "episodes.csv").open()))
    summary["analysis"] = {
        "slo_s": meta["slo_conv_s"],
        "splits": meta["splits"],
        "files": sorted(p.name for p in res.iterdir()),
        "test_episode_rows": len(eps),
    }
    summary["elapsed_s"] = round(time.time() - started, 1)
    (out / "summary.json").write_text(json.dumps(summary, indent=1))
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    main()
