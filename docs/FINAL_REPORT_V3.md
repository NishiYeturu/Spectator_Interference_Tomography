# Final report: the production-platform phase (v0.3)

Date: 2026-11-07. Repository `ayaan-kk/SIT-2` (private), branch
`engineering/sit-production-platform`, stacked on `v2/audit` (pull request #11, not merged).
This branch's pull request: #12 (<https://github.com/ayaan-kk/SIT-2/pull/12>), not merged.

An AI coding agent (Claude) did this work under the owner's direction
(`docs/CONTRIBUTION_RECORD.md`, section 4). Every review cited is an internal AI review, not human
peer review. Nothing was merged, tagged, released, submitted, published or deployed to a cloud,
and no money was spent.

## 1. Starting point and what changed

- **Starting commit:** `7f15f86`, the head of `v2/audit` when this branch began (2026-11-06).
- **New commits:** 209 up to the commit of this report (`git log --oneline 7f15f86..HEAD`), all authored and committed
  as Ayaan Khan <164173557+ayaan-kk@users.noreply.github.com>, each with the AI co-author
  trailer, pushed only to `ayaan-kk/SIT-2` after checking the remote head; no force push, no
  history rewrite of pushed commits.
- **Code:** `src/sit/ops/` (29 modules, about 9,800 lines: an OpenAI-compatible gateway, the
  lifecycle emitter, the streaming engine, SLOs and burn rates, the alert policy, incidents, the
  action controller, journal, checkpoints and backups, the monitor service, rule and dashboard
  generators, a load generator, a noise injector, runtime probes, a demo); `deploy/` (Docker,
  Compose, a Kustomize base with kind, kind-e1 and GKE overlays, 89 generated Prometheus rules
  with 17 promtool scenarios, Alertmanager, ten Grafana dashboards, Terraform for GCP);
  `scripts/` (local cluster, drill harness, restore drill, ownership report, inference knee,
  portfolio figures, CI checks); `experiments/` (three benchmark harnesses, the E1 analysis, the
  one-year trace's post hoc analyses, v0.3 tables and claims trace); `docs/` (platform,
  operations, security, reviews, portfolio).

## 2. Status by part of the directive

Statuses as Part 27 defines them.

| Part | What | Status | Evidence |
|---|---|---|---|
| 0 | Repository, identity, branch, pull request | IMPLEMENTED AND TESTED | commits and trailers checked before every push; #12; not merged |
| 1 | Audit and ranked issue register | IMPLEMENTED | `docs/AUDIT_V3.md` (I1-I64, with severity, evidence and status) |
| 2, 30 | Review board; final adversarial acceptance | IMPLEMENTED (internal AI review); REQUIRES EXTERNAL VERIFICATION | `docs/reviews/REVIEW_BOARD.md`, the role reports, `docs/reviews/final/`; no unanimous approval: role 06 accepted; roles 02, 03, 04, 05, 07, 08 and 09 rejected in their latest round (each remediated afterwards except 04, and not re-reviewed); roles 01, 10, 11 and 12 had no final review (REVIEW_BOARD.md, final review matrix) |
| 3 | Architecture | IMPLEMENTED | `docs/platform/ARCHITECTURE.md`, `SEMANTICS.md` |
| 4 | Streaming monitoring engine | IMPLEMENTED AND TESTED | `src/sit/ops/engine.py`, `service.py`; tests; benchmarks |
| 5 | SLOs, burn rates, alerting | IMPLEMENTED AND TESTED | 89 generated rules, 17 promtool scenarios; drills |
| 6 | Kubernetes | IMPLEMENTED AND TESTED on one kind node | manifests validated; deployed; probes, autoscaling (drill 16), rollback (drills 2, 5, 7, 11) |
| 7 | Cloud infrastructure | IMPLEMENTED, NOT DEPLOYED; REQUIRES AUTHORIZATION | `terraform validate` passes; no account, no budget |
| 8 | Incident response, safety properties, drills | IMPLEMENTED AND TESTED | 22 of the 23 scripted drills (15 incident drills and 8 failure experiments on the monitoring plane) have a counted record, and 16 of those met every expectation set before they ran; the 6 that did not are drills 1 (sudden CPU saturation), 3 (inference queue overload), 9 (network latency spike), C3 (time synchronisation problem), C4 (kubernetes API unavailable to the controller), C6 (controller restart in the middle of an action); not yet run: C7. A GPU drill needs hardware and was not run, and 16 earlier runs are kept as superseded, each with its reason; drill 6 BLOCKED BY ENVIRONMENT (no GPU) |
| 9 | Ownership: runbooks, backups, restore, reviews | IMPLEMENTED AND TESTED | restore drills; `docs/operations/OWNERSHIP_REPORT.md`; `docs/operations/reviews/2026-11-07.md` |
| 10 | Observability | IMPLEMENTED AND TESTED | OpenTelemetry, ten dashboards, screenshots from Compose and kind |
| 11 | GPU engineering | DESIGNED; BLOCKED BY ENVIRONMENT; REQUIRES AUTHORIZATION | harness verified on a stand-in engine; not executed |
| 12 | Low-latency engineering | IMPLEMENTED AND TESTED | third benchmark harness; loop-lag and GC metrics |
| 13 | Chaos engineering | IMPLEMENTED AND TESTED | drills C1-C8 (DRILLS.md has each result, the failures included) |
| 14 | Security and supply chain | IMPLEMENTED, NOT FULLY TESTED; REQUIRES EXTERNAL VERIFICATION | threat model, scans, F1-F28; no professional audit |
| 15 | CI/CD | IMPLEMENTED, NOT FULLY TESTED | workflows written; run locally (`CI_LOCAL_RUN.md`, runs 1-5); never on GitHub |
| 16 | Mathematical and statistical rigor | IMPLEMENTED (v0.2 and v0.3); REQUIRES EXTERNAL VERIFICATION | human proof and statistics review outstanding (I20) |
| 17 | Scientific experiments | partly executed | E1 (a descriptive pilot whose SIT arm could not alarm, I56); the missing-TTFT readings and the guarantee study on the one-year trace (post hoc); the GPU study not executed |
| 18 | Advanced systems experiments | partly executed | scaling, stall, sustained-ingest and knee measurements; no multi-node or GPU run |
| 19 | User experience | IMPLEMENTED AND TESTED | `sit` CLI, `sit demo`, quick start |
| 20 | Repository quality | IMPLEMENTED | README, CONTRIBUTING, SECURITY, CODE_OF_CONDUCT, CHANGELOG, CITATION |
| 21 | Paper revision | IMPLEMENTED; not submitted | `paper/v3/` compiled; `REVISION.md` |
| 22 | Claims and benchmark evidence | IMPLEMENTED | `paper/v3/CLAIMS.md` (`experiments/claims_v3.py --check`) |
| 23 | Portfolio | IMPLEMENTED | `docs/portfolio/` (review 12 remediated) |

## 3. Tests

Local runs only; CI has never run on GitHub (`docs/operations/CI_LOCAL_RUN.md`, runs 1-5).
Run 4 at `5a1819e` (the commits after it change only documents and records):

- `make lint` and `make typecheck` (mypy strict, 47 source files): passed.
- `make test`: 677 passed, none failed, 55 deselected (slow and end-to-end); coverage 92.14%
  against a 90% gate.
- Generated files up to date; promtool on 89 rules and 17 rule unit-test scenarios; amtool;
  kubeconform on 53 resources per overlay and 14 add-on resources; gitleaks over 533 commits:
  passed. `sit validate`, actionlint and `terraform fmt`: passed.
- The link check failed on four links to the ownership report and the first reliability review,
  which had never been written; both were generated, and the rerun found no broken link.
- Run 5, after the pull request opened (`a0e0cf1`): the slow tests (53 passed: the exhaustive
  theory tests and the reproductions of the production analyses from raw traces), the end-to-end
  test of the GPU workflow on the CPU stand-in engine (2 passed; no GPU) and the smoke
  reproduction: passed.
- Not run in runs 4 and 5: the dependency floors (Python 3.10), `terraform validate`, the
  container job and the dependency scans (run 3 has the container and dependency results). The
  drill harness has no unit tests.

## 4. Experiments, drills and benchmarks

**Executed.**

- Drills on the local cluster in four batches (DRILLS.md has the matrix, a note per drill and every run set aside): 22 of the 23 scripted drills (15 incident drills and 8 failure experiments on the monitoring plane) have a counted record, and 16 of those met every expectation set before they ran; the 6 that did not are drills 1 (sudden CPU saturation), 3 (inference queue overload), 9 (network latency spike), C3 (time synchronisation problem), C4 (kubernetes API unavailable to the controller), C6 (controller restart in the middle of an action); not yet run: C7. A GPU drill needs hardware and was not run, and 16 earlier runs are kept as superseded, each with its reason.
- Restore drills into a fresh volume and from the scheduled backup; recovery after a process crash and a corrupted checkpoint (drills 14 and 15).
- The inference knee, twice (one repetition, then three per rate): 0.5 request/s.
- E1, a closed-loop pilot (eight episodes); its SIT arm could not alarm (I56).
- The one-year trace's two missing-TTFT readings and its guarantee study, post hoc.
- The third benchmark harness (scaling, stalls, sustained ingest, gateway timestamp error), measured with the cluster paused.

**Not executed.** The GPU study (no GPU; needs authorization and hardware); drill 6 (GPU memory
pressure); any cloud deployment; a confirmatory closed-loop study (E1 was a pilot); the one-year
trace in the coverage simulation; tracking against a re-fitting baseline; a load test through the
gateway with the canary loaded; multi-node or high-availability runs; counting a missing TTFT as
infinitely slow.

## 5. Deployments

Completed: Docker Compose (run 1, 2026-11-06) and a local kind cluster (one two-vCPU node),
operated from 2026-11-07 04:18 UTC with synthetic traffic and injected faults, redeployed with new builds four times (images from `2e95580`, `f06a3f1`, `cb77455`, `a97f9c8`); the last fixes (`acd9c20`: an execution whose record cannot be completed, `BackupNeverSucceeded`) were never deployed, and the cluster's records end at 22:12 UTC, when the sandbox stopped; it restarted at about
00:23 on 2026-11-08 with no drill or change after that. Not
completed: the GKE path (Terraform and an overlay) validates and was never applied; no cloud
resource exists.

## 6. Security

Automated scans and the project's own review, run in the sandbox (`docs/security/FINDINGS.md`,
raw outputs in `results/security/`); not a professional audit or penetration test.

- **Findings F1-F28:** bandit (outbound requests limited to http and https: fixed; servers
  binding all interfaces: accepted, annotated), the runtime image's vendored pip with known CVEs
  (removed), Trivy on the image (0 fixable findings left; OS findings without a Debian fix
  remain), Checkov on Terraform and the rendered manifests (reviewed; probes added), gateway admin
  reads that were open (F9: fixed, with authorization tests), NetworkPolicies not enforced on the
  first kind cluster (F13: kube-router added; 8 of 8 probes pass), gitleaks false positives on the
  saved audit logs' idempotency keys (F15, F28: allowlist fixed), no egress NetworkPolicy (F27:
  open).
- **Locally rerun:** gitleaks over the whole history in local CI run 4 (`docs/operations/CI_LOCAL_RUN.md`); the image and dependency scans are from the earlier runs (F1-F28).
- **Least privilege, checked on the cluster:** the monitor's service account may get and patch
  the scale of exactly `llm-canary` and `batch-cpu` and nothing else
  (`results/operations/kind-2026-11-07/rbac-can-i.txt`; a test pins the Role).
- **Open:** egress policy (F27); the audit chain is not keyed, so someone who can write the volume
  can rewrite it consistently (THREAT_MODEL T1); the authorization's `by` is self-asserted (R1);
  OpenSSF Scorecard, DAST and fuzzing were not run.

## 7. Research findings

No registered result of v0.2 changed. v0.3 (`paper/v3/`, `REVISION.md`) rescopes the summaries
after internal reviews 07 and 08 and the final acceptance review: no detectable gain from the
spread on any source, stated with the gain each design could detect at 80% power; the one-year
trace's exclusion of a 10-point gain no longer leads, and its forecasters are compared with
chance; matched false-alarm rates change FreeInference's exclusion; the registered calibration
hypothesis failed in 8 of 17 strata; tracking is not recommended over periodic re-fitting, which
was never compared.

New in this phase, all post hoc:

- **Missing first tokens on the one-year trace, two readings.** Counting each request without a
  TTFT as a 120 s TTFT in everything (`results/production/chutes/test-missing-deadline/`) raises
  the breached TEST windows from 27.3% to 47.6% and leaves SIT-forecast behind SIT-level (23
  against 46 of 1,129 episodes; McNemar p = 0.008), but it also changes the forecasters'
  features. Keeping the detectors exactly as registered and counting the missing requests as slow
  only in the truth (`test-missing-labels/`; its decisions equal the registered run's on all
  1,480,320 TEST windows compared) gives 12 against 15 (p = 0.70; bound on a gain 1.7 points per
  episode, 8.0 per day). Neither reading shows a gain from the spread; the first reading's
  deficit came from the imputed data. Counting a missing TTFT as infinitely slow was not run.
- **Per-run bounds for every stratum** (Table `tab:perrun`): the bound of Theorem 1' for per-run
  tracking, the registered primary setting, is below 10 points in 1 of 14 strata and vacuous in
  5; on the one-year trace it is 20 to 220 points (its guarantee study's refit reproduced the
  registered decisions exactly, `results/production/guarantee-chutes/`).
- **E1, a closed-loop pilot** with its protocol committed before the first episode. Its SIT
  tracker started at the top of its range after 23 calibration windows and could not alarm in any
  episode (I56); no other trigger acted at the fault's strength either. It shows the loop working
  up to the decision and says nothing about whether acting earlier reduces harm
  (`docs/PROTOCOL_E1.md`, appendix F). Part of the measured TTFT was spent in the gateway (I48).
- **Appendix F** describes the platform as a descriptive engineering pilot, not evidence for or
  against the spread.

## 8. Remaining limitations

- No users and no production traffic: one two-vCPU machine, a small CPU-served model, synthetic
  load and injected faults; the operating period is hours, not the SLOs' 28 days.
- The drills ran on four builds (batches A-D; each record names its own), and their verdicts
  depend in part on what earlier drills left behind (I51, I53); the harness has no unit tests.
- The monitor is one process per shard with no high availability (I23); window closes and
  checkpoints run on its one event loop and stall it for up to 0.67 s at the stream bound (I40),
  which adds to the journal's machine-crash loss bound.
- Admission does not bound concurrency across gateway replicas by the model server's slots
  (I45); the SLIs ignore request size and decode speed (I47); `rollback-canary` does not check the
  stable server's headroom (I49).
- Label-based silences hide a later incident's slow-burn tickets on the same stream (I53); a
  mitigation undone more than 15 s after it was verified is found only by the drift check
  (`MitigationReverted`), and nothing re-applies it.
- The knee of one model server is 0.5 request/s (three repetitions per rate; two of three over the objective at 0.75), near the load the stable server carries, so its TTFT
  objective is breached by small disturbances (CAPACITY.md).
- CI has never run on GitHub; the GPU study and the cloud deployment were not executed.
- Every review is an internal AI review; nobody has independently checked the proofs, the
  statistics or the code.

## 9. Actions that need the owner

1. **Review and merge.** Pull request #11 (`v2/audit`) and then this branch's pull request; nothing
   was merged.
2. **GitHub Actions.** Enable Actions on the account so the workflows run (I17); until then CI is
   only the local runs in `docs/operations/CI_LOCAL_RUN.md`.
3. **Repository visibility.** It is private, so the portfolio says "access on request"; making it
   public is your decision (and the arXiv bundle should wait for it).
4. **Cloud.** A GKE deployment needs an authorized account, a budget and your go-ahead
   (`docs/operations/COSTS.md`); nothing was provisioned.
5. **GPU study.** Needs hardware and authorization (`docs/GPU_EXPERIMENT.md`).
6. **Authorship and AI use.** Write the contribution statement yourselves, confirm or correct
   `docs/CONTRIBUTION_RECORD.md`, settle the second author's role, and keep the paper's AI-use
   statement exact (`docs/AUTHOR_CHECKLIST.md`). The paper was not submitted.
7. **Pillow** in the research environment pins (F7): upgrade or accept.
8. **Your own verification.** `docs/portfolio/VERIFICATION_PLAN.md` before using any portfolio
   bullet with a stronger verb than "directed".
9. **The local cluster** exists only in this session's sandbox and stops with it; nothing runs
   on a schedule outside it.

## 10. What needs independent human review

- The proofs (`docs/PROOFS_V2.md`) and the statistics (`docs/STATS_VERIFICATION.md`): a
  mathematician and a statistician (I20).
- The platform's code, especially the action controller's safety requirements and the durability
  of the journal and the audit log, by an engineer who did not write it.
- The security posture, by a security professional (no audit or penetration test was done).
- Every claim in the portfolio, against `docs/CONTRIBUTION_RECORD.md`, by the owner.
- The internal AI reviews' verdicts, including the final acceptance review, which are not
  independent human review.
