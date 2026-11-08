# Interview preparation

Ten walkthroughs, each with the questions a skeptical interviewer would ask and answers grounded
in this repository (file paths and measured numbers included, so every answer can be checked).
Read them as study notes: an answer you cannot re-derive or demonstrate from the repository is
not ready to give. Nothing here names an employer, and nothing implies trading experience.

**What to say about how the project was built.** An AI coding agent wrote most of the code and
drafts under your direction (`docs/CONTRIBUTION_RECORD.md`). Say so plainly when asked, then show
what you own: the research question (from your earlier project), the requirements you set
(registered analyses, matched false-alarm rates, no fabricated results, dry-run-first automation),
the decisions you made, and your understanding of every part below. Interviewers respect a clear
account of a directed project far more than an inflated one.

---

## 1. Architecture defense

**The system in one breath.** Clients call an OpenAI-compatible gateway (`src/sit/ops/gateway.py`)
in front of two llama.cpp servers (stable and canary). The gateway admits requests through
per-backend bulkheads (per gateway replica: with two replicas the model server's two slots can still be oversubscribed, AUDIT_V3 I45), streams the response, and emits each request's lifecycle (arrived,
admitted, started, first token, completed or failed) to a monitor with a durable
acknowledgement (`src/sit/ops/emitter.py`). The monitor (`src/sit/ops/service.py`) journals every
input before applying it, assigns requests to event-time windows with a lateness bound
(`src/sit/ops/engine.py`), evaluates SLOs and multiwindow burn-rate alerts, runs the SIT detector,
and turns alerts (its own and Prometheus's, all routed through Alertmanager) into incidents. An
action controller (`src/sit/ops/actions.py`) can take bounded, audited actions: scale the canary
or a batch tier through the Kubernetes scale subresource. Everything is dry-run by default.

| Question | Answer |
|---|---|
| Why a custom streaming engine instead of Prometheus histograms? | Prometheus histograms give bucketed quantiles over scrape intervals with no notion of a request's lifecycle. The detector and the SLOs need per-request events in event time: a window must know about requests that started but have not finished (in flight, timed out, missing telemetry). The platform keeps both: Prometheus computes burn rates from the gateway's counters (`deploy/prometheus/rules/sit-rules.yaml`), the engine computes them from events, and drills compare the two paths. |
| Why event time and a lateness bound? | Telemetry arrives late and out of order (buffering, retries, a monitor restart). Windows close `allowed_lateness` (30 s) after their end; later terminal events are counted as `late`, never folded into a closed window, so outputs are a deterministic function of the inputs (`docs/platform/SEMANTICS.md` sections 2-4). |
| How do you avoid double counting on retries? | Every record carries the request id; the engine keeps ids for `dedup_retention` (600 s, at least the request timeout) and counts a repeat as `duplicate`. The emitter retries whole batches safely for that reason. |
| Why one router for alerts? | Engine alerts and Prometheus alerts both go to Alertmanager, whose webhook opens incidents in the monitor. One grouping, inhibition and silencing policy, one incident per group, instead of two incident flows that disagree. |
| What happens when the monitor is down? | The gateways keep serving (emission never blocks a request; buffers are bounded and drop oldest with a counter). Prometheus still scrapes the gateways, so burn-rate pages still fire; `MonitorDown` pages. On restart the monitor restores its newest authenticated checkpoint and replays the journal; a start-up grace keeps outage windows open for buffered telemetry. |
| Why is automation dry-run by default? | Mitigations act on production capacity. An action needs `enforce` plus an authorization that names its targets and expires within 7 days; it is bounded, rate-limited, idempotent per incident, verified against the observed state, rolled back on failed verification, stoppable by a durable kill switch, and audited in a hash chain (13 safety requirements, each with a unit, property or manifest test; the controller's permissions also checked on the cluster with `kubectl auth can-i`: `docs/platform/ACTIONS.md`). |
| What would you change at 100x? | Depends on 100x of what. At 100x the request rate the model servers saturate first (one CPU-bound llama.cpp per version on the development cluster); the monitor's memory bounds start refusing at about 1,360 requests/s at a 4:1 split, far above that (derived from the configuration in `docs/operations/CAPACITY.md`, checked by the sustained benchmark). At 100x the streams, the monitor's disk and the memory for checkpoint copies run out before CPU, and window closes and checkpoints, which run on its single event loop, pause everything else for longer. Changes: more model replicas or GPUs; for the monitor, partition streams across monitors (the gateway's jump-hash routing and the monitor's refusal of streams it does not own exist in `src/sit/ops/sharding.py`, but a sharded deployment does not: it needs a per-pod shard index, per-shard URLs in the gateways, one action controller and a resharding procedure), incremental window closes, and checkpoints from a forked snapshot. |

**Follow-up that exposes a weak answer:** "What exactly is in a window when a request is still
in flight at the window's end?" It is not in the window's latency quantiles; it counts in
`inflight`; if it never finishes it becomes `missing` when its timeout passes, in the window
where the timeout expires (SEMANTICS section 3).

## 2. The calibration guarantee, proved at a whiteboard

**Setting** (`docs/PROOFS_V2.md` sections 1-3, `src/sit/calibrate.py`). Threshold `tau`, step
`eta = 0.02 B` where `B` is the width of the calibration interval `[lo, hi]`. Each window
decides `a_t = 1{c_t > tau_t}` (scores clipped into the interval). After deciding window `t`, the
tracker learns the label of window `t - H`; only if that window was **normal** does it update
`tau <- tau + eta (a_{t-H} - alpha)`.

**Lemma 1 (range).** `lo - eta alpha (H+1) <= tau_t <= hi + eta (1-alpha)(H+1)`. Proof sketch:
once `tau > hi`, no new window alarms (every clipped score is at most `hi`), so only the at most
`H + 1` alarms decided before `tau` crossed `hi` can still push it up. Symmetric below.

**Theorem 1.** Let `K` be the number of normal windows whose feedback was applied and `A` how
many of them alarmed. Every update is `eta (a - alpha)`, so they telescope:
`tau_T = tau_0 + eta (A - alpha K)`. With Lemma 1, `|A/K - alpha| <= (B/eta + H + 1)/K`, and the
sharper `(B/eta + (H+1) max(alpha, 1-alpha))/K`.

| Question | Answer |
|---|---|
| What does it assume about the data? | Nothing: it holds for every sequence of scores and labels, including adversarial ones, because it is pure algebra on a bounded process. |
| What does it not say? | Nothing about recall or lead time, and nothing about a finite stretch beyond the bound: with `B/eta = 50` and `H = 4` the constant is 54.75, so the bound is vacuous below 58 normal windows and still 45.6 points at 120. That is why sparse streams missed their targets in the studies, as the bound allows. |
| Is it new? | No new technique: it adapts delayed-feedback adaptive conformal inference (online quantile tracking) to self-derived, selective labels. The paper says so. |
| How was it checked? | Adversarial property tests on every prefix, with NaN and infinite scores and label policies that depend on the alarms (`tests/test_tracker_adversarial.py`); the alarm-storm bound is attained exactly (`docs/PROOFS_V2.md` section 6). |

## 3. Linux performance walkthrough

**The real incident: two OOM kills** (`docs/AUDIT_V3.md` I11, OPERATING_RECORD Run 2). The stable
llama.cpp server's memory grew to 96% of its 1.5 GiB limit in 80 minutes and the kernel
OOM-killed it twice (05:30:48 and 05:51:08 UTC, anon RSS 1.57 GB).

| Question | Answer |
|---|---|
| How did you know it was the kernel and not the process? | The kernel log (OOM-killer lines naming `llama-server`, its anon RSS and the cgroup), the container's restart reason, and `ContainerMemoryNearLimit` firing beforehand (working set over 90% of the limit for 5 minutes). Evidence is kept in `results/operations/kind-2026-11-07/2026-11-07T0540-oom-llm-stable/`. |
| Why did memory grow? | llama.cpp's host prompt cache defaults to 8 GiB; with a 1.5 GiB cgroup limit the cache could grow into the limit. Fixed with `--cache-ram 128`, and the manifest check now refuses a model server without it (`tests/test_ci_manifests.py`). Its peak afterwards was about 908 MiB over two minutes of data whose queries were not saved, so treat it as indicative (`docs/operations/CAPACITY.md`). |
| Working set versus RSS? | `container_memory_working_set_bytes` is usage minus inactive file pages, the number the kubelet uses for eviction; the OOM killer acts on the cgroup's charged memory. Page cache can be reclaimed, anonymous memory cannot without swap (none here). |
| How do you benchmark on a noisy two-vCPU box? | Pause the cluster (`docker pause`), interleave or rotate what is compared over repetitions so slow drift does not favour one, report medians with min-max ranges, record the hardware, the load and the commit, and refuse to run on a tree with uncommitted changes (`experiments/bench_ops_v3.py`). The first harness reported medians only and measured an uncommitted tree; two internal reviews caught both, and its figures are labelled accordingly in `docs/platform/BENCHMARKS.md`. |
| What did profiling change? | cProfile of ingest and window close showed a rule's name being formatted into a string for every rule of every SLO of every stream at every close (192,000 calls for 4,000 stream-windows; 7.9% of the profiled ingest and close, 12.7% of the close alone), plus a second classification of every finished request. Caching the name and classifying once cut the close from 232 to 193 µs per stream at 1,000 streams (medians of three interleaved repetitions in one session; ranges 225-234 and 190-199 µs), measured on an uncommitted tree before the third harness existed, and the archived profile was written after that measurement: say so if you quote it (`docs/platform/BENCHMARKS.md`). cProfile inflates these paths three to four times, so shares, not absolute times, are what it shows. Separately, a memory fix (not from the profile) narrowed the burn-rate buffers to uint16, widening on overflow: state 244 to 64 KB per stream, checkpoint of 1,000 streams 1.12 s to 0.32 s, same exact results. |
| fsync? | The journal can fsync always, on an interval (200 ms, the default), or never. The first harness's HTTP figures (about 40,000 requests/s in every mode) are withdrawn as a capacity figure: a 20 s burst in which no window closed and no checkpoint ran, counting HTTP acknowledgements rather than applied records, on an uncommitted tree. The sandbox's virtual disk may not honour fsync as a physical disk would, so the fsync cost there says little about production disks. |

## 4. Kubernetes troubleshooting walkthrough

Three real failures from the operating record, each diagnosed from the platform's own signals:

1. **Gateways crash-looping at start-up** (04:20, I5). `PodCrashLooping` fired; logs showed
   permission denied on the mounted secret. The pods ran as a non-root user without `fsGroup`, so
   they could not read the projected `0440` secret files. Fix: an `fsGroup` for the pod, so its
   user is in the files' group (`de82524`, which also fixed three other defects that schema
   validation had passed).
2. **Every scale-to-zero mitigation undid itself after 60 seconds** (I25). The controller scaled
   the canary to 0, then verification read the Scale object, found no `spec.replicas` and called
   it a failure, so it rolled back. Cause: `autoscaling/v1` declares `replicas` with `omitempty`,
   so a zero is omitted from the JSON. Fix: absent means 0, plus a test against a server that
   answers the way the API server does (`test_kubernetes_scale_to_zero_is_verified`). Verification
   now also reads the Deployment's status and requires the pods that exist and are available to
   match.
3. **The monitor paged as down for ten minutes after a rebuild** (04:39). A StatefulSet deletes
   the old pod before creating the new one; the new one could not pull an image tag that had been
   overwritten locally. Fix: content-addressed image tags (`sit:<image id>`), so a rollout never
   races a retagged image.

| Question | Answer |
|---|---|
| A pod is Running but the Service refuses connections. Where do you look? | Endpoints (is the pod Ready?), the NetworkPolicies (this cluster enforces them with kube-router; a new pod's rules are programmed asynchronously), then the container's listen address. The platform hit this: four scheduled jobs got "connection refused" while the monitor was ready and scraped; the jobs now retry a refused connection twice before failing (OPERATING_RECORD, 06:17-06:40). That the refusals came from the policies being programmed late is the likely cause, not a confirmed one: the record shows the symptom and that the retry stopped it, not the mechanism. |
| Why are probes' timeouts 3 s and not 1 s? | On a recovering two-vCPU node, 1 s liveness timeouts restarted healthy gateways (05:07-05:12); a liveness probe that kills slow-but-healthy pods turns load into an outage. |
| Why do HPAs not set `replicas` in the manifests? | A pinned `replicas` in the manifest fights the autoscaler on every apply; the manifests leave it to the HPA, and a CI check enforces that (`scripts/ci/check_manifests.py`). |

## 5. SLO and error-budget exercise

**Setup** (`deploy/config/slo.yaml`, `docs/platform/ALERTS.md`): availability 99.5%, latency and
TTFT 95% (TTFT under 2 s), 30-day budget, multiwindow burn-rate rules (1 h and 5 min at 14.4x
page, 6 h and 30 min at 6x page, longer windows ticket).

**The exercise: how fast can the TTFT SLO page?** The budget is 5%. If every request is slow, the
burn rate is 1 / 0.05 = 20x. The fast rule needs the 1-hour bad fraction above 14.4 x 5% = 72%,
which takes 0.72 x 60 = 43.2 minutes from a clean hour. So a 95% latency objective **cannot page
in under 43 minutes**, however bad the latency is; at a 99.5% availability objective the same
rule pages in about 4 minutes. That is why the platform also has fast, non-budget alerts
(`TailLatencyBreach` on the window p95, `ServiceUnavailable`, `HighErrorRate`) and why an early
warning is worth testing at all.

| Question | Answer |
|---|---|
| Why multiwindow? | The long window gives significance (enough budget spent to matter); the short window makes the alert stop soon after the problem stops. |
| Page or ticket? | Page when the budget would be gone in days (14.4x, 6x); ticket when it erodes over weeks. Latency SLOs page later, as computed above. |
| What did the drills show about this? | See `docs/operations/DRILLS.md`: which alert fired first, how many seconds after the fault, and which faults never reached a budget-based alert. |

## 6. Distributed state consistency exercise

**Question: the monitor crashes mid-batch. What is lost, what is duplicated?**
Nothing acknowledged is lost: with `ack: durable` the monitor journals a batch (write-ahead log,
`src/sit/ops/journal.py`) before acknowledging it, and the emitter retries unacknowledged batches.
Duplicates are harmless: request ids deduplicate. Recovery loads the newest checkpoint that
verifies (HMAC over a header and a pickle payload, schema-checked before unpickling through an
allowlist), replays the journal after its sequence number, and refuses a gap in the journal
unless explicitly allowed (`src/sit/ops/state.py`). A torn final record is detected and repaired.

| Question | Answer |
|---|---|
| Is processing exactly once? | No, and the docs do not claim it. Delivery is at least once; the engine's effect is idempotent per request id within the deduplication retention. A duplicate delivered after its id was forgotten is counted `late` (its timeout has passed), never as a new request. |
| Is replay deterministic? | Outputs are a pure function of the journaled inputs (batches and clock ticks), tested by replaying and comparing digests. One documented exception: configuration reloads are applied where they happen and are not re-applied during replay (review 05, R1, open). |
| What if a bad input is journaled? | It used to be possible to journal a malformed webhook that then failed on every replay, making the monitor unrecoverable. Inputs are now validated before they are journaled, and replay skips (and counts) any record that fails. |
| Are automatic actions exactly-once? | No: at most once. An idempotency key hashes the incident (id and opening time), the action and its parameters; a key executes at most once, an approval cannot re-run a finished key, and an execution interrupted by a crash is recorded as interrupted and never retried, so a mitigation can be lost but never applied twice. |

## 7. Unintended automatic action during a sandbox drill (from the operating record)

At about 05:02 UTC the sandbox container restarted during a drill. The drill's fault and its
three-hour action authorization were left in place. At 05:06 the restarted monitor reloaded that
authorization, saw an incident the restart had caused, and scaled the canary to 0: an
**unintended real action**. Verification failed (the omitempty defect above) and the controller
put one replica back.

| Question | Answer |
|---|---|
| What went wrong in the process, not the code? | An authorization outlived the drill it was written for. Fix: authorizations now expire with their drill and name only the actions and targets that drill tests; every action can be authorized for at most 7 days. |
| How was it detected? | The audit log (every decision appended before the next step) and the incident timeline; the operating record reconstructs it from those, not from memory. |
| What would you do in the first five minutes next time? | Engage the kill switch (durable; survives restarts), confirm in the audit log what changed, restore the previous replica count, then find out why the action was authorized. |
| Postmortem? | None was written in the template's format; the operating record and the audit records hold the timeline, and the fixes above were made in the drill harness and checked by running the drills again (the harness itself has no unit tests). Writing that postmortem from `docs/operations/POSTMORTEM_TEMPLATE.md` is a good exercise. |

## 8. Low-latency optimization exercise

**Question: ingestion stalls for several seconds every minute at 10,000 streams. Fix it.**
From the first harness (`docs/platform/BENCHMARKS.md`; single runs at 10,000 streams, on an
uncommitted tree, engine only): window close about 0.2 ms per stream (2.3 s for all 10,000),
checkpoint 4.9 s. Both stalls come from doing O(streams) work on the single event loop, and the
close also does per-request work (classification and three sketch insertions per finished
request), so it grows with traffic per stream too. The third harness then measured the stall at the
configured bound: at 2,000 streams with traffic, checkpoints of 154 MB held the loop for 1.15 s
each and a health check waited up to 1.36 s; at 1,000 streams, 0.60 s and 0.67 s. So the bound
is now 1,000 streams (AUDIT_V3 I40), and `sit_event_loop_lag_seconds` measures the loop's real
stalls (GC included).

1. **Checkpoints off the loop.** Fork and pickle in the child (copy-on-write snapshot), or keep
   per-stream dirty flags and write incremental checkpoints. Measure: pause time per checkpoint.
2. **Incremental window close.** Close streams in slices between batches instead of all at once
   (the window's outputs only need to be complete before the next close).
3. **Partition.** Streams are independent: the gateway's jump-hash routing and the monitor's
   refusal of foreign streams exist, but a sharded deployment (per-pod index, per-shard URLs, one
   action controller, resharding) still has to be built.
4. **Memory.** State was already cut from 244 to 64 KB per stream by narrowing integer buffers
   that widen on overflow. The deduplication map (finished request ids, kept 10 minutes after
   their window closes; 260 bytes each, measured by the third harness) is now bounded
   (`engine.max_dedup_total`) and exported (`sit_dedup_entries`).

| Question | Answer |
|---|---|
| Why not rewrite the engine in C++ or Rust? | The measured bottleneck is algorithmic (O(streams) pauses on one thread), not per-event cost; a rewrite would not remove the pause. No component was rewritten for keywords. |
| Did the project ever publish a number it had to withdraw? | Yes. The first benchmark harness reported about 40,000 requests per second of HTTP ingest. Two internal reviews showed that each run lasted 20 s, so no window closed and no checkpoint ran; that it counted HTTP acknowledgements, while the monitor acknowledges records it later refuses; that it measured an uncommitted tree; and that the deployed memory bounds refuse records from about 1,360 requests/s at the reference 4:1 split. The figure was withdrawn wherever it appeared, the harness was rewritten to refuse uncommitted trees and report ranges, and sustained runs with the deployed configuration replaced it (`docs/platform/BENCHMARKS.md`). The lesson: a throughput number is only meaningful with the steady state it was measured in. |
| How do you know an optimization is real? | Interleaved repetitions against the previous version on the same machine with the cluster paused, medians and spread reported; equal-results checks (property tests) for every representation change. |
| Tail latency of acknowledgements? | The sustained runs of the third harness, with the deployed configuration: p50 5-6 ms and p99 50-69 ms at 1,000-1,500 requests/s (the first harness's burst figures were from an uncommitted tree and are not used). What the tail is (event-loop scheduling, garbage collection, batching) was not tested; the monitor now exports its event-loop lag and GC pauses, which is how the next measurement can tell. |

## 9. Design trade-off interview

| Choice | Alternative | Why this one |
|---|---|---|
| Python, one process per monitor | Go or Rust service | The detector and the research pipeline are Python; one implementation means the platform runs the paper's detector, not a port. The limits are memory bounds and pauses on one event loop that grow with streams; a faster language shrinks the constants, partitioning by stream removes the growth (designed, not deployed). |
| Sketch quantiles (relative error 1%) | Exact order statistics | Constant memory per window; the decision differences are measured, not assumed (the paper reports them). The platform's window p95 is the sketch's estimate, and SEMANTICS says where that differs from the paper's exact definition. |
| Kubernetes scale subresource for actions | Patching Deployments | Least privilege: the Role can patch only the scale of two named Deployments and read their status. |
| Dry run, explicit authorization, kill switch | Auto-remediation on | An action that is wrong at 3 a.m. costs more than a page. Automation is enabled per drill or experiment, with a written authorization that expires. |
| Never restart on latency | Liveness on latency | A slow model server restarted under load loses its cache and its queue, and makes the latency worse. |
| Local cluster, cloud validated only | Deploy to the cloud | No authorization or budget to spend money; the Terraform and GKE overlay are validated, and the docs say "never deployed". |

## 10. Skeptical research interview

| Question | Answer |
|---|---|
| So the spread does not help? | Not what the studies show. They found no detectable gain, with very different power: on the largest trace a 10-point gain is excluded per episode if episodes are independent (bound 3.7 points; per day 9.6), while the testbed could only have detected about 22 points. On the streams holding most episodes both forecasters were no better than chance, so that exclusion compares two weak detectors. |
| Did you change anything after seeing results? | Every study was registered before its held-out outcomes were analysed; deviations are logged with times; post hoc analyses are labelled. Matching both forecasters at exactly 5% (post hoc) changed one result: on one trace the spread-aware forecaster then caught 6 episodes the other missed and the reverse none (p = 0.03, uncorrected). |
| What is the biggest threat to validity? | On the one-year trace, up to 57% of a stream's test-period requests carry no TTFT. If those are slow, nearly every window would be in breach. The registered rule drops them; a post hoc sensitivity analysis counts them as slow (`results/production/chutes/test-missing-deadline/`). |
| What did the closed-loop experiment show? | E1 is an engineering pilot: it shows the loop working end to end and describes what each trigger policy did in a few episodes on one machine. It is not evidence that the early warning helps, and is reported as such (`docs/PROTOCOL_E1.md`). |
| Who did the work? | You directed it and the research idea is yours; an AI agent wrote most of the code and drafts, and AI reviewers (not peer reviewers) checked it. Say this before you are asked. |
