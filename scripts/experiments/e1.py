"""Experiment E1 (docs/PROTOCOL_E1.md): pausing a noisy neighbour on conventional alerts, on the
SIT early warning, on both, or not at all, on the local kind cluster.

    python3 scripts/experiments/e1.py pilot                # K from drill 1 (the protocol's rule)
    python3 scripts/experiments/e1.py train --k auto       # training episodes T1-T3 (no action)
    python3 scripts/experiments/e1.py fit                  # detector from the platform's windows
    python3 scripts/experiments/e1.py deploy-detector      # back up, fresh state, detector loaded
    python3 scripts/experiments/e1.py eval --k auto [--blocks 2]
    python3 scripts/experiments/e1.py analyze

Every episode appends one JSON line to results/experiments/e1/episodes.jsonl with the times the
script observed; outcomes are computed afterwards from the monitor's own records (window
outputs, alert transitions, the action audit log), never from the script's notes. A finished
episode is not run again, so an interrupted phase resumes.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import signal
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "drills"))
import drill as d  # noqa: E402  (the drill harness: kubectl, port-forwards, monitor API)

OUT = ROOT / "results" / "experiments" / "e1"
EPISODES = OUT / "episodes.jsonl"
ARMS = {
    "A0": None,  # observe: the action is considered and recorded, never executed
    "A1": ["TTFTBurnRate", "LatencyBurnRate", "TailLatencyBreach"],
    "A2": ["SITEarlyWarning"],
    "A3": ["TTFTBurnRate", "LatencyBurnRate", "TailLatencyBreach", "SITEarlyWarning"],
}
FAULT_S, HORIZON_S, QUIET_S = 600.0, 900.0, 600.0
SEED = 20261107


def now() -> float:
    return time.time()


def done() -> dict[str, dict[str, Any]]:
    if not EPISODES.exists():
        return {}
    out = {}
    for line in EPISODES.read_text().splitlines():
        if line.strip():
            r = json.loads(line)
            out[r["name"]] = r
    return out


def record(r: dict[str, Any]) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with open(EPISODES, "a") as f:
        f.write(json.dumps(r) + "\n")


def policy_text(arm: str, minutes: float) -> str:
    """The committed action policy with pause-batch-tier set for the arm (rollback-canary stays
    in dry_run)."""
    import yaml

    doc = yaml.safe_load((ROOT / "deploy/config/actions.yaml").read_text())
    for a in doc["actions"]:
        if a["name"] != "pause-batch-tier":
            continue
        alerts = ARMS[arm]
        if alerts is None:
            a["mode"] = "observe"
            continue
        t = datetime.now(timezone.utc)
        a["mode"] = "enforce"
        a["trigger"]["alerts"] = alerts
        a["authorization"] = {"by": "experiment E1 (scripts/experiments/e1.py)",
                              "at": t.isoformat(),
                              "scope": "local kind cluster kind-sit, namespace sit, experiment E1 only",
                              "expires": (t + timedelta(minutes=minutes)).isoformat(),
                              "targets": ["sit/batch-cpu"]}  # fmt: skip
    return "# experiment E1, arm " + arm + "\n" + yaml.safe_dump(doc, sort_keys=False)


def set_policy(arm: str, minutes: float = 40.0) -> None:
    text = policy_text(arm, minutes)
    name = d.monitor_configmap()
    data = json.loads(d.kubectl("get", "configmap", name, "-o", "json"))
    data["data"]["actions.yaml"] = text
    for k in ("resourceVersion", "uid", "creationTimestamp", "managedFields"):
        data["metadata"].pop(k, None)
    subprocess.run(["kubectl", "--context", d.CTX, "-n", d.NS, "replace", "-f", "-"],
                   input=json.dumps(data), text=True, check=True, capture_output=True)  # fmt: skip
    marker = f"# experiment E1, arm {arm}"
    for _ in range(40):
        if marker in d.kubectl("exec", "monitor-0", "--", "cat", "/etc/sit/config/actions.yaml",
                               check=False):  # fmt: skip
            break
        time.sleep(3)
    d.http("POST", f"http://127.0.0.1:{d.PORTS['monitor'][0]}/v1/config/reload",
           token=d.secret("operator-token"))  # fmt: skip
    st = d.monitor("/v1/status") or {}
    mode = ((st.get("actions") or {}).get("actions") or {}).get("pause-batch-tier")
    want = "observe" if ARMS[arm] is None else "enforce"
    if mode != want:
        raise RuntimeError(f"arm {arm}: pause-batch-tier is {mode}, wanted {want}")


_STABLE = d.Scenario(name="e1", number="E1", title="E1 episode", scope="", duration_s=0,
                     expected_failure="", expected_monitoring="", safety_limits="",
                     stop_conditions="", recovery="", inject=d._noop, recover=d._noop,
                     affected=("chat/stable",))  # fmt: skip


def stable_calm() -> bool:
    return d.calm_for(_STABLE, d.sample(_STABLE, now()))


def applied_since(t0: float) -> float | None:
    for a in d.monitor("/v1/audit?n=50") or []:
        if (a.get("action") == "pause-batch-tier" and a.get("event") == "applied"
                and a.get("wall", 0) >= t0):  # fmt: skip
            return float(a["wall"])
    return None


class Budget:
    """At most ``n`` new episodes in one invocation (a phase can then be split across commands
    that each fit a time limit; finished episodes are skipped on the next call)."""

    def __init__(self, n: int) -> None:
        self.left = n


def episode(name: str, kind: str, arm: str, k: int, fw: Any, budget: Budget) -> None:
    if name in done():
        print(f"[e1] {name}: already done", flush=True)
        return
    if budget.left <= 0:
        print(f"[e1] {name}: not started (episode budget of this call used up)", flush=True)
        return
    budget.left -= 1
    print(f"[e1] {name} ({kind}, {arm}, K={k}): start {d.iso(now())}", flush=True)
    fw.ensure()
    tl: list[dict[str, Any]] = []
    d.resolve_open_incidents(f"E1 {name}: before the episode", tl)
    set_policy(arm)
    t_calm = now()
    calm = 0
    while now() < t_calm + 900 and calm < 3:
        fw.ensure()
        calm = calm + 1 if stable_calm() else 0
        time.sleep(5)
    steady = calm >= 3
    t0 = now()
    build = d.build_info()
    load: list[tuple[float, float]] = []  # (seconds from t0, 1-minute load average of the host)
    d.scale("deployment", "batch-cpu", k)
    t_mit = t_fault_end = None
    try:
        while now() < t0 + HORIZON_S:
            fw.ensure()
            load.append((round(now() - t0, 1), os.getloadavg()[0]))
            if t_mit is None:
                t_mit = applied_since(t0)
                if t_mit is not None and t_fault_end is None:
                    t_fault_end = t_mit  # the action removed the fault
            if t_fault_end is None and now() >= t0 + FAULT_S:
                d.scale("deployment", "batch-cpu", 0)
                t_fault_end = now()
            time.sleep(10)
    finally:
        d.scale("deployment", "batch-cpu", 0)
        if t_fault_end is None:
            t_fault_end = now()
        set_policy("A0")  # nothing acts during the quiet period
    t_quiet = now()
    while now() < t_quiet + QUIET_S:
        fw.ensure()
        load.append((round(now() - t0, 1), os.getloadavg()[0]))
        time.sleep(10)
    d.resolve_open_incidents(f"E1 {name}: episode finished", tl)
    record({"name": name, "kind": kind, "arm": arm, "k": k, "steady": steady,
            "t_calm_start": t_calm, "t0": t0, "t_mitigated": t_mit, "t_fault_end": t_fault_end,
            "t_quiet_start": t_quiet, "t_quiet_end": now(), "at": d.iso(t0),
            "host_load": load, "build": build})  # fmt: skip
    print(f"[e1] {name}: mitigated {None if t_mit is None else round(t_mit - t0)} s", flush=True)


def outputs_copy(dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with open(dest, "w") as f:
        subprocess.run(["kubectl", "--context", d.CTX, "-n", d.NS, "exec", "monitor-0", "--",
                        "cat", "/var/lib/sit/outputs/windows.ndjson"], stdout=f, check=True)  # fmt: skip
    return dest


def fit() -> int:
    eps = [e for e in done().values() if e["kind"] == "train"]
    eps.sort(key=lambda e: e["t0"])
    if len(eps) < 3:
        print("need three training episodes", file=sys.stderr)
        return 1
    outputs = outputs_copy(OUT / "outputs-train.ndjson")
    from sit.ops.export import export_windows

    a = export_windows(outputs, "chat/stable", "ttft", OUT / "train.csv",
                       t_from=eps[0]["t_calm_start"], t_to=eps[1]["t_quiet_end"])  # fmt: skip
    b = export_windows(outputs, "chat/stable", "ttft", OUT / "cal.csv",
                       t_from=eps[2]["t_calm_start"], t_to=eps[2]["t_quiet_end"])  # fmt: skip
    (OUT / "export.json").write_text(json.dumps({"train": a, "cal": b}, indent=1))
    rc = subprocess.run([sys.executable, "-m", "sit.cli", "fit", "--train", str(OUT / "train.csv"),
                         "--cal", str(OUT / "cal.csv"), "--width", "60", "--slo", "2.0",
                         "--horizon", "3", "--n-min", "20", "--out",
                         str(OUT / "detector.bundle")], cwd=ROOT).returncode  # fmt: skip
    print(json.dumps({"train": a, "cal": b}))
    return rc


def job_state(job: str) -> str:
    """``complete``, ``failed`` or ``running`` for a Kubernetes Job."""
    got = d.kubectl("get", "job", job, "-o",
                    "jsonpath={.status.succeeded}|{.status.conditions[*].type}", check=False)  # fmt: skip
    succeeded, _, conditions = got.partition("|")
    if succeeded.strip() == "1":
        return "complete"
    return "failed" if "Failed" in conditions else "running"


def deploy_detector() -> int:
    """Back up the monitor's state, then start it from an empty state with the detector."""
    if not (OUT / "detector.bundle").exists():
        print("fit first", file=sys.stderr)
        return 1
    # the reset deletes the monitor's volume: keep its operating record first (the backup below
    # holds the checkpoint and the audit log, not the window outputs)
    keep = ROOT / "results/operations/kind-2026-11-07/before-e1-reset"
    keep.mkdir(parents=True, exist_ok=True)
    outputs_copy(keep / "windows.ndjson")
    with open(keep / "actions.jsonl", "w") as f:
        subprocess.run(["kubectl", "--context", d.CTX, "-n", d.NS, "exec", "monitor-0", "--",
                        "cat", "/var/lib/sit/audit/actions.jsonl"], stdout=f, check=True)  # fmt: skip
    fw = d.Forwards()
    fw.ensure()
    try:
        (keep / "incidents.json").write_text(json.dumps(d.monitor("/v1/incidents"), indent=1))
        (keep / "monitor-status.json").write_text(json.dumps(d.monitor("/v1/status"), indent=1))
    finally:
        fw.close()
    # A new job pod's first connection to the monitor can be refused for a few seconds (the
    # network policy for the new pod is not programmed yet: OPERATING_RECORD, AUDIT_V3 I27); the
    # first run of this step failed that way (08:58 UTC), so the backup job is tried up to three
    # times before the state may be deleted. No state is deleted without a completed backup.
    for attempt in range(3):
        job = f"backup-before-e1-{int(now())}"
        d.kubectl("create", "job", "--from=cronjob/monitor-backup", job)
        t_end, state = now() + 300, "running"
        while now() < t_end and state == "running":
            time.sleep(3)
            state = job_state(job)
        print(f"[e1] backup attempt {attempt + 1}: {job} {state}", flush=True)
        if state == "complete":
            print(d.kubectl("logs", f"job/{job}"), flush=True)
            break
        time.sleep(15)
    else:
        print("no backup completed: the monitor's state is not deleted", file=sys.stderr)
        return 1
    d.kubectl("scale", "statefulset/monitor", "--replicas=0")
    d.kubectl("wait", "--for=delete", "pod/monitor-0", "--timeout=180s", timeout=200, check=False)
    d.kubectl("delete", "pvc", "state-monitor-0", "--wait=true", timeout=200)
    render = subprocess.run(["kubectl", "--context", d.CTX, "kustomize",
                             "--load-restrictor", "LoadRestrictionsNone",
                             str(ROOT / "deploy/k8s/overlays/kind-e1")],
                            capture_output=True, text=True, check=True).stdout  # fmt: skip
    # keep the image the platform runs (kind-up deploys sit:<image id>, not the sit:dev tag the
    # overlay names), so applying the overlay changes only the monitor's configuration
    image = d.kubectl("get", "statefulset", "monitor", "-o",
                      "jsonpath={.spec.template.spec.containers[0].image}").strip()  # fmt: skip
    if image.startswith("sit:"):
        render = render.replace("image: sit:dev\n", f"image: {image}\n")
    subprocess.run(["kubectl", "--context", d.CTX, "apply", "--server-side", "--force-conflicts",
                    "-f", "-"], input=render, text=True, check=True, capture_output=True)  # fmt: skip
    d.kubectl("scale", "statefulset/monitor", "--replicas=1")
    d.kubectl("rollout", "status", "statefulset/monitor", "--timeout=300s", timeout=320)
    return 0


PILOT_RECORD = Path("results/drills/superseded/cpu-saturation-0652-k2")


def pilot() -> int:
    """The protocol's rule for K: the smallest K in {2, 3, 4} that drove the stable stream's
    window p95 TTFT above 2 s in the pilot (drill 1, which ran K = 2), or 4 if none did."""
    # moved after E1, when drill 1 was rerun at E1's fault strength (results/drills/superseded/README.md)
    s = json.loads((ROOT / PILOT_RECORD / "summary.json").read_text())
    t0 = datetime.fromisoformat(s["fault_start"].replace("Z", "+00:00")).timestamp()
    t1 = datetime.fromisoformat(s["fault_end"].replace("Z", "+00:00")).timestamp()
    outputs = outputs_copy(OUT / "outputs-pilot.ndjson")
    p95 = []
    for line in outputs.read_text().splitlines():
        r = json.loads(line)
        if r.get("type") == "WindowRecord" and r.get("stream") == "chat/stable" and \
                t0 <= r["t_start"] < t1 + 60:  # fmt: skip
            p95.append((d.iso(r["t_start"]), window_p95(r)))
    worst = max((v for _, v in p95 if v == v), default=float("nan"))
    k = 2 if worst > 2.0 else 4
    res = {"pilot": str(PILOT_RECORD), "pilot_k": 2, "fault_start": s["fault_start"],
           "fault_end": s["fault_end"], "stable_window_p95_ttft": p95,
           "max_window_p95_ttft": worst, "k": k,
           "rule": "smallest K in {2,3,4} that drove the window p95 TTFT above 2 s, else 4"}  # fmt: skip
    (OUT / "pilot.json").write_text(json.dumps(res, indent=1))
    print(json.dumps({"max_window_p95_ttft": worst, "k": k}))
    return 0


def loadgen_args() -> list[str]:
    """The load generator's arguments as deployed (its rate is part of the setting)."""
    dep = json.loads(d.kubectl("get", "deployment", "loadgen", "-o", "json"))
    return list(dep["spec"]["template"]["spec"]["containers"][0].get("args", []))


def check(k: int, tag: str = "") -> int:
    """A fault-only check before the episodes: the fault at ``k`` replicas for FAULT_S with every
    action in its committed mode (nothing acts), then the stable stream's window p95 TTFT. Not an
    episode; it tells whether the fault the rule chose breaches the SLO at all. ``tag`` names a
    repeated check (amendment 7: ``-rate0.8`` after the load generator's rate was raised)."""
    out = OUT / f"check-k{k}{tag}.json"
    if out.exists():
        print(out.read_text())
        return 0
    fw = d.Forwards()
    args = loadgen_args()
    try:
        fw.ensure()
        d.set_actions(False)  # the committed policy: dry_run, nothing changes
        t_calm, calm = now(), 0
        while now() < t_calm + 900 and calm < 3:
            fw.ensure()
            calm = calm + 1 if stable_calm() else 0
            time.sleep(5)
        t0 = now()
        d.scale("deployment", "batch-cpu", k)
        try:
            while now() < t0 + FAULT_S:
                fw.ensure()
                time.sleep(10)
        finally:
            d.scale("deployment", "batch-cpu", 0)
        t1 = now()
        time.sleep(120)  # let the last fault windows close
    finally:
        fw.close()
    outputs = outputs_copy(OUT / f"outputs-check-k{k}{tag}.ndjson")
    p95 = []
    for line in outputs.read_text().splitlines():
        r = json.loads(line)
        if r.get("type") == "WindowRecord" and r.get("stream") == "chat/stable" and \
                t0 <= r["t_start"] < t1 + 60:  # fmt: skip
            p95.append((d.iso(r["t_start"]), r["latency"]["ttft"]["n"], window_p95(r),
                        (r["slo"].get("ttft") or {}).get("bad", 0)))  # fmt: skip
    res = {"k": k, "loadgen_args": args, "steady_before": calm >= 3, "fault_start": d.iso(t0),
           "fault_end": d.iso(t1),
           "stable_windows": p95,
           "max_window_p95_ttft": max((v for _, _, v, _ in p95 if v == v), default=float("nan")),
           "bad_ttft": sum(b for *_, b in p95)}  # fmt: skip
    out.write_text(json.dumps(res, indent=1))
    print(json.dumps({k2: res[k2] for k2 in ("k", "max_window_p95_ttft", "bad_ttft")}))
    return 0


def window_p95(r: dict[str, Any]) -> float:
    """The window's p95 TTFT from a WindowRecord (NaN when the window had no TTFT)."""
    lat = (r.get("latency") or {}).get("ttft") or {}
    q = lat.get("q")
    if isinstance(q, dict):
        v = q.get("0.95")
    elif isinstance(q, list):
        probs = r.get("probs") or lat.get("probs") or []
        v = q[probs.index(0.95)] if 0.95 in probs else None
    else:
        v = None
    return float("nan") if v is None else float(v)


def chosen_k(arg: str) -> int:
    if arg != "auto":
        return int(arg)
    return int(json.loads((OUT / "pilot.json").read_text())["k"])


def evaluate(k: int, blocks: int, budget: Budget) -> int:
    rng = random.Random(SEED)
    fw = d.Forwards()
    try:
        for b in range(1, blocks + 1):
            order = list(ARMS)
            rng.shuffle(order)
            for arm in order:
                episode(f"B{b}-{arm}", "eval", arm, k, fw, budget)
    finally:
        fw.close()
    return 0


def analyze() -> int:
    eps = sorted((e for e in done().values() if e["kind"] == "eval"), key=lambda e: e["t0"])
    outputs = outputs_copy(OUT / "outputs-eval.ndjson")
    wins, trans = [], []
    for line in outputs.read_text().splitlines():
        r = json.loads(line)
        if r.get("stream", (r.get("labels") or {}).get("stream")) != "chat/stable":
            continue
        if r.get("type") == "WindowRecord":
            wins.append(r)
        elif r.get("type") == "AlertTransition":
            trans.append(r)
    audit = d.monitor("/v1/audit?n=1000") or []
    rows = []
    for e in eps:
        t0, t1 = e["t0"], e["t0"] + HORIZON_S
        ws = [w for w in wins if t0 <= w["t_start"] < t1]
        bad_ttft = sum((w["slo"].get("ttft") or {}).get("bad", 0) for w in ws)
        bad_avail = sum((w["slo"].get("availability") or {}).get("bad", 0) for w in ws)
        requests = sum(sum(w["counts"].values()) for w in ws)
        p95 = [round(window_p95(w), 3) for w in ws]
        fired = lambda name, a, b: any(x["name"] == name and x.get("to") == "firing" and a <= x["t"] < b  # noqa: E731
                                       for x in trans)  # fmt: skip
        quiet_sit = sum(1 for x in trans if x["name"] == "SITEarlyWarning" and x.get("to") == "firing"
                        and e["t_quiet_start"] <= x["t"] < e["t_quiet_end"])  # fmt: skip
        actions = [
            a
            for a in audit
            if a.get("action") == "pause-batch-tier" and t0 <= a.get("wall", 0) < t1
        ]
        rows.append({"episode": e["name"], "arm": e["arm"], "steady_before": e["steady"],
                     "windows": len(ws), "requests": requests, "bad_ttft": bad_ttft,
                     "bad_availability": bad_avail,
                     "seconds_to_mitigation": None if e["t_mitigated"] is None else round(e["t_mitigated"] - t0, 1),
                     "tail_latency_breach": fired("TailLatencyBreach", t0, t1),
                     "sit_warning": fired("SITEarlyWarning", t0, t1),
                     "sit_warnings_in_quiet": quiet_sit,
                     "quiet_minutes": round((e["t_quiet_end"] - e["t_quiet_start"]) / 60, 1),
                     "actions": [a["event"] for a in actions], "window_p95_ttft": p95})  # fmt: skip
    (OUT / "summary.json").write_text(json.dumps(rows, indent=1))
    for r in rows:
        print(json.dumps({k: r[k] for k in ("episode", "bad_ttft", "bad_availability",
                                             "seconds_to_mitigation", "tail_latency_breach",
                                             "sit_warning", "sit_warnings_in_quiet")}))  # fmt: skip
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("phase", choices=["pilot", "check", "train", "fit", "deploy-detector",
                                      "eval", "analyze"])  # fmt: skip
    ap.add_argument("--k", default="auto",
                    help="batch-cpu replicas during the fault; auto: from the pilot (pilot.json)")  # fmt: skip
    ap.add_argument("--blocks", type=int, default=2)
    ap.add_argument("--max", type=int, default=99, help="at most this many new episodes")
    ap.add_argument("--tag", default="", help="check only: suffix of a repeated check's files")
    a = ap.parse_args()
    budget = Budget(a.max)
    # a SIGTERM must still run the `finally` that removes the fault and the authorization
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    if a.phase == "pilot":
        return pilot()
    if a.phase == "check":
        return check(chosen_k(a.k), a.tag)
    if a.phase == "train":
        fw = d.Forwards()
        try:
            for i in (1, 2, 3):
                episode(f"T{i}", "train", "A0", chosen_k(a.k), fw, budget)
        finally:
            fw.close()
        return 0
    if a.phase == "fit":
        return fit()
    if a.phase == "deploy-detector":
        return deploy_detector()
    if a.phase == "eval":
        return evaluate(chosen_k(a.k), a.blocks, budget)
    return analyze()


if __name__ == "__main__":
    raise SystemExit(main())
