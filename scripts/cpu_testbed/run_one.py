"""Run one testbed experiment: server + open-loop trace replay + scheduled noisy neighbor.

Outputs (in ``--out-dir/<run-id>/``): ``requests.csv`` (per-request timings), ``schedule.json``
(the pre-drawn interference episodes), ``interference.jsonl`` (actual episode start/end times),
``sysmon.csv``, ``server.log`` and ``manifest.json`` (everything needed to reproduce the run).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
import time
import urllib.request
from dataclasses import asdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))

from interferer import make_schedule  # noqa: E402
from workload import build_requests, save_requests  # noqa: E402


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _git(args: list[str], cwd: Path) -> str:
    try:
        return subprocess.check_output(["git", *args], cwd=cwd, text=True).strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def _wait_ready(url: str, timeout_s: float = 180.0) -> None:
    t_end = time.time() + timeout_s
    while time.time() < t_end:
        try:
            with urllib.request.urlopen(url, timeout=2) as r:
                if r.status == 200:
                    return
        except OSError:
            pass
        time.sleep(1.0)
    raise RuntimeError("server did not become ready")


def _warmup(base: str, n: int = 8) -> None:
    body = json.dumps(
        {
            "prompt": list(range(1000, 1064)),
            "n_predict": 8,
            "ignore_eos": True,
            "cache_prompt": False,
            "samplers": ["top_k"],
            "top_k": 1,
        }
    ).encode()
    for _ in range(n):
        req = urllib.request.Request(
            f"{base}/completion", data=body, headers={"Content-Type": "application/json"}
        )
        with urllib.request.urlopen(req, timeout=60) as r:
            r.read()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--seed", type=int, required=True)
    ap.add_argument("--trace", choices=["conv", "code"], default="conv")
    ap.add_argument("--rate", type=float, required=True)
    ap.add_argument("--duration", type=float, required=True)
    ap.add_argument("--length-scale", type=float, default=16.0)
    ap.add_argument("--model", required=True)
    ap.add_argument("--server-bin", required=True)
    ap.add_argument("--llama-dir", default="")
    ap.add_argument("--threads", type=int, default=2)
    ap.add_argument("--parallel", type=int, default=4)
    ap.add_argument("--ctx", type=int, default=4096)
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--no-interference", action="store_true")
    ap.add_argument("--schedule-file", default="", help="override the seeded schedule (pilots)")
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--out-dir", required=True)
    a = ap.parse_args()

    out = Path(a.out_dir) / a.run_id
    out.mkdir(parents=True, exist_ok=False)
    base = f"http://127.0.0.1:{a.port}"
    reqs = build_requests(a.trace, a.duration, a.rate, a.seed, a.length_scale)
    save_requests(reqs, out / "requests_plan.jsonl")
    if a.schedule_file:
        from interferer import Episode

        sched = [Episode(**e) for e in json.loads(Path(a.schedule_file).read_text())]
    else:
        sched = [] if a.no_interference else make_schedule(a.seed, a.duration)
    (out / "schedule.json").write_text(json.dumps([asdict(e) for e in sched], indent=1))

    server_cmd = [
        a.server_bin,
        "-m",
        a.model,
        "-t",
        str(a.threads),
        "-tb",
        str(a.threads),
        "-np",
        str(a.parallel),
        "-c",
        str(a.ctx),
        "--port",
        str(a.port),
        "--metrics",
        "--no-webui",
        "-cb",
        "--cache-ram",
        "0",
    ]
    with open(out / "server.log", "w") as slog:
        server = subprocess.Popen(server_cmd, stdout=slog, stderr=subprocess.STDOUT)
        try:
            _wait_ready(f"{base}/health")
            _warmup(base)
            t0 = time.time() + 3.0
            env = dict(
                os.environ, OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1", MKL_NUM_THREADS="1"
            )
            py = sys.executable
            sysmon = subprocess.Popen(
                [
                    py,
                    str(HERE / "sysmon.py"),
                    "--out",
                    str(out / "sysmon.csv"),
                    "--until",
                    str(t0 + a.duration + 20),
                    "--metrics-url",
                    f"{base}/metrics",
                ]
            )
            interf = subprocess.Popen(
                [
                    py,
                    str(HERE / "interferer.py"),
                    "--schedule",
                    str(out / "schedule.json"),
                    "--t-load-start",
                    str(t0),
                    "--duration",
                    str(a.duration),
                    "--workers",
                    str(a.workers),
                    "--log",
                    str(out / "interference.jsonl"),
                ],
                env=env,
            )
            subprocess.run(
                [
                    py,
                    str(HERE / "loadgen.py"),
                    "--requests",
                    str(out / "requests_plan.jsonl"),
                    "--url",
                    f"{base}/completion",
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
            server_status = server.poll()  # None: still running when the load ended
            interf.wait(timeout=60)
            sysmon.wait(timeout=60)
        finally:
            server.terminate()
            try:
                server.wait(timeout=30)
            except subprocess.TimeoutExpired:
                server.kill()

    manifest = {
        "run_id": a.run_id,
        "seed": a.seed,
        "trace": a.trace,
        "rate": a.rate,
        "duration_s": a.duration,
        "length_scale": a.length_scale,
        "t_load_start": t0,
        "t_end": t_end,
        "interference": not a.no_interference,
        "n_episodes": len(sched),
        "server_exited_early": server_status is not None,
        "server_returncode": server_status,
        "server_cmd": server_cmd,
        "model_file": Path(a.model).name,
        "model_sha256": _sha256(Path(a.model)),
        "llama_cpp_commit": _git(["rev-parse", "HEAD"], Path(a.llama_dir))
        if a.llama_dir
        else "unknown",
        "repo_commit": _git(["rev-parse", "HEAD"], REPO),
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "cpu_model": next(
            (
                ln.split(":", 1)[1].strip()
                for ln in Path("/proc/cpuinfo").read_text().splitlines()
                if ln.startswith("model name")
            ),
            "unknown",
        ),
        "nproc": os.cpu_count(),
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1))
    print(json.dumps({"run_id": a.run_id, "requests": len(reqs), "episodes": len(sched)}))


if __name__ == "__main__":
    main()
