"""Inference knee: the highest open-loop request rate one model server sustains within the TTFT
objective (review 02, R7 and V8).

    python3 scripts/ops/inference_knee.py [--rates 0.25,0.5,0.75,1,1.5,2,3] [--step-s 150]

Against `llm-stable` directly (port-forwarded; the gateway's bulkheads are not in the path), with
the requests the platform's load generator sends (`sit loadgen`: a 200-character prompt, 24
output tokens with `ignore_eos`, streamed), each on a new connection (`--no-keepalive`): the
first run reused keep-alive connections through the port-forward and 2 of 37 and 15 of 67
requests failed with no response (ServerDisconnectedError), at TTFT p95 under 0.4 s, which
measured the tunnel, not the server (`results/operations/inference-knee/superseded/`). The in-cluster load generator is scaled to zero for
the measurement and restored afterwards; nothing else is changed. Each rate runs for `--step-s`
seconds, `--reps` times (3 by default), with 30 s idle between steps. Recorded per step:
requests sent and finished, the realized rate (sent over the step), errors and timeouts, client
TTFT percentiles, completion time, and the host's load average. A rate passes when every
repetition has a TTFT p95 of at most 2 s and under 0.5% failed requests; the knee is the last
rate before the first one that fails, and the sweep stops there (review 03, M4: the highest
passing rate of a sweep that was not monotone overstated it).

Writes `results/operations/inference-knee/<UTC time>/{steps.json, step-<rate>-r<rep>.csv}`;
nothing in it is typed by hand. Run with the host otherwise idle (no drill, no experiment).
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "drills"))
import drill as d

ROOT = Path(__file__).resolve().parents[2]
SLO_S = 2.0


def _pct(xs: list[float], p: float) -> float | None:
    if not xs:
        return None
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(p * (len(xs) - 1) + 0.5))]


def step(rate: float, seconds: float, port: int, out: Path, rep: int = 0) -> dict[str, Any]:
    csv_path = out / f"step-{rate:g}-r{rep}.csv"
    la0 = os.getloadavg()
    t0 = time.time()
    r = subprocess.run([sys.executable, "-m", "sit.cli", "loadgen", "--target",
                        f"http://127.0.0.1:{port}", "--rate", str(rate), "--duration", str(seconds),
                        "--max-tokens", "24", "--seed", str(int(rate * 100) + 1000 * rep), "--ignore-eos",
                        "--no-keepalive",
                        "--out", str(csv_path)], capture_output=True, text=True)  # fmt: skip
    rows: list[dict[str, str]] = []
    if csv_path.exists():
        with open(csv_path) as f:
            rows = list(csv.DictReader(f))
    ttft = [float(x["t_first"]) - float(x["t_send"]) for x in rows if x["t_first"]]
    e2e = [float(x["t_end"]) - float(x["t_send"]) for x in rows if x["t_end"]]
    failed = [x for x in rows if x["outcome"] != "ok"]
    res = {"rate": rate, "rep": rep, "seconds": seconds, "sent": len(rows), "ok": len(rows) - len(failed),
           "failed": len(failed), "failed_share": len(failed) / len(rows) if rows else None,
           "outcomes": {o: sum(1 for x in rows if x["outcome"] == o)
                        for o in sorted({x["outcome"] for x in rows})},
           "ttft_s": {f"p{int(p * 100)}": _pct(ttft, p) for p in (0.5, 0.9, 0.95, 0.99)},
           "e2e_s": {f"p{int(p * 100)}": _pct(e2e, p) for p in (0.5, 0.95)},
           "wall_s": time.time() - t0, "loadavg_start": la0, "loadavg_end": os.getloadavg(),
           "loadgen_returncode": r.returncode}  # fmt: skip
    p95 = res["ttft_s"]["p95"]
    res["within_objective"] = bool(rows) and p95 is not None and p95 <= SLO_S and (
        res["failed_share"] or 0) < 0.005  # fmt: skip
    return res


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rates", default="0.25,0.5,0.75,1,1.5,2,3")
    ap.add_argument("--step-s", type=float, default=150.0)
    ap.add_argument("--reps", type=int, default=3, help="repetitions per rate")
    ap.add_argument("--target", default="svc/llm-stable")
    a = ap.parse_args()
    out = (
        ROOT / "results/operations/inference-knee" / time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    )
    out.mkdir(parents=True, exist_ok=True)
    record: dict[str, Any] = {"target": a.target, "objective_ttft_p95_s": SLO_S, "client_keepalive": False,
                              "build": d.build_info(), "steps": []}  # fmt: skip
    replicas = d.kubectl("get", "deployment", "loadgen", "-o", "jsonpath={.spec.replicas}",
                         check=False).strip() or "0"  # fmt: skip
    port = 18081
    pf = subprocess.Popen(["kubectl", "--context", d.CTX, "-n", d.NS, "port-forward", a.target,
                           f"{port}:8080"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)  # fmt: skip
    try:
        d.kubectl("scale", "deployment/loadgen", "--replicas=0", check=False)
        record["loadgen_replicas_before"] = replicas
        time.sleep(90)  # in-flight requests finish
        # Review 03 (M4): each rate runs `--reps` times and passes only if every repetition
        # does; rates are reported as realized (requests sent over the step), which differ from
        # the nominal Poisson rate by up to about 10% in one 150 s step; the knee is the last
        # rate before the first one that fails (the highest passing rate of a sweep that is not
        # monotone overstated it), and the sweep stops at that first failure.
        record["rule"] = (
            "knee = the last nominal rate before the first one with any repetition "
            "over the objective (TTFT p95 above 2 s or 0.5% failed)"
        )
        record["reps"] = a.reps
        knee = None
        for rate in [float(x) for x in a.rates.split(",")]:
            passed = True
            for rep in range(a.reps):
                res = step(rate, a.step_s, port, out, rep)
                res["realized_rate"] = res["sent"] / a.step_s
                record["steps"].append(res)
                print(json.dumps(res), flush=True)
                (out / "steps.json").write_text(json.dumps(record, indent=1))
                passed &= res["within_objective"]
                time.sleep(30)  # idle between steps
            if not passed:
                break
            knee = rate
        record["knee_rate_req_per_s"] = knee
        return 0
    finally:
        pf.terminate()
        d.kubectl("scale", "deployment/loadgen", f"--replicas={replicas}", check=False)
        (out / "steps.json").write_text(json.dumps(record, indent=1))


if __name__ == "__main__":
    raise SystemExit(main())
