# Review 09: Kubernetes architecture, controllers and cloud infrastructure

Internal AI review (reviewer 09). Read-only; nothing was run against the cluster. Times are UTC, 2026-11-07.

## 1. Scope and what you examined

- **Manifests and rules:** `deploy/k8s/**`, `deploy/config/*.yaml`, `alertmanager.yml`, `sit-rules.yaml`.
- **Code:** `src/sit/ops/{actions,service,gateway,config}.py` and `tests/test_ops_actions.py` (`actions.py` changed at 06:04 and was re-read).
- **Scripts:** `kind-up.sh`, `netpol-test.sh`, `check-k8s.sh`, `check_manifests.py`, `deploy-gke.sh`, `drill.py`.
- **Cloud:** `deploy/terraform/gcp/*.tf`, `.github/workflows/deploy.yml`.
- **Docs:** platform and operations docs.
- **Results:** `results/drills/superseded/*` (the only drill records; none new by 06:15) and `results/operations/kind-2026-11-07/2026-11-07T0540-oom-llm-stable/` (events.json, audit.json, pods.json, node-oom-kills.txt).

## 2. Major defects

1. **Both real enforcement actions on the cluster undid themselves.**
   - audit.json records 2–4 and 14–16 show `rollback-canary` applied at 05:06:03 and 05:51:02, then `rolled_back` ("verification failed") 64 s and 63 s later.
   - events.json shows `llm-canary` going 1→0→1 at the same times.
   - Cause: the Scale subresource omits `spec.replicas` when it is 0 (upstream autoscaling/v1 tag `replicas,omitempty`). The old read therefore failed until `verify_timeout` (60 s, `actions.yaml:26`). Both policy actions scale to 0 (`actions.yaml:16,34`), so neither could ever hold.
   - `superseded/README.md` blamed node recovery instead.
   - The read was fixed at 06:04 (`actions.py:414`, tested against a fake server). No cluster run has shown `succeeded` yet.
   - Drills C5 and C6 expect `rolled_back` and `interrupted` (`drill.py:650-667`), which are exactly what the bug produced, so earlier passes prove nothing.

2. **The action controller is not a well-behaved controller.**
   - Verification re-reads the `spec.replicas` it just wrote (`actions.py:683-700`) and never checks `status.replicas` or availability.
   - An execution key is final for its incident (`actions.py:580-583`), so a later writer is neither detected nor corrected.
   - Both targets pin `replicas` in their manifests (`llm.yaml:144`, `batch.yaml:22`), and both deploy paths apply with `--server-side --force-conflicts` (`kind-up.sh:107-108`, `deploy-gke.sh:75`). Any redeploy therefore reverses a rollback while its incident is still open, contradicting `ARCHITECTURE.md:115` and `actions.yaml:11-13`.
   - The same conflict already happened with an HPA. `llm-stable` dropped from 2 to 1 replica at 04:36:49, 04:47:23 and 05:10:05, each within a second of a redeploy, and the only HPA rescale event is "New size: 2" (events.json).
   - Patches carry no resourceVersion or field manager (`actions.py:416-419`).

3. **The kill switch does not survive routine operations.**
   - The ConfigMap is generated with `state=off` (`base/kustomization.yaml:38-40`), so every apply resets an engaged switch.
   - The API switch lives only in memory (`service.py:717-728`), and `_recover` skips audit records that carry no key (`actions.py:526-533`). A monitor restart therefore releases it, and monitor-0 was restarted five times between 04:20 and 05:31 (events.json).

4. **The cloud path cannot deploy as written, so "validated" means schema-checked only.**
   - (a) `overlays/gke/kustomization.yaml:38-42` sets a 2Gi memory request but keeps the 1536Mi limit (`llm.yaml:92-97`). The API server rejects requests above limits, and neither kubeconform nor `check_manifests.py` checks for this (`check-k8s.sh:17-18`).
   - (b) Nodes are private (`main.tf:86-89`) with no NAT, yet six images, including the model server, come from public registries (overlay lines 14-22).
   - (c) The CI identity can only push images (`main.tf:196-208`), not the deploy account `deploy.yml:60` expects, and `master_authorized_cidrs` is empty by default (`variables.tf:40-44`).
   - (d) Rollback runs only when the verify step fails (`deploy.yml:98`). It is skipped when a rollout never becomes ready (`deploy-gke.sh:76-78`) and on a 60-minute cancel (`deploy.yml:41`), and model servers are never rolled back.

5. **Termination budgets do not match request lifetimes, and probe timeouts restart the platform.**
   - The gateway's 130 s grace (`gateway/deployment.yaml:23`) is moot: `run_app` gets no `shutdown_timeout` (`gateway.py:565-566`), and aiohttp 3.14.5 defaults to 60 s. Streams lasting 60–120 s are cut on every rollout and scale-down.
   - Model servers have no preStop hook and use the default 30 s grace (`llm.yaml` sets neither).
   - The monitor's 45 s grace (`statefulset.yaml:23`) must cover 3 s of preStop, up to 20 s of queue drain, up to 20 s waiting for actions, and the final checkpoint (`service.py:852-867`).
   - All probes use the default 1 s timeout, and the gateway has no startupProbe. Liveness killed both gateways at 05:05:13-14, and monitor liveness timed out twice.

6. **Autoscaling on the 2-vCPU node adds contention and changes drill conditions.**
   - The kind overlay requests 200m for each model server (`overlays/kind:40-44`), and the HPA targets 80% of that (`inference/hpa.yaml:11`). It therefore trips at 160m, while baseline load uses about half a CPU (`loadgen.yaml:29`).
   - The HPA hit its maximum three times, putting three CPU-bound servers on two vCPUs. The same drill ran with 2 stable replicas in run1 and 1 in run2.
   - The HPAs got no metrics from 05:05:39 to at least 05:58:00 (over 200 events each), and no alert rule covers HPA health (`sit-rules.yaml:283-649`).
   - The canary restored by the controller hit "Insufficient cpu" at 05:07:44.

7. **The singleton monitor has no safe rollout or rollback on kind, and alerts about it go only to it.**
   - Images use the mutable tag `sit:dev`, and each rebuild triggers `rollout restart` (`kind-up.sh:110-117`). A StatefulSet deletes the old pod before creating the new one, so a missing image caused a 10-minute outage (ImagePullBackOff, 04:36:54–04:47:08).
   - Because the pod template never changes, `rollout undo` cannot restore earlier code (contradicting `ROLLBACK.md:9-10`).
   - All Alertmanager receivers are the monitor itself (`alertmanager.yml:44-58`), so MonitorDown reaches only the component that is down (contradicting `ARCHITECTURE.md:95`).

## 3. Minor defects

- **Dangling references:** `CAPACITY.md` (`overlays/kind:39`), `DRILLS.md` (`ARCHITECTURE.md:104`), `BENCHMARKS.md` (`DISASTER_RECOVERY.md:15`), the terraform `README.md` (`main.tf:6`), and an OPERATING_RECORD "Run 2" that does not exist (`llm.yaml:8`).
- **Singleton readiness:** readiness fails at 90% queue depth (`service.py:654`), which removes the only monitor endpoint.
- **Sharding:** the shard index is static config (`config.py:309`), so a second replica would split streams and run two controllers without leader election.
- **Backups:** BackupStale and ScheduledCheckFailing (`sit-rules.yaml:614-631`) cannot fire for a CronJob that has never succeeded. The backup PVC first appeared at 05:30:33. On kind, backups sit on the same node as the state they protect.
- **Restore across zones:** the restore pod mounts two ReadWriteOnce claims (`DISASTER_RECOVERY.md:53-63`), which may be in different zones on a regional cluster.
- **Backup identity:** the bucket identity is bound to the controller's service account (`main.tf:158-163`), while the backup job runs with its token disabled (`cronjobs.yaml:77`).
- **Secret selection:** the "current" Secret is picked by `tail -1` in `deploy-gke.sh:66` but by `head -1` in `deploy.yml:89`. Either can select a stale checkpoint key.
- **No real canary path:** canary and stable share image placeholders set globally (`llm.yaml:47,70,168,191`). "Change it alone" (`RELEASE_PROCESS.md:82`) is therefore out-of-band and is reverted by the next apply.
- **Environment label:** `deployment.environment.name=kind` is hard-coded in base (`gateway/deployment.yaml:50`).
- **NetworkPolicy test:** `netpol-test.sh` has no positive control for blocked targets, and its "8/8" result (`THREAT_MODEL.md:100`) is not saved.
- **Unproven memory fix:** llm-stable was OOM-killed at its limit around 05:30:48 and 05:51:08. Its ReplicaSet `c697f5ff` has been unchanged since 04:18:53, so the `--cache-ram 128` fix (`llm.yaml:5-8`) has not run on the cluster.

## 4. Missing technical evidence

- **No accepted drill record**, although `ROLLBACK.md:8-16` cites 13 drills as exercised.
- **No successful enforcement**: zero `succeeded` actions.
- **No restore record**: one manual backup ran at 05:33, yet `DISASTER_RECOVERY.md:82` claims a restore.
- **No server-side dry run** of either overlay.
- **No measurement of in-flight loss** during rollouts or scale-downs.

## 5. Reproducibility concerns

- **No image or capacity record:** drill summaries record no image digests or replica counts, and `sit:dev` is mutable.
- **Live config edits:** the harness edits the hashed ConfigMap in place (`drill.py:165-198,731-747`). An interrupted drill left an enforce authorization that later acted on a restart-induced incident (`superseded/README.md`).
- **Changing conditions:** HPA state, metric availability and sandbox restarts varied between runs.
- **Different policy enforcement:** on kind, a firewall add-on enforces the NetworkPolicies, so results do not carry over to the cloud dataplane.

## 6. Security or operational risks

- **Already covered:** the non-durable kill switch (Major 3) and self-routed alerts (Major 7).
- **Prometheus shutdown:** `--web.enable-lifecycle` (`prometheus.yaml:103`) lets any pod allowed on port 9090 call `/-/quit` without authentication.
- **Combined credentials:** in the cloud overlay, the monitor holds both scale rights and bucket-write credentials.
- **Shared image:** one bad `sit` image takes down the monitor and every gateway that restarts.

## 7. Concrete remediation requirements

- **R1. Verify observed state.** Check that `status.replicas` and `availableReplicas` equal the desired count (`get deployments`), and record what was observed.
- **R2. Stop overwriting managed replica counts.** Remove `replicas` from HPA- and controller-managed workloads, drop `--force-conflicts`, and alert on drift while an incident is open.
- **R3. Make the kill switch durable.** Persist the API kill switch on the state volume. Create the ConfigMap switch once, outside the generator.
- **R4. Fix the cloud path.** In `overlays/gke`, set limits ≥ requests. Add NAT or mirror the images. Define the deploy identity, RBAC and control-plane access in code. Roll back on `failure() || cancelled()`, including the model servers.
- **R5. Align termination and probes.** Gateway `shutdown_timeout` ≥ 125 s. Model servers get a preStop hook and grace ≥ 130 s. Monitor grace ≥ 43 s plus checkpoint p99. Liveness `timeoutSeconds` ≥ 3, and the gateway gets a startupProbe.
- **R6. Fix autoscaling on kind.** Disable HPAs on kind or set requests to measured usage. Alert on `ScalingActive=false` and on `rolled_back` or `failed` actions.
- **R7. Make monitor rollouts and alerting safe.** Use digests or unique tags on kind. Add an alert receiver that does not depend on the monitor.
- **R8. Fix the documentation.** Repair dangling references, write Run 2, and remove claims that have no record.

## 8. Verification tests you would require

- **V1.** Enforce `rollback-canary` on kind. Pass: `succeeded`, with spec and status replicas at 0 for 10 minutes.
- **V2.** Re-run `kind-up.sh` after V1. Pass: the canary stays at 0, or a drift alert fires within 2 minutes.
- **V3.** Engage both switches, restart monitor-0 and re-run `kind-up.sh`. Pass: `sit_kill_switch_engaged` stays 1 and the next enforce is `blocked`.
- **V4.** In CI, run `kubectl apply --dry-run=server` on both rendered overlays against a 1.33 API server. Pass: zero errors.
- **V5.** Delete a gateway pod, and a model-server pod during scale-down, mid 100 s stream. Pass: the stream completes with HTTP 200.
- **V6.** Run C5. Pass only if `last_read` is 1, not "read failed".
- **V7.** Repeat a drill. Pass: identical per-sample replica counts. A promtool test covers the HPA alert.
- **V8.** Restore a backup into a fresh PVC. Pass: `sit audit verify` succeeds and `journal_last_seq` matches the backup manifest.

## 9. Residual uncertainty

Not determined:
- the cause of the metrics-API outage;
- whether the running `sit:dev` contains the 06:04 fix;
- whether llama-server drains in-flight requests on SIGTERM;
- whether the provider mirrors public images without NAT;
- whether Autopilot permits the `nodes/proxy` scrape (`prometheus.yaml:54-71`).

Drills now running may change Section 4.

## 10. Verdict

**Reject.** The manifests are carefully hardened, with restricted Pod Security, narrow RBAC, pinned digests, PDBs and default-deny ingress, but the platform's own records contradict its Kubernetes claims. Both enforcement actions on the cluster reversed themselves. The controller cannot hold a change against a redeploy or an HPA, and the recorded HPA resets show that kind of conflict actually happening. The kill switch is lost on routine restarts, the cloud path would fail on its first apply, and no drill record has been accepted. Resubmit once R1–R5 are implemented and V1–V5 and V8 pass with committed records.
