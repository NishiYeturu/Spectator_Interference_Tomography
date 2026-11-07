"""Restore drill: lose the monitor's state volume, restore a backup into a new volume with the
documented procedure (docs/operations/DISASTER_RECOVERY.md, "Restore"), start the monitor, and
compare what came back with what was backed up. Writes a machine-made record; nothing in it is
typed by hand.

    python3 scripts/drills/restore_drill.py --mode fresh      # state comparison
    python3 scripts/drills/restore_drill.py --mode scheduled  # recovery point of the hourly job

Review 02 (defect 5, R6, V6) found that the first version restored onto the same claim, took its
backup seconds before stopping the monitor and compared nothing, so it could test neither the
recovery time objective, the recovery point objective nor the restored state. This version:

* **Loses the volume, reversibly.** The monitor is scaled to zero; the state PersistentVolume's
  reclaim policy is set to ``Retain`` and its claim ``state-monitor-0`` deleted, so the old volume
  survives as a released volume (nothing is deleted; the record names it). A new empty claim with
  the StatefulSet's template is created and the backup is restored into it.
* **fresh** mode: the load generator is stopped, the monitor's state is read, a backup is taken
  between two window closes, the state is read again (it must not have changed), then the volume
  is lost and restored. After recovery (the start-up grace keeps windows from closing for a
  minute) the state must equal the backed-up state: journal sequence (at least the backup's; the
  monitor journals its clock ticks), windows closed, counts by status, incidents, held request
  records, deduplication ids, streams, and the audit chain.
* **scheduled** mode: the newest backup written by the hourly CronJob is used as it is, with
  traffic running; the record gives the recovery point actually achieved (time and journal
  records between that backup and the loss) and checks the restored state against the backup's
  manifest.
* **Recovery time** is measured from the loss (the claim deleted) to the monitor's readiness.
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
COMPARE = ("windows_closed", "counts", "incidents_open", "records", "dedup_entries", "streams",
           "retired_streams", "next_window")  # fmt: skip


def log(timeline: list[dict[str, Any]], what: str, **detail: Any) -> None:
    entry = {"t": d.iso(time.time()), "what": what, **detail}
    timeline.append(entry)
    print(json.dumps(entry, default=str), flush=True)


def wait(cond: Any, timeout: float, step: float = 2.0) -> bool:
    t_end = time.time() + timeout
    while time.time() < t_end:
        if cond():
            return True
        time.sleep(step)
    return False


def status() -> dict[str, Any] | None:
    st = d.monitor("/v1/status")
    if not isinstance(st, dict):
        return None
    keep = (*COMPARE, "journal_last_seq", "last_checkpoint_seq", "config_revision")
    out = {k: st.get(k) for k in keep}
    inc = d.monitor("/v1/incidents") or []
    out["incident_ids"] = sorted(i.get("id") for i in inc if isinstance(i, dict)) if isinstance(
        inc, list) else None  # fmt: skip
    return out


def run_job(tl: list[dict[str, Any]], prefix: str) -> dict[str, Any] | None:
    job = f"{prefix}-{int(time.time())}"
    d.kubectl("create", "job", "--from=cronjob/monitor-backup", job)
    ok = wait(lambda: d.kubectl("get", "job", job, "-o", "jsonpath={.status.succeeded}",
                                check=False).strip() == "1", 300)  # fmt: skip
    out = d.kubectl("logs", f"job/{job}", check=False).strip()
    log(tl, "backup job", job=job, succeeded=ok, output=out[-600:])
    if not ok:
        return None
    return json.loads(out.splitlines()[-1])


def in_backup_pod(tl: list[dict[str, Any]], image: str, script: str, claim: str | None,
                  what: str) -> tuple[str, str]:  # fmt: skip
    """Run ``script`` in a one-off pod with the backups volume (and a state claim) mounted."""
    mounts = [{"name": "b", "mountPath": "/backups"}]
    vols: list[dict[str, Any]] = [
        {"name": "b", "persistentVolumeClaim": {"claimName": "monitor-backups"}}
    ]
    if claim:
        mounts.append({"name": "state", "mountPath": "/var/lib/sit"})
        vols.append({"name": "state", "persistentVolumeClaim": {"claimName": claim}})
    overrides = {"spec": {
        "securityContext": {"runAsUser": 10001, "runAsGroup": 10001, "fsGroup": 10001,
                            "runAsNonRoot": True, "seccompProfile": {"type": "RuntimeDefault"}},
        "containers": [{"name": "c", "image": image, "command": ["sh", "-c", script],
                        "securityContext": {"allowPrivilegeEscalation": False,
                                            "capabilities": {"drop": ["ALL"]}},
                        "volumeMounts": mounts}],
        "volumes": vols}}  # fmt: skip
    pod = f"{what}-{int(time.time())}"
    d.kubectl("run", pod, "--restart=Never", f"--image={image}",
              f"--overrides={json.dumps(overrides)}")  # fmt: skip
    wait(lambda: d.kubectl("get", "pod", pod, "-o", "jsonpath={.status.phase}",
                           check=False).strip() in ("Succeeded", "Failed"), 600)  # fmt: skip
    phase = d.kubectl("get", "pod", pod, "-o", "jsonpath={.status.phase}", check=False).strip()
    out = d.kubectl("logs", pod, check=False)
    log(tl, what, pod=pod, phase=phase, output=out[-1500:])
    d.kubectl("delete", "pod", pod, "--wait=false", check=False)
    return phase, out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=("fresh", "scheduled"), default="fresh")
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    out = Path(a.out or ROOT / f"results/drills/restore-{a.mode}")
    out.mkdir(parents=True, exist_ok=True)
    tl: list[dict[str, Any]] = []
    fw = d.Forwards()
    record: dict[str, Any] = {"procedure": "docs/operations/DISASTER_RECOVERY.md#restore",
                              "mode": a.mode, "build": d.build_info()}  # fmt: skip
    loadgen_replicas = None
    try:
        fw.ensure()
        image = d.kubectl("get", "statefulset", "monitor", "-o",
                          "jsonpath={.spec.template.spec.containers[0].image}").strip()  # fmt: skip
        if a.mode == "fresh":
            loadgen_replicas = (
                d.kubectl(
                    "get", "deployment", "loadgen", "-o", "jsonpath={.spec.replicas}", check=False
                ).strip()
                or "0"
            )
            d.kubectl("scale", "deployment/loadgen", "--replicas=0", check=False)
            log(tl, "load generator stopped", was=loadgen_replicas)
            time.sleep(150)  # requests in flight finish; their window closes (60 s + 30 s)
            # Windows close every minute even without traffic (at :30 wall-clock seconds, the
            # 60 s windows plus 30 s lateness), so the backup is bracketed between two closes and
            # retried if one fell inside: then the state before and after the backup is the
            # state the backup holds.
            info = None
            for attempt in range(3):
                while not 33.0 <= time.time() % 60 <= 37.0:
                    time.sleep(0.5)
                record["before_backup"] = status()
                info = run_job(tl, f"backup-restore-drill-{attempt}")
                record["after_backup"] = status()
                same = info is not None and all(
                    (record["before_backup"] or {}).get(k) == (record["after_backup"] or {}).get(k)
                    for k in COMPARE)  # fmt: skip
                log(tl, "backup bracket", attempt=attempt, unchanged=same,
                    before=record["before_backup"], after=record["after_backup"])  # fmt: skip
                if same:
                    break
            if info is None:
                record["result"] = "backup failed; nothing lost or restored"
                return 1
        else:
            listing = in_backup_pod(tl, image, "ls -1 /backups | grep '^backup-' | tail -1", None,
                                    "list-backups")[1].strip().splitlines()  # fmt: skip
            if not listing:
                record["result"] = "no scheduled backup found"
                return 1
            info = {"path": f"/backups/{listing[-1]}"}
        path = info["path"]
        _, manifest_out = in_backup_pod(
            tl, image, f"sit restore {path} --dir /tmp/x --verify-only && python3 -c \"import "
            f"tarfile,json; t=tarfile.open('{path}'); m=json.load(t.extractfile('manifest.json')); "
            f"print(json.dumps({{k: m.get(k) for k in ('created','journal_last_seq','checkpoint')}}))\"",
            None, "read-manifest")  # fmt: skip
        manifest = json.loads(manifest_out.strip().splitlines()[-1])
        record["backup"] = {"path": path, **manifest}
        record["at_loss"] = status()
        log(tl, "state at the loss", status=record["at_loss"])

        # -- the loss: the volume goes away (kept as a released volume, never deleted) --
        d.kubectl("scale", "statefulset/monitor", "--replicas=0")
        wait(lambda: not d.kubectl("get", "pods", "-l", "app.kubernetes.io/name=monitor", "-o",
                                   "name", check=False).strip(), 180)  # fmt: skip
        pv = d.kubectl("get", "pvc", "state-monitor-0", "-o", "jsonpath={.spec.volumeName}").strip()
        d.kubectl("patch", "pv", pv, "-p", '{"spec":{"persistentVolumeReclaimPolicy":"Retain"}}')
        t_loss = time.time()
        d.kubectl("delete", "pvc", "state-monitor-0", "--wait=true", timeout=180)
        log(tl, "state volume lost", claim="state-monitor-0", old_volume_retained=pv)
        record["old_volume"] = pv
        claim = {"apiVersion": "v1", "kind": "PersistentVolumeClaim",
                 "metadata": {"name": "state-monitor-0", "namespace": d.NS,
                              "labels": {"app.kubernetes.io/name": "monitor"}},
                 "spec": {"accessModes": ["ReadWriteOnce"],
                          "resources": {"requests": {"storage": "1Gi"}}}}  # fmt: skip
        subprocess.run(["kubectl", "--context", d.CTX, "apply", "-f", "-"], input=json.dumps(claim),
                       text=True, check=True, capture_output=True)  # fmt: skip
        log(tl, "new empty claim", claim="state-monitor-0")

        # -- the documented restore, into the new volume --
        phase, _ = in_backup_pod(tl, image, f"sit restore {path} --dir /var/lib/sit --verify-only "
                                 f"&& sit restore {path} --dir /var/lib/sit && ls -R /var/lib/sit "
                                 "| head -40", "state-monitor-0", "restore")  # fmt: skip
        new_pv = d.kubectl("get", "pvc", "state-monitor-0", "-o",
                           "jsonpath={.spec.volumeName}").strip()  # fmt: skip
        record["new_volume"] = new_pv
        d.kubectl("scale", "statefulset/monitor", "--replicas=1")
        ready = wait(lambda: d.kubectl("get", "pod", "monitor-0", "-o",
                                       "jsonpath={.status.containerStatuses[0].ready}",
                                       check=False).strip() == "true", 600)  # fmt: skip
        t_ready = time.time()
        recovered = [ln for ln in d.kubectl("logs", "monitor-0", check=False).splitlines()
                     if "recovered" in ln][:2]  # fmt: skip
        log(tl, "monitor ready", ready=ready, recovery_time_s=round(t_ready - t_loss, 1),
            recovered=recovered)  # fmt: skip
        # the port-forward to the new pod can take a few seconds; the first scheduled run read
        # nothing 3 s after readiness and so could not compare the journal sequence
        after = None
        for _ in range(45):
            fw.ensure()
            after = status()
            if after is not None:
                break
            time.sleep(2)
        record["after_restore"] = after
        log(tl, "state after the restore", status=after)
        verify = subprocess.run(["kubectl", "--context", d.CTX, "-n", d.NS, "exec", "monitor-0",
                                 "--", "sit", "audit", "verify",
                                 "/var/lib/sit/audit/actions.jsonl"],
                                capture_output=True, text=True)  # fmt: skip
        log(tl, "audit verify", returncode=verify.returncode,
            output=(verify.stdout + verify.stderr)[-400:])  # fmt: skip

        checks: dict[str, Any] = {
            "restore_pod_succeeded": phase == "Succeeded", "monitor_ready": ready,
            "audit_chain_verified": verify.returncode == 0,
            "new_volume_differs_from_old": bool(new_pv) and new_pv != pv,
            "journal_seq_at_least_backup": (after or {}).get("journal_last_seq", -1)
            >= (manifest.get("journal_last_seq") or 0),
        }  # fmt: skip
        if a.mode == "fresh" and after:
            ref = record["after_backup"] or {}
            checks["backup_did_not_change_state"] = all(
                record["before_backup"].get(k) == ref.get(k) for k in COMPARE)  # fmt: skip
            checks["state_equal_to_backup"] = {k: after.get(k) == ref.get(k) for k in COMPARE}
            checks["incidents_equal"] = after.get("incident_ids") == ref.get("incident_ids")
        record["checks"] = checks
        lost_records = None
        if record["at_loss"] and manifest.get("journal_last_seq") is not None:
            lost_records = record["at_loss"]["journal_last_seq"] - manifest["journal_last_seq"]
        record["recovery_point"] = {
            "backup_created": manifest.get("created"), "loss_at": t_loss,
            "seconds_of_input_lost": round(t_loss - float(manifest.get("created") or t_loss), 1),
            "journal_records_lost": lost_records}  # fmt: skip
        record["recovery_time_s"] = round(t_ready - t_loss, 1)
        ok = all(v if isinstance(v, bool) else all(v.values()) for v in checks.values())
        record["result"] = "restored into a new volume; state as backed up" if ok else \
            "check the timeline and the failed checks"  # fmt: skip
        return 0 if ok else 1
    finally:
        if loadgen_replicas is not None:
            d.kubectl("scale", "deployment/loadgen", f"--replicas={loadgen_replicas}", check=False)
            log(tl, "load generator restored", replicas=loadgen_replicas)
        fw.close()
        record["timeline"] = tl
        (out / "record.json").write_text(json.dumps(record, indent=1, default=str))


if __name__ == "__main__":
    raise SystemExit(main())
