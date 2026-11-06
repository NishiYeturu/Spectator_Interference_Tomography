"""The GPU harness end to end on the CPU stand-in engine: plan, runs, campaign index, analysis.

    python scripts/gpu_experiment/dry_run.py --out-dir /tmp/gpu-dry

The runbook's steps (docs/GPU_EXPERIMENT.md), with the fake engine and time compressed by
``matrix.dry_run_plan`` (``time_scale``; windows, warm-up, timeout and interference shrink alike):

1. the plan: three characterization cells (a sinusoidal rate, overload and recovery, production
   replay from a synthetic file in BurstGPT's format) and four detection runs (TRAIN, CAL-A,
   CAL-B, TEST) with simulated interference (``fake-slow``: the fake engine slows down);
2. every run with ``run_cell.py`` on one host, except the TEST run, which takes the two-host path:
   a server-role process and a client-role process sharing T0, then ``--merge``;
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
    """Sends per window against the plan: the cell must produce the treatment it names."""
    man = json.loads((run_dir / "manifest.json").read_text())
    t0 = float(man["t_load_start"])
    planned = list(csv.DictReader((run_dir / "offered_load.csv").open()))
    rows = list(csv.DictReader((run_dir / "requests.csv").open()))
    sent = np.array([float(r["t_send"]) - t0 for r in rows if r["status"] != "not_sent"])
    edges = [float(p["t_start_s"]) for p in planned] + [float(planned[-1]["t_end_s"])]
    actual, _ = np.histogram(sent, bins=edges)
    plan_n = np.array([int(p["planned_requests"]) for p in planned])
    target = np.array([float(p["target_requests"]) for p in planned])
    tol = np.maximum(2, 0.05 * plan_n)
    delay = np.array([float(r["sched_delay_ms"]) for r in rows if r["status"] != "not_sent"])
    rec = json.loads((run_dir / "plan_record.json").read_text())
    prof, cap, dur = rec["profile"], float(rec["capacity_rps"]), float(rec["duration_s"])
    phases: list[dict[str, float]] = []
    if prof["kind"] == "step":  # the realized rate in every phase against the planned one
        lo = 0.0
        for u, length in zip(prof["utilization"], prof["steps_s"], strict=True):
            n = int(((sent >= lo) & (sent < lo + length)).sum())
            phases.append({"target_rps": u * cap, "sent_rps": n / length})
            lo += length
    elif prof["kind"] == "sinusoid":  # eight phase bins pooled over all periods
        per, u0, amp = prof["period_s"], prof["utilization"][0], prof["amplitude"]
        ph = (sent % per) / per
        for k in range(8):
            a, b = k / 8, (k + 1) / 8
            mean_u = u0 + amp * (np.cos(2 * np.pi * a) - np.cos(2 * np.pi * b)) / (2 * np.pi / 8)
            n = int(((ph >= a) & (ph < b)).sum())
            phases.append({"target_rps": mean_u * cap, "sent_rps": n / (dur / 8)})
    worst = max((abs(p["sent_rps"] / p["target_rps"] - 1) for p in phases), default=None)
    return {
        "profile": prof["kind"],
        "phases": phases,
        "phase_max_rel_error": worst,
        "planned": int(plan_n.sum()),
        "sent": len(sent),
        "windows": len(plan_n),
        "windows_within_tolerance": float(np.mean(np.abs(actual - plan_n) <= tol)),
        "planned_vs_target_corr": float(np.corrcoef(plan_n, target)[0, 1])
        if np.std(target) > 0
        else None,
        "sched_delay_p99_ms": float(np.percentile(delay, 99)) if delay.size else None,
        "statuses": {s: sum(r["status"] == s for r in rows) for s in {r["status"] for r in rows}},
    }


def run(cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=REPO, text=True, capture_output=True, **kw)


def two_host_run(plan_path: Path, cell: dict[str, Any], out: Path, cap: float, port: int) -> dict:
    """The TEST run through the two-host path: server role, client role, merge."""
    t0 = time.time() + 12.0
    common = ["--plan", str(plan_path), "--run-id", cell["run_id"], "--capacity-rps", str(cap),
              "--t0", f"{t0:.3f}"]  # fmt: skip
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
         "--client-dir", str(out / "client-side"), "--out-dir", str(out / "campaign")]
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
    summary: dict[str, Any] = {"runs": {}, "time_scale": a.time_scale}
    for cell in plan["runs"]:
        if cell["split"] == "test" and not a.skip_two_host:
            info = two_host_run(plan_path, cell, out, a.capacity_rps, a.port + 1)
            write_index(plan_path, campaign)
        else:
            r = subprocess.run(
                [PY, str(HERE / "run_cell.py"), "--plan", str(plan_path), "--run-id",
                 cell["run_id"], "--capacity-rps", str(a.capacity_rps), "--port", str(a.port),
                 "--out-dir", str(campaign)],
                cwd=REPO, env=env, text=True, capture_output=True,
            )  # fmt: skip
            if r.returncode != 0:
                raise SystemExit(f"{cell['run_id']} failed:\n{r.stdout}\n{r.stderr}")
            info = {}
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
