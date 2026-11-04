# Audit of pre-v0.1 claims

Every headline number attached to SIT before v0.1 is treated as unverified until it is reproduced
from code and data that a reader can rerun. This audit classifies each one and records what v0.1
replaces it with. **Quarantined numbers must not appear in the paper, the README, or
`docs/CAREER.md`.**

## Sources examined

| Source | Where | Status |
|---|---|---|
| Science-fair (ISEF/AzSEF) claims | project notes and talks | no code or data in any repository |
| v1 pre-tail build (scorer, detectors, scenario simulators, ablation harness) | earlier development sandbox | **not recoverable**: it was never pushed, the sandbox no longer exists, and an automated recovery from the chat transcript was stopped by a safety filter and not retried |
| Spectator Interference Tomography pipeline | this repository, `experimental/tomography/` (from SIT-2) and the separate SIT-3 repository | code and results available |

## Claim-by-claim verdicts

| # | Claim | Verdict | Evidence |
|---|---|---|---|
| A1 | "Interference score correlates with p95 at r = 0.995" | **Quarantined: circular.** | The simulator that produced it generated latency as a function of the same interference variables the score was computed from, so a near-perfect correlation is expected by construction and says nothing about real systems. The code no longer exists, so the number cannot be re-derived either. |
| A2 | "62% reduction in false-positive bias" | **Quarantined: unverifiable.** | No code, data, or definition of the baseline survives. The closest surviving result is the IRBS drift-bias demonstration in `experimental/tomography/`, which is synthetic (drift and treatment effect are both simulator parameters). |
| A3 | "0 catastrophic events across 90,000 simulations" | **Quarantined: simulation-internal.** | "Catastrophic" was a threshold inside the simulator, and the scheduler was evaluated in the same simulated world whose structure it assumed. Zero events in that world is a property of the model, not evidence of safety. In SIT-3 the corresponding gate (`sit/eval/gates.py::gate_scheduler_safety`) is a placeholder that raises `NotImplementedError`. |
| A4 | "SIT-DPP: 70.7% lower p99 and 59.7% lower CVaR99 than random placement" (`experimental/tomography/results/report/SIT_Report.md`) | **Quarantined: simulation-internal, by the report's own statement.** | The report says every result is produced by simulation. Latency comes from `sit/simulator/latency_generator.py`, which builds slowdowns and tail spikes from seven pairwise "channel pressures" (`interference_channels.py`, `compute_channel_overlap = target.pressure * spectator.pressure`). The tomography estimates exactly those pairwise effects and the scheduler is scored in the same simulator, so the comparison measures consistency with the generative model. |
| A5 | "Calibrated against published latency data from Triton, Redis and gRPC" (same report) | **Quarantined: not external validation.** | The "anchoring" step fits simulator parameters to a few published summary numbers; the method is still evaluated only inside the fitted simulator. |
| A6 | v1 pre-tail detector "45-90 s lead time" | **Quarantined: unmeasured.** | Came from synthetic scenarios with known bugs (see `docs/BUGS.md`). v0.1 measures lead time on real serving data under a pre-registered protocol. |
| A7 | v1 ablation table (full system F1 ≈ 0.45, "no pre-tail" F1 = 1.0) | **Quarantined: harness defect.** | A variant without the method's core signal cannot legitimately score a perfect F1; the harness was broken (see `docs/BUGS.md`, B2). |

## What replaces them in v0.1

- **Real data instead of self-generated worlds.** Latencies are measured from a real inference
  server under real, scheduled contention (`scripts/cpu_testbed/`), plus a public microservice
  benchmark. The simulator in `src/sit/synthetic.py` is used only for unit tests and stress tests,
  and its outputs are labeled synthetic.
- **Labels independent of the detector.** Breaches, episodes and window classes are computed from
  measured latencies only (`src/sit/labels.py`), never from detector internals.
- **Pre-registration.** `docs/PROTOCOL.md` was committed before the evaluation campaign ran.
- **Stated guarantees.** False-alarm control is a theorem with explicit assumptions
  (`docs/GUARANTEE.md`), checked numerically in `tests/test_calibrate.py`, and reported with
  intervals on real data.
- **Measured numbers only** in `docs/CAREER.md`, each traceable through `paper/CLAIMS.md`.

## Guidance for existing materials

If A1-A7 appear on a resume, poster, or application already submitted, they should be replaced by
v0.1's measured numbers at the next opportunity. Describing the earlier work as a
simulation-based prototype that motivated v0.1 is accurate.
