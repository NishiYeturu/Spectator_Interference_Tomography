# Deviations from the pre-registered protocol

Each entry: date, what changed, why, and the effect on results. An empty list means the analysis
followed `docs/PROTOCOL.md` exactly.

## D1 (2026-11-04) — add a continuous-stream variant of the tracking calibrator

**What.** In addition to the pre-registered tracking rule, which restarts from the CAL-B threshold
at the start of every test run, we also report `track-chain`: the same tracker carried across the
test runs in time order, as it would run in a continuous deployment.

**Why.** Each 20-minute run contains only about 50-70 normal windows, while Theorem 3's bound is
`(B/eta + H + 1)/K` with `B/eta = 50` at the pre-registered step size. Per run, that bound exceeds
1, so the pre-registered H1 criterion could not fail and would be uninformative. Chaining the runs
gives `K` in the hundreds, where the bound is informative. The pre-registered per-run results are
still reported, unchanged.

**When.** Decided while writing the analysis code, before any test-split result was computed.

## D2 (2026-11-04) — testbed configuration corrected after the first campaign run failed

**What happened.** The first campaign run (`conv-01`, rate 3.5 req/s, two noisy-neighbor worker
processes) entered sustained overload two minutes in, when a burst in the trace segment pushed
arrivals to about 5.7 req/s; the inference server was then killed by the kernel's
out-of-memory killer 15 minutes in (5.6 GB resident). The cause of the memory growth was
llama.cpp's host-memory prompt cache, which defaults to 8 GB and exceeded the VM's memory limit.
`conv-02` was stopped part-way. Both partial runs are kept, unused, in
`data/testbed/campaign-2026-11-aborted/`. No detector was run on any campaign data.

**What changed (all before any evaluation):**
1. `llama-server` runs with `--cache-ram 0` (host prompt cache off; resident memory now stays
   near 1 GB, recorded at 1 Hz in `sysmon.csv`).
2. Conversation-trace rate 3.5 → 2.5 req/s, so trace bursts stay below capacity without
   interference.
3. One noisy-neighbor worker instead of two; episode plateaus 20-90 s (was 30-120 s), ramps
   0/15/30/60 s (was 0/30/60/90 s), at least 90 s quiet between episodes (was 75 s). With two
   workers or longer plateaus, a single episode at 2.5-3.0 req/s created queues of 300-500
   requests that took more than four minutes to drain, so later episodes overlapped earlier ones
   and almost no breach-free windows remained.
4. The CPU-type neighbor now renormalises its matrices each iteration. Before, values overflowed
   to infinity and NaN after a few seconds; floating-point throughput on this CPU is unaffected by
   such values, so the contention was real, but the warnings flooded the log.

**Evidence.** Pilots `pilot6`-`pilot8` (excluded from all analyses) with forced episodes: with
the final settings, a strong memory-bandwidth episode raised window p95 TTFT from about 1 s to
about 32 s and recovered within about a minute of the episode ending, and a milder CPU episode
raised it to about 7 s.

**Unchanged:** run list, seeds, splits, durations, windowing, SLO rule, methods, tuning budget,
calibration rules and statistics. The code-trace rate stays at 2.2 req/s.

## D3 (2026-11-04) — analysis details the protocol left open (clarifications, not changes)

Decided while writing `experiments/make_tables.py`, before any TEST result was computed.

1. **Which tracking rule carries H2 and H3.** The pre-registered per-run rule (`track`) is the
   primary rule for the H2 and H3 tests; the chained rule from D1 is reported beside it as a
   secondary analysis.
2. **GBT in paired tests.** McNemar and Wilcoxon need one detection per episode; for the GBT
   forecaster they use training seed 0. Its metrics in the tables are the mean and range over the
   ten seeds, as pre-registered.
3. **Pooling.** False-alarm rate = total false alarms / total normal windows over the TEST runs;
   early recall = total early-detected / total eligible episodes; precision = total alarmed
   pre-breach windows / total alarmed labeled windows. Wilson intervals use the pooled counts and
   do not account for dependence between windows of one run; the run-level bootstrap in the H3
   effect sizes does.
4. **SLO sensitivity** (protocol section 2) is run at the primary `alpha = 0.05` only, with all
   methods and rules.
5. **RCAEval injection measure** (addendum A): a decision is time-stamped at the end of its
   window; "alarm after injection" means a decision time after the logged injection time; the
   delay is measured from the injection to that decision.
6. **Build-harness activity** (post hoc). The campaign shares its 2-vCPU VM with the build
   session that wrote the analysis code. CPU-heavy commands during the campaign were wrapped to
   log their start and end times; `experiments/harness_sensitivity.py` repeats the primary
   metrics without windows that overlap those intervals (plus 60 s). This is a sensitivity
   analysis, labeled as post hoc wherever it is reported.
