# SIT in one page

> **Draft (2026-11-07 13:15 UTC).** Figures written `{{LIKE_THIS}}` are not yet measured; they
> are filled from the drill, knee and benchmark records when those runs finish, and this
> note is removed then. Do not use the draft.

**The question.** When a shared machine slows an LLM service down, does the latency distribution
widen before its 95th percentile breaks the service-level objective, and can a monitor use that
to warn ahead at a false-alarm rate fixed in advance?

**What was done about it.** Registered studies on a CPU contention testbed and four public
production traces, each with its protocol committed before its held-out outcomes were read, and a
calibration method whose long-run false-alarm bound holds for every sequence of scores and
delayed labels. The answer so far: adding the spread brought no detectable gain on any source,
with very different power from source to source (`paper/v3/REVISION.md` gives the gain each
design could detect); a plain threshold on the current p95 was hard to beat; tracking held its
targets on dense streams and missed them on sparse ones. The manuscript (v0.3, `paper/v3/`)
states these results and their limits; it is not peer reviewed.

**The platform built around it.** A gateway in front of llama.cpp model servers records every
request's lifecycle; a streaming monitor turns it into SLOs, burn-rate alerts, the SIT early
warning and incidents; a bounded, audited controller can pause a batch tier or scale down a
canary, dry run unless a time-limited authorization says otherwise. It runs on a local
Kubernetes cluster with Prometheus, Alertmanager, Grafana and OpenTelemetry. The repository
holds its operating record: {{DRILLS_LINE}}; a closed-loop pilot (E1) in which, over eight
episodes, no trigger acted at the injected fault's strength; benchmarks from a harness that
refuses uncommitted trees; a threat model; and the defects that operating it found (`docs/AUDIT_V3.md`).

**What it is not.** It has no users (synthetic traffic, injected faults, one two-vCPU machine);
the cloud deployment is written and validated but was never applied; the GPU study is specified
but was not run; the CI workflows have not run on GitHub. An AI coding agent wrote most of the
code and drafts under the author's direction (`docs/CONTRIBUTION_RECORD.md`), and the reviews in
`docs/reviews/` are internal AI reviews.

**Where to look first.** `README.md` (status and quick start); `docs/platform/SEMANTICS.md` and
`ALERTS.md` (what the monitor guarantees and why a page fires when it does);
`docs/operations/OPERATING_RECORD.md` and `DRILLS.md` (what happened); `docs/AUDIT_V3.md` (what
was wrong and what was fixed); `paper/v3/` (the study).
