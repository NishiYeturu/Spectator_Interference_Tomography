"""Restore drill: back the monitor up, stop it, restore the backup into its state volume with the
documented procedure (docs/operations/DISASTER_RECOVERY.md, "Restore"), start it, and check
what came back. Writes a machine-made record; nothing in it is typed by hand.

    python3 scripts/drills/restore_drill.py [--out results/operations/kind-2026-11-07/restore-drill]

Uses the local kind cluster (context kind-sit). The restore moves the existing state aside
(``pre-restore-<time>``), never deletes it. Telemetry sent while the monitor is stopped and older
than the allowed lateness when it returns is counted ``late``: that gap is part of the record.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import drill as d

ROOT = Path(__file__).resolve().parents[2]


def log(timeline: list[dict[str, Any]], what: str, **detail: Any) -> None:
    entry = {"t": d.iso(time.time()), "what": what, **detail}
    timeline.append(entry)
    print(json.dumps(entry), flush=True)


def wait(cond: Any, timeout: float, step: float = 2.0) -> bool:
    t_end = time.time() + timeout
    while time.time() < t_end:
        if cond():
            return True
        time.sleep(step)
    return False


def status_digest() -> dict[str, Any] | None:
    st = d.monitor("/v1/status")
    if not isinstance(st, dict):
        return None
    keep = ("streams", "windows_closed", "counts", "incidents_open", "alerts_firing", "revision")
    return {k: st.get(k) for k in keep if k in st} | {"engine": st.get("engine")}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "results/operations/kind-2026-11-07/restore-drill"))
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    tl: list[dict[str, Any]] = []
    fw = d.Forwards()
    record: dict[str, Any] = {"procedure": "docs/operations/DISASTER_RECOVERY.md#restore",
                              "build": d.build_info()}  # fmt: skip
    try:
        fw.ensure()
        record["before"] = status_digest()
        log(tl, "status before", status=record["before"])
        job = f"backup-restore-drill-{int(time.time())}"
        d.kubectl("create", "job", "--from=cronjob/monitor-backup", job)
        ok = wait(lambda: d.kubectl("get", "job", job, "-o",
                                    "jsonpath={.status.succeeded}", check=False).strip() == "1", 300)  # fmt: skip
        backup_out = d.kubectl("logs", f"job/{job}", check=False).strip()
        log(tl, "backup", job=job, succeeded=ok, output=backup_out[-500:])
        if not ok:
            record["result"] = "backup failed; nothing restored"
            return 1
        path = json.loads(backup_out.splitlines()[-1])["path"]
        t_stop = time.time()
        d.kubectl("scale", "statefulset/monitor", "--replicas=0")
        gone = wait(lambda: not d.kubectl("get", "pods", "-l", "app.kubernetes.io/name=monitor",
                                          "-o", "name", check=False).strip(), 180)  # fmt: skip
        log(tl, "monitor stopped", pod_gone=gone)
        overrides = {"spec": {
            "securityContext": {"runAsUser": 10001, "runAsGroup": 10001, "fsGroup": 10001,
                                "runAsNonRoot": True, "seccompProfile": {"type": "RuntimeDefault"}},
            "containers": [{"name": "restore", "image": "IMAGE", "command": ["sh", "-c",
                f"sit restore {path} --dir /var/lib/sit --verify-only && "
                f"sit restore {path} --dir /var/lib/sit --force && ls /var/lib/sit"],
                "securityContext": {"allowPrivilegeEscalation": False,
                                    "capabilities": {"drop": ["ALL"]}},
                "volumeMounts": [{"name": "state", "mountPath": "/var/lib/sit"},
                                 {"name": "b", "mountPath": "/backups"}]}],
            "volumes": [{"name": "state", "persistentVolumeClaim": {"claimName": "state-monitor-0"}},
                        {"name": "b", "persistentVolumeClaim": {"claimName": "monitor-backups"}}]}}  # fmt: skip
        image = d.kubectl("get", "statefulset", "monitor", "-o",
                          "jsonpath={.spec.template.spec.containers[0].image}").strip()  # fmt: skip
        overrides["spec"]["containers"][0]["image"] = image
        pod = f"restore-{int(time.time())}"
        d.kubectl("run", pod, "--restart=Never", f"--image={image}",
                  f"--overrides={json.dumps(overrides)}")  # fmt: skip
        done = wait(lambda: d.kubectl("get", "pod", pod, "-o", "jsonpath={.status.phase}",
                                      check=False).strip() in ("Succeeded", "Failed"), 300)  # fmt: skip
        phase = d.kubectl("get", "pod", pod, "-o", "jsonpath={.status.phase}", check=False).strip()
        restore_out = d.kubectl("logs", pod, check=False)
        log(tl, "restore", pod=pod, finished=done, phase=phase, output=restore_out[-1500:])
        d.kubectl("delete", "pod", pod, "--wait=false", check=False)
        d.kubectl("scale", "statefulset/monitor", "--replicas=1")
        ready = wait(lambda: d.kubectl("get", "pod", "monitor-0", "-o",
                                       "jsonpath={.status.containerStatuses[0].ready}",
                                       check=False).strip() == "true", 600)  # fmt: skip
        t_ready = time.time()
        recovered = [ln for ln in d.kubectl("logs", "monitor-0", check=False).splitlines()
                     if '"recovered"' in ln or "recovered" in ln][:3]  # fmt: skip
        log(tl, "monitor ready", ready=ready, seconds_stopped=round(t_ready - t_stop, 1),
            recovered=recovered)  # fmt: skip
        verify = subprocess.run(["kubectl", "--context", d.CTX, "-n", d.NS, "exec", "monitor-0", "--",
                                 "sit", "audit", "verify", "/var/lib/sit/audit/actions.jsonl"],
                                capture_output=True, text=True)  # fmt: skip
        log(
            tl,
            "audit verify",
            returncode=verify.returncode,
            output=(verify.stdout + verify.stderr)[-500:],
        )
        fw.ensure()
        time.sleep(5)
        record["after"] = status_digest()
        log(tl, "status after", status=record["after"])
        record.update({"backup": path, "restore_phase": phase, "monitor_ready": ready,
                       "seconds_from_stop_to_ready": round(t_ready - t_stop, 1),
                       "audit_chain_verified": verify.returncode == 0})  # fmt: skip
        record["result"] = ("restored and recovered" if ready and phase == "Succeeded"
                            and verify.returncode == 0 else "check the timeline")  # fmt: skip
        return 0 if record["result"] == "restored and recovered" else 1
    finally:
        fw.close()
        record["timeline"] = tl
        (out / "record.json").write_text(json.dumps(record, indent=1, default=str))


if __name__ == "__main__":
    raise SystemExit(main())
