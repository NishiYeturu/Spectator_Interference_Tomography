"""Export the operating evidence for a time range from the local kind cluster, by machine.

    python3 scripts/ops/capture.py --label oom-llm-stable --start 2026-11-07T05:40:00Z \
        --end 2026-11-07T06:05:00Z [--out results/operations/kind-2026-11-07]

Writes one directory with: the alerts that fired in the range (from Prometheus's ALERTS series,
with first and last firing sample), request outcomes per backend per minute, container restarts,
the monitor's incidents, action audit log and status, Kubernetes events, the pods' last
termination states, and the node kernel's OOM-kill lines. Nothing in it is written by hand; the
operating record (docs/operations/OPERATING_RECORD.md) cites these files.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import urllib.parse
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "drills"))
import drill as d  # noqa: E402  (kubectl, port-forwards, monitor API)


def ts(s: str) -> float:
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def prom_range(query: str, start: float, end: float, step: int) -> list[dict[str, Any]]:
    q = urllib.parse.urlencode({"query": query, "start": start, "end": end, "step": step})
    url = f"http://127.0.0.1:{d.PORTS['prometheus'][0]}/api/v1/query_range?{q}"
    try:
        return list(d.http("GET", url, timeout=30)["data"]["result"])
    except Exception as e:  # recorded, not hidden
        return [{"error": str(e), "query": query}]


def alerts(start: float, end: float) -> list[dict[str, Any]]:
    out = []
    for r in prom_range('ALERTS{alertstate="firing"}', start, end, 15):
        if "error" in r:
            return [r]
        m = r["metric"]
        times = [float(v[0]) for v in r["values"]]
        out.append({
            "alert": m.get("alertname"), "severity": m.get("severity"),
            "stream": m.get("stream") or m.get("backend") or m.get("pod") or "",
            "window": m.get("window", ""), "first_firing_sample": d.iso(min(times)),
            "last_firing_sample": d.iso(max(times)), "labels": m,
        })  # fmt: skip
    return sorted(out, key=lambda a: a["first_firing_sample"])


def node_oom_lines() -> list[str]:
    r = subprocess.run(["docker", "exec", "sit-control-plane", "dmesg"], capture_output=True,
                       text=True, timeout=30)  # fmt: skip
    keep = ("invoked oom-killer", "Memory cgroup out of memory", "oom-kill:")
    return [ln for ln in r.stdout.splitlines() if any(k in ln for k in keep)]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", required=True)
    ap.add_argument("--start", required=True)
    ap.add_argument("--end", required=True)
    ap.add_argument("--out", default=str(ROOT / "results/operations/kind-2026-11-07"))
    a = ap.parse_args()
    start, end = ts(a.start), ts(a.end)
    out = Path(a.out) / a.label
    out.mkdir(parents=True, exist_ok=True)
    fw = d.Forwards()
    fw.ensure()
    try:
        boot = float(
            subprocess.run(["docker", "exec", "sit-control-plane", "cat", "/proc/uptime"],
                           capture_output=True, text=True, timeout=30).stdout.split()[0])  # fmt: skip
        files: dict[str, Any] = {
            "range.json": {
                "start": a.start,
                "end": a.end,
                "captured_at": d.iso(d.now()),
                "node_boot_wall": d.iso(d.now() - boot),
            },
            "alerts.json": alerts(start, end),
            "requests_per_minute.json": prom_range(
                "sum by (backend, outcome) (increase(sit_gateway_requests_total[1m]))",
                start,
                end,
                60,
            ),
            "restarts.json": prom_range(
                "max by (pod, container) (kube_pod_container_status_restarts_total)", start, end, 60
            ),
            "incidents.json": d.monitor("/v1/incidents"),
            "audit.json": d.monitor("/v1/audit?n=500"),
            "monitor-status.json": d.monitor("/v1/status"),
            "pods.json": [
                {
                    "pod": p["metadata"]["name"],
                    "containers": [
                        {
                            "name": c["name"],
                            "restarts": c.get("restartCount"),
                            "last_terminated": (c.get("lastState") or {}).get("terminated"),
                        }
                        for c in p["status"].get("containerStatuses", [])
                    ],
                }
                for p in json.loads(d.kubectl("get", "pods", "-o", "json"))["items"]
            ],
            "events.json": json.loads(d.kubectl("get", "events", "-o", "json"))["items"],
        }
        for name, data in files.items():
            (out / name).write_text(json.dumps(data, indent=1, default=str) + "\n")
        # dmesg times are seconds since the node's kernel booted; range.json has the boot time
        (out / "node-oom-kills.txt").write_text("\n".join(node_oom_lines()) + "\n")
    finally:
        fw.close()
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
