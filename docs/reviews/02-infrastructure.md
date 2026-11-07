# Review 02: Infrastructure and capacity

Internal AI review (reviewer 02). Read-only; nothing was run. Times are UTC, 2026-11-07.

## 1. Scope and what you examined

- Documents: `docs/operations/{CAPACITY,COSTS,DISASTER_RECOVERY,DRILLS,OPERATING_RECORD,RUNBOOKS}.md`, `docs/platform/{BENCHMARKS,OBSERVABILITY}.md`, reviews 05-10 and REVIEW_BOARD.md.
- Code at `wip/during-e1` (3a53d9f): `src/sit/ops/{engine,service,state,journal,backup,sharding,replay,config,cli}.py`, `experiments/bench_ops*`, `deploy/{config,k8s,terraform/gcp}`, `scripts/cloud/deploy-gke.sh`, the deploy workflow and `scripts/drills/`.
- Results: all of `results/bench-ops/`, `drills/` and `operations/`.

I recomputed every BENCHMARKS.md table value from the raw JSON, and all match. All ten COSTS.md figures are correct, and so are the cloud overlay's requests (2.51 vCPU and 5.06 GiB at autoscaler minimums). I dated each run against `git log`.

## 2. Major defects

1. **The headline ingest rate is a 20 s burst that the deployed configuration cannot sustain.** CAPACITY.md:50-52 and BENCHMARKS.md:93-95 give about 40,000 requests (120,000 events) per second.
   - **No steady state.** The 20 s run (bench_ops.py:418) ended before the first checkpoint (:198), with all terminal times in a 5 s band (:222): no checkpoint, at most one window close. It counted HTTP acceptance (:231-233); engine refusals never reach clients (service.py:763-768).
   - **Caps.** Both in-flight caps count finished requests until their window closes 30-90 s later (engine.py:409-415, 533-542). Under sit.yaml:13-14 refusals start near 1,090 req/s per stream and 5,400 req/s overall: about 1,400 req/s with the 4:1 split, 30x below the headline. REVIEW_BOARD.md:90 says only the per-stream cap still counts finished records; the global cap does too.
   - **Disk and memory.** The journal keeps two to three minutes of input (three 60 s checkpoints, sit.yaml:38-39). At 120,000 events/s that is 0.7-1.1 GB even at 50 B per event (a journaled event carries stream, id, phase and time, events.py:165-166), on a 1 Gi volume shared with checkpoints and outputs (statefulset.yaml:87). Deduplication ids (λ×600-660 s, engine.py:518, 541-546) are unsized in CAPACITY.md:58-60; at review 06's ~200 B each, they reach about 0.7 GB at 5,000 req/s.

2. **The benchmarks measure an unidentified build, labelled "current version" (BENCHMARKS.md:44).**
   - **No commit.** Runs took place 06:12:16-06:16:50 on "head", the uncommitted tree `/home/claude/sit-2/src/sit`. `meta()` records no commit, dirty flag or load (bench_ops.py:382-389, 408).
   - **Changed paths.** Later commits changed what was measured: c7ec2a9 (each event parsed three times: service.py:729; replay.py:85, 123), 192c2b4 (expiry map, engine.py:416-430; `Fraction` comparisons, rolling.py:185-205), de44471 (global cap) and 346656e (event-bounded queue).
   - **Unsourced figure.** "360 bytes" per in-flight request (CAPACITY.md:55-57; sit.yaml:14) has no script or result file. Review 06 R11's commit requirement is unmet, yet REVIEW_BOARD.md:96 lists only the missing sweep.

3. **The pause and memory model omits the service's own event-loop work.**
   - **Checkpoint.** After each one, `read_header(oldest)` reads the whole file and copies its tail to parse one line (service.py:646-647; state.py:114-116). That is twice the checkpoint size every 60 s.
   - **Recovery** holds four copies (state.py:115-116, 127-129), so a 1 GiB monitor cannot restart above about 3,500 streams. CAPACITY.md:68-69 says it "fits about 10,000 streams", and sit.yaml:12 admits 10,000.
   - **Untimed work.** Backups read the checkpoint twice and gzip in memory on the loop (backup.py:68-69, 86-95; service.py:938). Outputs serialize synchronously (service.py:558-561).

   The benchmark times only `Engine.advance` (bench_ops.py:119) on the sandbox's ext4 `/tmp` (:149). "About 2,000 streams per monitor (pauses under a second)" (CAPACITY.md:65) is therefore extrapolation.

4. **Disk is missing from the capacity model.** One 1 Gi volume holds the journal, three checkpoints, the never-rotated outputs file, the audit log and `pre-restore-*` copies (statefulset.yaml:83-87; sit.yaml:38-39, 50; backup.py:176-179).
   - **Outputs.** At CAPACITY.md:43's 0.25 MB/h per two streams, the file fills the volume in about 17 days at 20 streams, 1.6 days at 200 and two hours at the 2,000-stream guidance. At `max_streams`, three checkpoints (1.9 GB) do not fit. RUNBOOKS.md:267-272 omits the file.
   - **Journal.** CAPACITY.md:42 says it is "compacted … so it stays small". In fact segments are 64 MiB, and only whole inactive ones are deleted (journal.py:85, 208-219).
   - **Backup job.** It holds the archive, all decompressed members and a second payload copy (cli.py:117-120; backup.py:98-115, 135) under 256 Mi (cronjobs.yaml:92-93). It cannot back up 2,000 streams.

5. **The recovery claims cite measurements and drills that do not exist.**
   - **No records.** DISASTER_RECOVERY.md:15 says recovery time was "measured: BENCHMARKS.md, drills 14 and 15". BENCHMARKS.md has no replay timing. `results/drills/` holds only `cpu-saturation` and `superseded`, with no record of drills 14, 15 or C8 or of the restore drill (lines 22-26). Both recorded recoveries replayed nothing (OPERATING_RECORD.md:28, 77), so review 09 R8 did not hold here.
   - **Restore drill.** `restore_drill.py` restores onto the same claim (lines 90-91), backs up just before stopping (65-76) and compares neither `before`/`after` nor `journal_last_seq` (126-130), so it cannot test the 10-minute RTO (line 16), the 1 h RPO or review 09's V8.
   - **Cluster and zone loss.** "Cluster lost" (line 27) needs an off-cluster copy that is not implemented (lines 30-32). Zone loss in the regional cluster (main.tf:78) is not listed.

6. **Nothing says what breaks first at 10x or 100x, and scale-out cannot be deployed.**
   - **Inference first.** At 5-50 req/s the model servers break first: one llama.cpp per version at `-t 1 -np 2` (llm.yaml:80-85), stable capped at 1 replica on kind and 2 in the cloud, the canary unscaled. CAPACITY.md:81-82 says only "a few requests per second at most". At 0.8 req/s under noise, two windows already exceeded 2 s p95 TTFT (OPERATING_RECORD.md:86).
   - **Monitor.** At 100x the request rate it has headroom; at 100x the streams its limit is disk (defect 4), not CPU. The 200-stream export cap (sit.yaml:51) drops further streams by name (service.py:535-541), not "by recent traffic" (OBSERVABILITY.md:19-21).
   - **Sharding** (CAPACITY.md:65-67; "already implemented", INTERVIEW_PREP.md:38) is only a hash and a refusal check: `shard.index` is static (config.py:330), gateways send to one monitor URL (gateway/deployment.yaml:42), each shard runs its own controller, and no resharding procedure exists despite sharding.py:5-6.

## 3. Minor defects

- "0.7-0.9 million events/s" (CAPACITY.md:50; BENCHMARKS.md:93): the raw values span 529,738-939,153.
- "260 to 233 µs" (BENCHMARKS.md:89) compares single runs, while 1-stream repetitions of one version span 168-228 µs. The cited profile (06:16:50) postdates the runs it motivated (06:12:33).
- COSTS.md silently assumes autoscaler minimums. At the maximums the cost is about $147/month, over the $150 default budget (variables.tf:52-55) once NAT is added.
- Missing files: OWNERSHIP_REPORT.md (COSTS.md:62) and README.md (main.tf:6). CAPACITY.md:16-26 has no saved query, and "908 MiB after" rests on at most 2 min of data (OPERATING_RECORD.md:73).
- The cloud overlay says limits equal requests (kustomization.yaml:38) but patches only the model servers, which would leave the monitor 256 Mi.
- CAPACITY.md:73 mixes per-replica and total gateway concurrency (4+32 per replica, deployment.yaml:45).
- A 2 h `BackupStale` (sit-rules.yaml:651-653) guards a 1 h RPO. Prometheus retention is time-only (prometheus.yaml:102-103).

## 4. Missing technical evidence

- Sustained ingest (≥30 min at fixed rates) through closes, checkpoints and backups, recording applied versus refused, RSS, journal bytes and loop lag.
- Peak RSS of checkpoint, backup and recovery against streams; bytes per record and per deduplication id.
- Model-server throughput at the TTFT SLO.
- Volume I/O, compressed backup size and behaviour on a full disk.
- Records of drills 14, 15 and C8 and of a restore into a new volume.

## 5. Reproducibility concerns

- `meta.json` lacks the commit, tree state, load and package versions; "head" is a path.
- `results/bench-ops/` is absent from `results/MANIFEST.sha256`.
- There is one 20 s HTTP run per fsync mode.
- `bench_ops.py` changed after the results (de44471, 14cdb13).
- Drill 14 force-deletes the pod (drill.py:423), so its exit need not be ungraceful.

## 6. Security or operational risks

- At configured limits the monitor can crash-loop out of memory (recovery needs four checkpoint copies) until someone raises the limit by hand.
- A restore moves old state aside on the same volume and writes members one by one (backup.py:176-186), so on a full volume it can stop half-way.
- At 10,000 streams, engine-only stalls total 7.2 s per minute; unmeasured service work can push them past readiness (statefulset.yaml:47-51).
- A failing backup goes unalerted for 2 h.

## 7. Concrete remediation requirements

- **R1.** Re-run every benchmark on a named clean commit, and record the commit, tree state, load and filesystem.
- **R2.** Replace the headline with the highest rate sustained under `deploy/config/sit.yaml` (4:1 split) with zero engine refusals and RSS below 80% of the limit.
- **R3.** Count only open records toward the in-flight caps, or document the cap as λ×(90 s + duration). Bound and export the deduplication map. Keep `max_streams` within the memory ceiling.
- **R4.** Make `read_header` read one line, and `load_state` read once without copying. Publish the memory formula for checkpoint, backup and recovery.
- **R5.** Add a disk budget (journal, checkpoints, outputs per stream, backups); rotate or cap outputs, size the volumes from it, alert on projected time-to-full, and set Prometheus size retention.
- **R6.** Remove "measured" and "Tested by" claims that lack records. Run drills 14, 15, C8 and a restore into a new volume with state comparison. Add zone and cluster loss with their real RPO.
- **R7.** Measure the inference knee and state the first limit at 10x and 100x. Correct the gateway and export text. Ship deployable sharding (per-pod index, per-shard URLs, one controller, resharding procedure), or drop it from guidance and portfolio.
- **R8.** In COSTS.md, state the replica assumption, price the maximums and fix the references.

## 8. Verification tests you would require

- **V1 (R2, R3).** Deployed configuration, two streams at 4:1, 1,000 then 1,500 req/s for 30 min each. Pass: the documented rate shows zero `inflight_full`, RSS below 80% and disk within budget; refusals at 1,500 req/s match the cap model.
- **V2 (R3).** `max_inflight_total=1000`, with finished requests at a rate that open records alone fit. Pass: zero `inflight_full`.
- **V3 (R4).** Pass: `read_header` on a 64 MB checkpoint allocates under 1 MB, and `_checkpoint`'s peak RSS matches the formula at 1,000 and 3,000 streams.
- **V4 (R1).** 2,000 streams, 10 windows including a checkpoint and a backup, with `/healthz` sampled every 100 ms. Pass: the worst stall is under 1 s, or the guidance changes.
- **V5 (R5).** 200 streams for 6 h. Pass: volume use stays within ±20% of the budget, and a promtool test fires time-to-full at least 6 h ahead.
- **V6 (R6).** Back up 2,000 streams and restore into a new claim. Pass: the job stays within limits, and `journal_last_seq`, windows, deduplication entries and budgets match.
- **V7 (R6).** Drills 14, 15 and C8 by SIGKILL in the container, with committed records. Pass: ready within 60 s, replayed records above zero, no double counting.
- **V8 (R7).** Open-loop load of 0.5-5 req/s on one model server. Pass: a recorded maximum rate with TTFT p95 ≤ 2 s and rejections under 0.5%.

## 9. Residual uncertainty

- Live engine size and bytes per deduplication id (estimates).
- Backup compression and disk throughput.
- Whether the managed cluster sets limits equal to requests.
- Whether kind's local-path volumes emit `kubelet_volume_stats`, which `VolumeNearFull` needs.
- What the uncommitted "head" contained.

## 10. Verdict

**Accept with required changes.** The raw measurements are honest: every table value matches its JSON, and the cost arithmetic is correct. The capacity model built on them is wrong where it matters. Its headline is about 30x what the deployed caps accept, its memory guidance omits two to three checkpoint copies, it has no disk model, and its recovery times cite drills that never ran. The platform could not run at 100x its current request rate: inference saturates first, at an unmeasured point. At 100x streams the state volume fills in under two days. R1-R6 must land and V1-V7 must pass before these documents size or operate a deployment.
