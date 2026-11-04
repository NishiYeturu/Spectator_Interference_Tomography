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
