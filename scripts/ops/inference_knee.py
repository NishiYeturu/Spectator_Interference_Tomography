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
seconds, then the server drains (all requests finished) before the next; the sweep stops after
two consecutive rates over the objective. Recorded per rate: requests sent and finished, errors
and timeouts, client TTFT percentiles, completion time, and the host's load average. The knee is
the highest rate with TTFT p95 at most 2 s and under 0.5% failed requests.

Writes `results/operations/inference-knee/<UTC time>/{steps.json, step-<rate>.csv}`; nothing in it
is typed by hand. Run with the host otherwise idle (no drill, no experiment).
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


def step(rate: float, seconds: float, port: int, out: Path) -> dict[str, Any]:
    csv_path = out / f"step-{rate:g}.csv"
    la0 = os.getloadavg()
    t0 = time.time()
    r = subprocess.run([sys.executable, "-m", "sit.cli", "loadgen", "--target",
                        f"http://127.0.0.1:{port}", "--rate", str(rate), "--duration", str(seconds),
                        "--max-tokens", "24", "--seed", str(int(rate * 100)), "--ignore-eos",
                        "--no-keepalive",
                        "--out", str(csv_path)], capture_output=True, text=True)  # fmt: skip
    rows: list[dict[str, str]] = []
    if csv_path.exists():
        with open(csv_path) as f:
            rows = list(csv.DictReader(f))
    ttft = [float(x["t_first"]) - float(x["t_send"]) for x in rows if x["t_first"]]
    e2e = [float(x["t_end"]) - float(x["t_send"]) for x in rows if x["t_end"]]
    failed = [x for x in rows if x["outcome"] != "ok"]
    res = {"rate": rate, "seconds": seconds, "sent": len(rows), "ok": len(rows) - len(failed),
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
        over = 0
        for rate in [float(x) for x in a.rates.split(",")]:
            res = step(rate, a.step_s, port, out)
            record["steps"].append(res)
            print(json.dumps(res), flush=True)
            (out / "steps.json").write_text(json.dumps(record, indent=1))
            over = 0 if res["within_objective"] else over + 1
            if over >= 2:
                break
            time.sleep(30)  # idle between steps
        ok = [s["rate"] for s in record["steps"] if s["within_objective"]]
        record["knee_rate_req_per_s"] = max(ok) if ok else None
        return 0
    finally:
        pf.terminate()
        d.kubectl("scale", "deployment/loadgen", f"--replicas={replicas}", check=False)
        (out / "steps.json").write_text(json.dumps(record, indent=1))


if __name__ == "__main__":
    raise SystemExit(main())
