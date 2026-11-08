# SIT in one page

**The question.** When a shared machine slows an LLM service down, does the latency distribution
widen before its 95th percentile breaks the service-level objective, and can a monitor use that
to warn ahead at a false-alarm rate fixed in advance?

**What was done about it.** Registered studies on a CPU contention testbed and four public
production traces, each with its protocol committed before its held-out outcomes were analysed
(in two of them, data-quality checks had read a held-out latency column before registration:
`docs/DATA_ACCESS.md`), and a calibration method with a long-run false-alarm bound that is
proved in the paper for every sequence of scores and delayed labels (the proof is checked by
tests and an AI review, not yet by a person). The answer so far: adding the spread brought no detectable gain on any source,
with very different power from source to source (`paper/v3/REVISION.md` gives the gain each
design could detect); a plain threshold on the current p95 was hard to beat; tracking held its
targets on dense streams and missed them on sparse ones. The manuscript (v0.3, `paper/v3/`)
states these results and their limits; it is not peer reviewed.

**The platform built around it.** A gateway in front of llama.cpp model servers records every
request's lifecycle; a streaming monitor turns it into SLOs, burn-rate alerts, the SIT early
warning and incidents; a bounded, audited controller can pause a batch tier or scale down a
canary, dry run unless a time-limited authorization says otherwise. It runs on a local
Kubernetes cluster with Prometheus, Alertmanager, Grafana and OpenTelemetry. The repository
holds its operating record and its drills: <!-- BEGIN:drills -->22 of the 23 scripted drills (15 incident drills and 8 failure experiments on the monitoring plane) have a counted record, and 16 of those met every expectation set before they ran; the 6 that did not are drills 1 (sudden CPU saturation), 3 (inference queue overload), 9 (network latency spike), C3 (time synchronisation problem), C4 (kubernetes API unavailable to the controller), C6 (controller restart in the middle of an action); not yet run: C7. A GPU drill needs hardware and was not run, and 16 earlier runs are kept as superseded, each with its reason<!-- END:drills -->. It
also holds a closed-loop pilot (E1) in which, over eight episodes, no trigger acted at the
injected fault's strength; benchmarks from a harness that refuses uncommitted trees; a threat
model; and the defects that operating it found (`docs/AUDIT_V3.md`).

**What it is not.** It has no users (synthetic traffic, injected faults, one two-vCPU machine);
the cloud deployment is written and validated but was never applied; the GPU study is specified
but was not run; the CI workflows have not run on GitHub. The author set the requirements and
directed the work; an AI coding agent wrote the code, ran the cluster, drills and measurements
and drafted the documents (`docs/CONTRIBUTION_RECORD.md`), and the reviews in `docs/reviews/` are
internal AI reviews.

**Where to look first.** `README.md` (status and quick start); `docs/platform/SEMANTICS.md` and
`ALERTS.md` (what the monitor guarantees and why a page fires when it does);
`docs/operations/OPERATING_RECORD.md` and `DRILLS.md` (what happened); `docs/AUDIT_V3.md` (what
was wrong and what was fixed); `paper/v3/` (the study).
