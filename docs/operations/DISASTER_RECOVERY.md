# Disaster recovery

What can be lost, how it is protected, and how to get it back. The serving path (gateway, model
servers) is stateless: its recovery is a redeploy. The state worth protecting is the monitor's:
its journal, checkpoints and action audit log, on the `state` volume of the `monitor`
StatefulSet. Prometheus's TSDB (7 days) and Grafana are rebuilt from configuration; losing their
history loses dashboards' past, not the record of incidents or actions.

## Objectives

Targets, and what has actually been measured. Review 02 (defect 5) found that this table cited
measurements and drills that did not exist; each line now says which evidence it has.

| | Target | How | Evidence |
|---|---|---|---|
| Recovery point (state volume lost) | at most 1 hour of input | hourly backup CronJob (`monitor-backup`, minute 17); `BackupStale` 75 minutes after the last success | the `scheduled` restore drill restored the newest hourly backup: 10 minutes (1,747 journal records) of input lost (`results/drills/restore-scheduled/record.json`); the window outputs are not in the hourly backup, so they are lost with the volume (copied beforehand for the drills) |
| Recovery point (monitor crash, volume intact) | nothing acknowledged is lost | write-ahead journal; `ack: durable` acknowledges a batch only once it is journaled (`fsync: interval`, 200 ms: a machine crash can lose the records appended in the last 200 ms before it, plus however long the monitor's event loop was delayed (stalls of up to 0.67 s measured at the stream bound, I40); the timer guarantees this since round 2 of the final review on 2026-11-07: before, a record could wait 300 ms, and earlier still until the next append) | unit tests (`tests/test_ops_storage.py::test_recovery_equals_never_stopping`, `::test_sigkill_during_writes_never_corrupts_the_journal`); on the cluster, drill 14 killed the process and recovery replayed 162 journal records with none failed (`results/drills/monitor-crash/`). No drill compares what the gateway was told was accepted with what the monitor holds afterwards, so "nothing acknowledged is lost" rests on the unit tests |
| Recovery time (monitor crash) | ready within 60 s of the restart | newest valid checkpoint + journal replay | measured on the cluster, with the low traffic of the local deployment: drill 14 (process killed from the node) was ready again within one 6 s sample, the recovery itself taking 0.50 s for 162 replayed records; drill 15 (newest checkpoint corrupted, then killed) 0.55 s for 228 records from the previous checkpoint (`results/drills/monitor-crash/recovery-gauges.json`, `results/drills/checkpoint-corruption/recovery-gauges.json`). At the stream bound a checkpoint takes 0.21 s to load (third harness, 1,000 streams); a long journal tail would add replay time not measured here |
| Recovery time (state volume lost) | 15 minutes, by hand | restore the newest backup into a new volume (below) | measured: ready 15.1 s after the volume was lost, with the restored state equal to the backed-up state in every compared field (`results/drills/restore-fresh/record.json`); by hand, add the time to notice and to run the procedure |
| Zone lost (GKE regional cluster, designed) | none set | the state and backup volumes are zonal persistent disks: losing their zone loses both | none; a regional persistent-disk StorageClass for both volumes, or the off-cluster copy below, would bound it |
| Cluster lost | none set | manifests, configuration, rules and dashboards are in Git; the monitor's backups are on a volume of the same cluster | none: without an off-cluster copy (designed, not implemented), the monitor's state is lost with the cluster |

## What protects what

| Failure | Protection | Evidence |
|---|---|---|
| monitor process crash | journal + checkpoints; StatefulSet restarts the pod | `tests/test_ops_storage.py::test_recovery_equals_never_stopping`, `::test_sigkill_during_writes_never_corrupts_the_journal`; drill 14 passed (the process killed from the node, not a pod deletion, which would let it shut down gracefully) |
| newest checkpoint corrupt | SHA-256 and HMAC checks; recovery falls back to an older checkpoint and replays more journal | `tests/test_ops_storage.py::test_damaged_newest_checkpoint_falls_back_to_the_previous`; drill 15 passed: the corrupted checkpoint failed its MAC check and recovery used the previous one (the monitor's log lines are in the drill's record) |
| torn journal tail | truncated on open; damage elsewhere stops recovery instead of skipping inputs | `tests/test_ops_storage.py::test_torn_tail_is_truncated_and_middle_damage_refused` |
| checkpoints not writable | the journal keeps accepting inputs; `CheckpointStale` | drill C8 planned |
| state volume or node lost | hourly backups on a separate volume; restore into a new volume (below) | `tests/test_ops_backup.py` (round trip, tampering, a failed restore leaves the state untouched); the restore drill |
| state volume filling up | outputs rotated by size; journal compacted after each checkpoint; `StateVolumeFillingUp` projects the free space 12 hours ahead | promtool scenario 12; [CAPACITY.md](CAPACITY.md) has the disk budget |
| tampered audit log | hash chain; `sit audit verify` | `test_tampering_with_the_audit_log_is_detected` |

A backup on a volume of the same cluster does not survive the loss of the cluster's storage.
On GKE, copy the backups off the cluster (the Terraform creates a versioned GCS bucket for them);
the copy job is designed, not implemented, because there is no GKE deployment.

## Backups

`monitor-backup` (CronJob, hourly at :17) runs `sit backup`: it asks the monitor for
`GET /v1/backup` (operator token). The monitor takes a fresh checkpoint, then, in its event loop
and without awaiting anything, opens the newest checkpoint, the journal segments still on disk and
the audit log and records their sizes (a consistent snapshot: the journal flushes every record).
A worker thread writes the gzipped archive from those open files to a temporary file on the state
volume, with a manifest of SHA-256 hashes, and the archive is streamed to the job
([../../src/sit/ops/backup.py](../../src/sit/ops/backup.py)). Neither side holds the state in
memory: the monitor needs a few MiB whatever the state's size, and the job streams to disk,
verifies the archive against its manifest before it replaces anything, and keeps the newest 48
in the `monitor-backups` volume. Disk: the temporary archive on the state volume while it is
served (compressed checkpoint plus journal), and 48 archives on the backups volume
([CAPACITY.md](CAPACITY.md)). By hand:

```bash
k create job --from=cronjob/monitor-backup backup-manual-$(date +%s)
k exec monitor-0 -- ls /var/lib/sit/checkpoints          # what a backup will contain
```

## Restore

1. Stop the monitor so nothing writes the state while it is replaced:
   `k scale statefulset/monitor --replicas=0`. Gateways buffer telemetry meanwhile (bounded) and
   the conventional alerts keep working.
2. Mount the state volume and the backups in a one-off pod (the monitor's image has `sit`):

   ```bash
   k run restore --rm -it --restart=Never --image=sit:dev --overrides='{"spec":{
     "securityContext":{"runAsUser":10001,"runAsGroup":10001,"fsGroup":10001,"runAsNonRoot":true,
       "seccompProfile":{"type":"RuntimeDefault"}},
     "containers":[{"name":"restore","image":"sit:dev","command":["sh"],"stdin":true,"tty":true,
       "securityContext":{"allowPrivilegeEscalation":false,"capabilities":{"drop":["ALL"]}},
       "volumeMounts":[{"name":"state","mountPath":"/var/lib/sit"},{"name":"b","mountPath":"/backups"}]}],
     "volumes":[{"name":"state","persistentVolumeClaim":{"claimName":"state-monitor-0"}},
                {"name":"b","persistentVolumeClaim":{"claimName":"monitor-backups"}}]}}'
   ```

3. In that pod: check the archive, then restore it. The restore writes every member into a
   staging directory on the volume and checks its hash; only when all are written and verified
   does it move existing state aside into `/var/lib/sit/pre-restore-<time>/` (never deleted) and
   rename the staged directories into place, so a bad archive or a full volume leaves the existing
   state as it was. Into a new, empty volume, `--force` is not needed:

   ```bash
   sit restore /backups/backup-<time>.tar.gz --dir /var/lib/sit --verify-only
   sit restore /backups/backup-<time>.tar.gz --dir /var/lib/sit --force
   ```

4. Start the monitor: `k scale statefulset/monitor --replicas=1`. Its log line `recovered` names
   the checkpoint and the number of journal records replayed; `sit status` shows the streams,
   incidents and action history; `sit audit verify /var/lib/sit/audit/actions.jsonl` checks the
   audit chain.
5. Events the gateways sent while the monitor was stopped and that are older than the allowed
   lateness are counted `late` and dropped; the affected windows show missing telemetry. Write the
   gap into an incident.

**Volume lost.** When the state volume itself is gone, scale the monitor to zero, create a new
claim named `state-monitor-0` with the StatefulSet's template (1 Gi, `ReadWriteOnce`), and run
steps 2-4 against it: the StatefulSet adopts a claim with its expected name.

The procedure on the cluster is exercised by `scripts/drills/restore_drill.py`: `--mode fresh`
stops the load, backs up, loses the volume (the old PersistentVolume is set to `Retain` and kept,
never deleted), restores into a new claim, and compares the recovered state with the backed-up
one (journal sequence, windows closed, counts, incidents, held records, deduplication ids,
streams, audit chain); `--mode scheduled` uses the newest hourly backup with traffic running and
records the recovery point achieved. Both ran on 2026-11-07 and passed every check: `fresh` was
ready 15.1 s after the loss with the state equal to the backup's, `scheduled` 15.5 s with 9.8
minutes of input lost (`results/drills/restore-fresh/`, `results/drills/restore-scheduled/`; an
earlier `scheduled` run is in `results/drills/superseded/`). These times are the procedure run by
the script; by hand, add the time to notice and to type it. The library round trip (backup, restore into an empty
directory, recover, compare the engine's state; refusal of tampered archives, path traversal and
links; a failed restore that moves nothing) is in `tests/test_ops_backup.py` and
`tests/test_ops_capacity.py`.

## Rebuilding everything

```bash
kind delete cluster --name sit            # or a new machine
MODEL_DIR=/path/to/models KIND_NETPOL=kube-router scripts/local/kind-up.sh
# then restore the monitor's newest backup as above
```

Secrets are regenerated by `scripts/local/make-secrets.sh` if absent; with a restored state, use
the original checkpoint key (`.secrets/checkpoint-key`), or the monitor refuses the restored
checkpoints (their HMAC does not verify) and falls back to replaying the journal from an empty
state, which is correct only if the journal still holds every record.
