"""v0.1 (superseded by run_cell.py; kept for the record, not maintained). One GPU run: vLLM server + open-loop trace replay + co-located training job on the same GPU.

Writes the same files as the CPU testbed (``requests.csv``, ``schedule.json``,
``interference.jsonl``, ``manifest.json``) plus ``gpu.csv`` (1 Hz GPU utilisation and memory
from ``nvidia-smi``), so ``experiments/data.py`` loads GPU runs unchanged.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]  # scripts/gpu_experiment (moved into v0_1/)
sys.path.insert(0, str(HERE.parent / "cpu_testbed"))

from workload import build_requests, save_requests  # noqa: E402


def wait_ready(url: str, timeout_s: float = 900.0) -> None:
    end = time.time() + timeout_s
    while time.time() < end:
        try:
            with urllib.request.urlopen(url, timeout=3) as r:
                if r.status == 200:
                    return
        except OSError:
            pass
        time.sleep(2)
    raise RuntimeError("vLLM did not become ready")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--seed", type=int, required=True)
    ap.add_argument("--trace", choices=["conv", "code"], default="conv")
    ap.add_argument("--rate", type=float, required=True)
    ap.add_argument("--duration", type=float, default=1200)
    ap.add_argument("--length-scale", type=float, default=1.0)
    ap.add_argument("--model", default="Qwen/Qwen2.5-7B-Instruct")
    ap.add_argument("--gpu-mem", type=float, default=0.6, help="vLLM share; rest for neighbor")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--no-interference", action="store_true")
    ap.add_argument("--out-dir", required=True)
    a = ap.parse_args()

    out = Path(a.out_dir) / a.run_id
    out.mkdir(parents=True, exist_ok=False)
    reqs = build_requests(
        a.trace, a.duration, a.rate, a.seed, a.length_scale, max_in=4096, max_out=1024
    )
    save_requests(reqs, out / "requests_plan.jsonl")
    base = f"http://127.0.0.1:{a.port}"
    server_cmd = [
        sys.executable,
        "-m",
        "vllm.entrypoints.openai.api_server",
        "--model",
        a.model,
        "--port",
        str(a.port),
        "--gpu-memory-utilization",
        str(a.gpu_mem),
        "--disable-log-requests",
    ]
    py = sys.executable
    with open(out / "server.log", "w") as slog:
        server = subprocess.Popen(server_cmd, stdout=slog, stderr=subprocess.STDOUT)
        try:
            wait_ready(f"{base}/health")
            t0 = time.time() + 5.0
            gpu_log = open(out / "gpu.csv", "w")  # noqa: SIM115 - closed below
            smi = subprocess.Popen(
                [
                    "nvidia-smi",
                    "--query-gpu=timestamp,utilization.gpu,utilization.memory,memory.used",
                    "--format=csv",
                    "-l",
                    "1",
                ],
                stdout=gpu_log,
            )
            interf = None
            if not a.no_interference:
                interf = subprocess.Popen(
                    [
                        py,
                        str(HERE / "gpu_interferer.py"),
                        "--seed",
                        str(a.seed),
                        "--t-load-start",
                        str(t0),
                        "--duration",
                        str(a.duration),
                        "--schedule-out",
                        str(out / "schedule.json"),
                        "--log",
                        str(out / "interference.jsonl"),
                    ],
                    env=dict(os.environ),
                )
            subprocess.run(
                [
                    py,
                    str(HERE / "openai_loadgen.py"),
                    "--requests",
                    str(out / "requests_plan.jsonl"),
                    "--url",
                    f"{base}/v1/completions",
                    "--model",
                    a.model,
                    "--t0",
                    str(t0),
                    "--out",
                    str(out / "requests.csv"),
                    "--seed",
                    str(a.seed),
                ],
                check=True,
            )
            t_end = time.time()
            if interf is not None:
                interf.wait(timeout=120)
            smi.terminate()
            gpu_log.close()
        finally:
            server.terminate()
            try:
                server.wait(timeout=60)
            except subprocess.TimeoutExpired:
                server.kill()
    gpu_name = subprocess.run(
        ["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"], capture_output=True, text=True
    ).stdout.strip()
    (out / "manifest.json").write_text(
        json.dumps(
            {
                "run_id": a.run_id,
                "seed": a.seed,
                "trace": a.trace,
                "rate": a.rate,
                "duration_s": a.duration,
                "length_scale": a.length_scale,
                "t_load_start": t0,
                "t_end": t_end,
                "interference": not a.no_interference,
                "server": "vllm",
                "model": a.model,
                "gpu": gpu_name,
                "server_cmd": server_cmd,
            },
            indent=1,
        )
    )


if __name__ == "__main__":
    main()
