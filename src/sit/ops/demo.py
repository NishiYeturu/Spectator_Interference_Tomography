"""``sit demo``: the whole platform on one machine, a real fault, a real mitigation, a timeline.

It starts five processes with the same commands an operator would run — two stand-in inference
servers (``stable`` and ``canary``), the gateway in front of them (canary weight 1 of 5), the
monitor with an SLO file and an action policy, and an open-loop load generator — then makes the
canary slow and error-prone at ``--fault-at`` seconds. What happens next is not scripted: the
monitor's burn-rate alerts fire on the canary's stream, an incident opens, the action controller
(in ``enforce`` mode, authorized for these local processes only) sets the canary's routing weight
to 0 through the gateway's admin API, verifies it, and the incident resolves once the alerts
clear. Windows are 10 s and the burn-rate windows are scaled down (2 min / 20 s) so this takes
minutes; the semantics are the production ones.

Output (``--out``): the configuration used, the monitor's outputs (``outputs.jsonl``), the client's
records (``client.csv``), the audit log, the incident timeline and ``summary.json``. The traffic is
synthetic and the servers are stand-ins; nothing here is a production measurement.
"""

from __future__ import annotations

import asyncio
import csv
import json
import os
import signal
import socket
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib import request as urlrequest

from sit.ops.urls import http_url

__all__ = ["main"]


def _port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _get(url: str, token: str | None = None, method: str = "GET", body: Any = None) -> Any:
    req = urlrequest.Request(http_url(url), method=method,
                             data=None if body is None else json.dumps(body).encode())  # fmt: skip
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    with urlrequest.urlopen(req, timeout=10) as r:  # nosec B310
        return json.loads(r.read() or b"null")


def _wait(url: str, timeout: float = 60.0) -> None:
    t_end = time.time() + timeout
    while time.time() < t_end:
        try:
            _get(url)
            return
        except Exception:
            time.sleep(0.3)
    raise RuntimeError(f"{url} did not come up")


def write_configs(out: Path, gateway_port: int, admin_token_file: Path) -> Path:
    cfg_dir = out / "config"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    (cfg_dir / "slo.yaml").write_text("""\
apiVersion: sit/v1
kind: SLOConfig
revision: demo-1
slos:
  - name: availability
    streams: ["demo/*"]
    sli: {type: availability}
    objective: 0.99
    period: 1d
    tier: critical
    owner: {team: demo}
    runbook: docs/operations/RUNBOOKS.md#availabilityburnrate
    alerting:
      min_events: 10
      rules:
        - {long: 2m, short: 20s, burn_rate: 14.4, severity: page}
        - {long: 6m, short: 1m, burn_rate: 6, severity: page}
  - name: ttft
    streams: ["demo/*"]
    sli: {type: latency, metric: ttft, threshold: 1s}
    objective: 0.95
    period: 1d
    tier: critical
    owner: {team: demo}
    runbook: docs/operations/RUNBOOKS.md#ttftburnrate
    alerting:
      min_events: 10
      rules:
        - {long: 2m, short: 20s, burn_rate: 14.4, severity: page}
        - {long: 6m, short: 1m, burn_rate: 6, severity: page}
""")
    now = datetime.now(timezone.utc)
    (cfg_dir / "actions.yaml").write_text(f"""\
apiVersion: sit/v1
kind: ActionPolicy
actions:
  - name: rollback-canary
    description: route no traffic to the canary when its SLOs burn fast
    kind: http_json
    target: {{url: "http://127.0.0.1:{gateway_port}/admin/routing", token_file: "{admin_token_file}"}}
    desired: {{weights: {{canary: 0}}}}
    trigger: {{alerts: ["*BurnRate", "ServiceUnavailable"], streams: ["demo/canary"], min_severity: page}}
    mode: enforce
    max_per_hour: 2
    cooldown: 5m
    timeout: 5s
    verify_timeout: 30s
    verify_hold: 3s  # short, so the demo does not wait (deployed default: 15s)
    rollback: true
    authorization:
      by: "sit demo (local processes, synthetic traffic)"
      at: "{now.isoformat()}"
      scope: "the demo's own gateway on 127.0.0.1:{gateway_port}"
      expires: "{(now + timedelta(hours=2)).isoformat()}"
""")
    (cfg_dir / "sit.yaml").write_text("""\
apiVersion: sit/v1
kind: ServiceConfig
revision: demo-1
engine: {window: 10s, allowed_lateness: 5s, request_timeout: 120s, dedup_retention: 180s,
         streams: ["demo/*"]}
alerts: {latency_metric: ttft, window_slo: 1s, n_min: 10, error_rate_window: 60s,
         unavailable_window: 30s, silent_windows: 60}
policy: {group_wait: 0s, group_interval: 30s, repeat_interval: 30m,
         for: {TailLatencyBreach: 20s}}
incidents: {source: internal, resolve_after: 60s, reopen_window: 10m, ack_timeout: 10m}
slo_file: slo.yaml
actions_file: actions.yaml
storage: {dir: ../state, fsync: interval, checkpoint_interval: 30s}
server: {listen: "127.0.0.1:%PORT%", tick: 1s}
# loopback only, synthetic traffic, deleted afterwards: no tokens on purpose
auth: {allow_unauthenticated: true}
outputs_file: ../outputs.jsonl
""")
    return cfg_dir


def main(out: Path, duration: float = 420.0, fault_at: float = 150.0, fault_for: float = 120.0,
         seed: int = 7) -> int:  # fmt: skip
    out = out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    py = [sys.executable, "-m", "sit.cli"]
    p_stable, p_canary, p_gw, p_mon = _port(), _port(), _port(), _port()
    admin = out / "admin-token"
    admin.write_text(os.urandom(24).hex())
    os.chmod(admin, 0o600)
    cfg_dir = write_configs(out, p_gw, admin)
    sit_yaml = cfg_dir / "sit.yaml"
    sit_yaml.write_text(sit_yaml.read_text().replace("%PORT%", str(p_mon)))
    logs = out / "logs"
    logs.mkdir(exist_ok=True)
    procs: dict[str, subprocess.Popen[bytes]] = {}

    def start(name: str, args: list[str]) -> None:
        f = open(logs / f"{name}.log", "wb")  # noqa: SIM115 - closed with the process
        procs[name] = subprocess.Popen(py + args, stdout=f, stderr=subprocess.STDOUT)

    print(f"[demo] writing to {out}", flush=True)
    try:
        for name, port in (("stable", p_stable), ("canary", p_canary)):
            start(f"engine-{name}", ["fake-engine", "--listen", f"127.0.0.1:{port}",
                                     "--prefill-ms", "60", "--decode-ms", "6", "--slots", "2",
                                     "--admin-token-file", str(admin), "--model", name])  # fmt: skip
        start("monitor", ["serve", "--config", str(sit_yaml)])
        for port in (p_stable, p_canary):
            _wait(f"http://127.0.0.1:{port}/health")
        _wait(f"http://127.0.0.1:{p_mon}/readyz")
        start("gateway", ["gateway", "--listen", f"127.0.0.1:{p_gw}",
                          "--backend", f"stable=http://127.0.0.1:{p_stable}",
                          "--backend", f"canary=http://127.0.0.1:{p_canary}",
                          "--weight", "stable=4", "--weight", "canary=1",
                          "--stream-prefix", "demo", "--monitor", f"http://127.0.0.1:{p_mon}",
                          "--admin-token-file", str(admin), "--max-concurrency", "8",
                          "--first-token-timeout", "20", "--total-timeout", "60"])  # fmt: skip
        _wait(f"http://127.0.0.1:{p_gw}/healthz")
        print("[demo] all processes up; starting load", flush=True)
        t0 = time.time()
        timeline: list[dict[str, Any]] = [{"t": t0, "event": "load started"}]

        async def run() -> tuple[list[Any], int]:
            from sit.ops.loadgen import parse_schedule, run_load

            async def fault() -> None:
                await asyncio.sleep(fault_at)
                tok = admin.read_text()
                await asyncio.to_thread(_get, f"http://127.0.0.1:{p_canary}/admin/faults", tok,
                                        "PUT", {"slowdown": 12.0, "error_rate": 0.25})  # fmt: skip
                timeline.append({"t": time.time(), "event": "fault injected on canary "
                                 "(work x12, 25% errors)"})  # fmt: skip
                print("[demo] fault injected on the canary", flush=True)
                await asyncio.sleep(fault_for)
                await asyncio.to_thread(_get, f"http://127.0.0.1:{p_canary}/admin/faults", tok,
                                        "PUT", {"slowdown": 1.0, "error_rate": 0.0})  # fmt: skip
                timeline.append({"t": time.time(), "event": "fault removed from canary"})

            ft = asyncio.get_running_loop().create_task(fault())
            res = await run_load(f"http://127.0.0.1:{p_gw}", duration, parse_schedule(None, 3.0),
                                 max_tokens=16, prompt_chars=120, seed=seed)  # fmt: skip
            await ft
            return res

        results, not_sent = asyncio.run(run())
        timeline.append({"t": time.time(), "event": "load finished"})
        time.sleep(12)  # let the last windows close
        status = _get(f"http://127.0.0.1:{p_mon}/v1/status")
        incidents = [_get(f"http://127.0.0.1:{p_mon}/v1/incidents/{i['id']}")
                     for i in _get(f"http://127.0.0.1:{p_mon}/v1/incidents")]  # fmt: skip
        routing = _get(f"http://127.0.0.1:{p_gw}/admin/routing", admin.read_text())
    finally:
        for p in procs.values():
            if p.poll() is None:
                p.send_signal(signal.SIGTERM)
        for p in procs.values():
            try:
                p.wait(timeout=30)
            except subprocess.TimeoutExpired:
                p.kill()
    from sit.ops.loadgen import summarize, write_csv

    write_csv(results, out / "client.csv")
    audit_src = out / "state" / "audit" / "actions.jsonl"
    audit = (
        [json.loads(x) for x in audit_src.read_text().splitlines()] if audit_src.exists() else []
    )
    events = sorted(
        timeline
        + [{"t": e.get("at", e["t"]), "event": f"{inc['id']}: {e['type']}"
            + (f" ({e.get('action', '')})" if e.get("action") else "")}
           for inc in incidents for e in inc["timeline"]]
        + [{"t": a["wall"], "event": f"audit: {a['event']} {a.get('action', '')} "
            + (json.dumps(a.get('would_set') or a.get('desired') or a.get('now') or '')[:80])}
           for a in audit],
        key=lambda e: e["t"],
    )  # fmt: skip
    for e in events:
        e["offset_s"] = round(e["t"] - t0, 1)
    (out / "timeline.json").write_text(json.dumps(events, indent=2))
    canary = [r for r in results if r.t_first is not None or r.outcome != "ok"]
    summary = {
        "client": summarize(results, not_sent),
        "incidents": [
            {
                k: i[k]
                for k in ("id", "key", "severity", "state", "opened_at", "resolved_at", "alerts")
            }
            for i in incidents
        ],
        "final_routing": routing,
        "monitor_counts": status.get("counts"),
        "actions": status.get("actions"),
        "requests_with_client_records": len(canary),
        "note": "synthetic traffic against stand-in servers on one machine",
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2, default=str))
    with open(out / "timeline.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["offset_s", "event"])
        for e in events:
            w.writerow([e["offset_s"], e["event"]])
    print("[demo] timeline (seconds since load start):")
    for e in events:
        print(f"  {e['offset_s']:>7.1f}  {e['event']}")
    print(f"[demo] final routing weights: {routing}")
    return 0
