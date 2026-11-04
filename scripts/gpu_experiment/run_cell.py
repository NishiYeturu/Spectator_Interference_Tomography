"""Run one planned cell of the GPU study (``matrix.py``): engine, load, interference, telemetry.

    python scripts/gpu_experiment/run_cell.py --plan gpu-plan.json --run-id RUN \
        --capacity-rps 12.5 --out-dir data/testbed/gpu-campaign
    python scripts/gpu_experiment/run_cell.py --dry-run --out-dir /tmp/x   # fake engine, no GPU

Writes the CPU testbed's schema, so ``experiments/data.py`` loads the run unchanged:
``requests_plan.jsonl``, ``requests.csv`` (client-observed TTFT, ITL, TPOT, end to end),
``schedule.json`` and ``interference.jsonl`` (actual episode times), ``sysmon.csv`` (CPU),
``engine_metrics.csv`` (the engine's own queue and KV-cache gauges, 1 Hz, server-internal),
``gpu.csv`` (``nvidia-smi``, 1 Hz) and ``manifest.json`` (hardware inventory, versions, the exact
server command, the model revision and every transformation of the arrival trace).

``--capacity-rps`` is the request rate at which the engine saturates for this model, measured in
the pilot (docs/GPU_EXPERIMENT.md step 2); the cell's target utilization multiplies it. The
load generator should run on a separate host (``--url``); if it runs on the GPU host, the
manifest records that, and its CPU use is in ``sysmon.csv``.
"""

from __future__ import annotations

import argparse
import csv
import json
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from dataclasses import replace
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "cpu_testbed"))

from engines import MODELS, VERSIONS, EngineConfig  # noqa: E402
from interferer import make_schedule  # noqa: E402
from workload import build_requests, save_requests  # noqa: E402


def wait_ready(url: str, timeout_s: float) -> None:
    end = time.time() + timeout_s
    while time.time() < end:
        try:
            with urllib.request.urlopen(url, timeout=3) as r:
                if r.status == 200:
                    return
        except OSError:
            pass
        time.sleep(0.5)
    raise RuntimeError(f"server not ready at {url}")


def scrape(url: str, gauges: tuple[str, ...], until: float, out: Path) -> None:
    """Engine-side gauges at 1 Hz (Prometheus text format); missing gauges are left empty."""
    with open(out, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["t", *gauges])
        while time.time() < until:
            row = [f"{time.time():.3f}"]
            try:
                with urllib.request.urlopen(url, timeout=0.5) as r:
                    text = r.read().decode()
            except OSError:
                text = ""
            for g in gauges:
                m = re.search(rf"^{re.escape(g)}(?:{{[^}}]*}})?\s+(\S+)", text, re.MULTILINE)
                row.append(m.group(1) if m else "")
            w.writerow(row)
            fh.flush()
            time.sleep(1.0)


def inventory() -> dict[str, object]:
    inv: dict[str, object] = {
        "host": platform.node(),
        "cpu": platform.processor() or platform.machine(),
        "python": sys.version.split()[0],
        "kernel": platform.release(),
    }
    if shutil.which("nvidia-smi"):
        q = "name,driver_version,memory.total,pci.bus_id"
        out = subprocess.run(
            ["nvidia-smi", f"--query-gpu={q}", "--format=csv,noheader"],
            capture_output=True,
            text=True,
            check=False,
        ).stdout.strip()
        inv["gpus"] = out.splitlines()
    else:
        inv["gpus"] = []
    return inv


def request_plan(cell: dict, rate: float, out: Path) -> dict[str, object]:
    """Arrivals and sizes for the cell, saved with a record of every transformation."""
    dur = float(cell["duration_s"])
    scale_in = float(cell.get("prompt_scale", 1.0))
    scale_out = float(cell.get("output_scale", 1.0))
    if str(cell.get("source", "")).startswith("burstgpt"):
        import pandas as pd
        from replay_plan import build

        csv_path = HERE.parents[1] / "data" / "external" / "burstgpt" / "BurstGPT_3.csv"
        cols = ["Timestamp", "Model", "Request tokens", "Response tokens"]
        df = pd.read_csv(csv_path, usecols=cols)
        start_day = 77 + int(cell["seed"]) % 33  # a TEST-period day of the observational study
        plan, transform = build(df, start_day, dur, rate)
        out.write_text("\n".join(json.dumps(r) for r in plan) + "\n")
        return {"arrivals": "production replay", **transform}
    reqs = build_requests("conv", dur, rate, int(cell["seed"]), 1.0, max_in=4096, max_out=1024)
    reqs = [
        replace(r, n_in=int(min(4096, round(r.n_in * scale_in))),
                n_out=int(min(1024, round(r.n_out * scale_out))))
        for r in reqs
    ]  # fmt: skip
    save_requests(reqs, out)
    return {
        "arrivals": "Azure LLM 2023 conversation trace, segment drawn from the seed, time scaled to "
        f"{rate:.3f} requests/s over {dur:.0f} s",
        "length_scale": 1.0,
        "prompt_scale": scale_in,
        "output_scale": scale_out,
        "caps": {"n_in": 4096, "n_out": 1024},
        "requests": len(reqs),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--plan", type=Path)
    ap.add_argument("--run-id")
    ap.add_argument("--capacity-rps", type=float, default=10.0)
    ap.add_argument("--url", help="completions URL when the engine runs elsewhere")
    ap.add_argument("--out-dir", type=Path, required=True)
    ap.add_argument("--dry-run", action="store_true", help="fake engine, 8 s, no GPU")
    a = ap.parse_args()
    if a.dry_run:
        cell = {"run_id": "dry-run", "engine": "fake", "model": "small", "cell": "steady-u60",
                "split": "characterization", "seed": 1, "utilization": 0.6, "duration_s": 8,
                "load": "steady"}  # fmt: skip
        port = 18765
    else:
        plan = json.loads(a.plan.read_text())
        cell = next(r for r in plan["runs"] if r["run_id"] == a.run_id)
        port = 8000
    out = a.out_dir / str(cell["run_id"])
    out.mkdir(parents=True, exist_ok=False)
    util = cell["utilization"] if not isinstance(cell["utilization"], list) else 0.7
    rate = float(util) * a.capacity_rps
    transform = request_plan(cell, rate, out / "requests_plan.jsonl")
    ec = EngineConfig(
        str(cell["engine"]), str(cell["model"]), port=port,
        max_num_seqs=int(cell.get("max_num_seqs", 256)),
        mem_fraction=0.6 * float(cell.get("mem_fraction_scale", 1.0)),
    )  # fmt: skip
    server_cmd = ec.command()
    py = sys.executable
    t0 = t_end = float("nan")
    with open(out / "server.log", "w") as slog:
        server = subprocess.Popen(server_cmd, stdout=slog, stderr=subprocess.STDOUT)
        try:
            wait_ready(ec.health_url(), 60.0 if ec.engine == "fake" else 900.0)
            t0 = time.time() + 2.0
            until = t0 + float(cell["duration_s"]) + 5.0
            threading.Thread(
                target=scrape,
                args=(ec.metrics_url(), ec.queue_gauges(), until, out / "engine_metrics.csv"),
                daemon=True,
            ).start()
            side = [
                subprocess.Popen(
                    [py, str(HERE.parent / "cpu_testbed" / "sysmon.py"), "--out",
                     str(out / "sysmon.csv"), "--until", str(until), "--metrics-url",
                     ec.metrics_url()]
                )
            ]  # fmt: skip
            if shutil.which("nvidia-smi"):
                gpu_log = open(out / "gpu.csv", "w")  # noqa: SIM115 - closed with the process
                q = "timestamp,utilization.gpu,utilization.memory,memory.used"
                side.append(
                    subprocess.Popen(
                        ["nvidia-smi", f"--query-gpu={q}", "--format=csv", "-l", "1"],
                        stdout=gpu_log,
                    )
                )
            kinds = tuple(cell.get("interference", ()))
            if kinds:
                sched = make_schedule(int(cell["seed"]), float(cell["duration_s"]), kinds=kinds)
                (out / "schedule.json").write_text(
                    json.dumps([e.__dict__ for e in sched], indent=1)
                )
                cpu = [e for e in sched if e.kind in ("cpu", "membw")]
                gpu = [e for e in sched if e.kind.startswith("gpu")]
                if cpu:
                    (out / "schedule_cpu.json").write_text(json.dumps([e.__dict__ for e in cpu]))
                    side.append(subprocess.Popen(
                        [py, str(HERE.parent / "cpu_testbed" / "interferer.py"), "--schedule",
                         str(out / "schedule_cpu.json"), "--t-load-start", str(t0), "--duration",
                         str(cell["duration_s"]), "--log", str(out / "interference_cpu.jsonl")]
                    ))  # fmt: skip
                if gpu:
                    (out / "schedule_gpu.json").write_text(json.dumps([e.__dict__ for e in gpu]))
                    side.append(subprocess.Popen(
                        [py, str(HERE / "gpu_interferer.py"), "--seed", str(cell["seed"]),
                         "--t-load-start", str(t0), "--duration", str(cell["duration_s"]),
                         "--schedule", str(out / "schedule_gpu.json"), "--log",
                         str(out / "interference.jsonl")]
                    ))  # fmt: skip
            url = a.url or f"http://127.0.0.1:{port}/v1/completions"
            served = "fake" if ec.engine == "fake" else str(MODELS[ec.model]["id"])
            subprocess.run(
                [py, str(HERE / "openai_loadgen.py"), "--requests",
                 str(out / "requests_plan.jsonl"), "--url", url, "--model", served,
                 "--t0", str(t0), "--out", str(out / "requests.csv"), "--seed",
                 str(cell["seed"])],
                check=True,
            )  # fmt: skip
            t_end = time.time()
            for p in side:
                try:
                    p.wait(timeout=float(cell["duration_s"]) + 60)
                except subprocess.TimeoutExpired:
                    p.terminate()
        finally:
            server.terminate()
            try:
                server.wait(timeout=60)
            except subprocess.TimeoutExpired:
                server.kill()
    (out / "manifest.json").write_text(
        json.dumps(
            {
                "run_id": cell["run_id"],
                "cell": cell,
                "seed": cell["seed"],
                "trace": "conv",
                "rate": rate,
                "duration_s": cell["duration_s"],
                "t_load_start": t0,
                "t_end": t_end,
                "engine": ec.engine,
                "versions": VERSIONS,
                "server_cmd": server_cmd,
                "loadgen_url": a.url or "same host",
                "transform": transform,
                "inventory": inventory(),
                "executed_on_gpu": ec.engine != "fake",
            },
            indent=1,
        )
    )


if __name__ == "__main__":
    main()
