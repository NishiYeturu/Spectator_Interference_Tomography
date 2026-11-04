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
