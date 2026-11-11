# Taking Reckon to hardware (after publication)

This is a plan for a later, extended version of the paper on a real arm (an SO-101 or better).
Nothing here is part of the submitted study. It records which parts carry over unchanged, which
must change, and what a hardware experiment would need so that its results are as defensible as
the simulation ones.

## What carries over unchanged

| Piece | File | Why it transfers |
|---|---|---|
| Split-conformal threshold, one score per episode | `src/reckon/calibration.py` | Pure NumPy, no simulator dependency |
| Statistics (Wilson, exact McNemar, Holm, paired bootstrap, ratio CIs) | `src/reckon/stats.py` | Operates on per-episode arrays |
| Proposition 1 and its check | `experiments/kinetix/naive_q.py` (logic) | Needs only logged alarms, labels and audit flags |
| Split-shift diagnosis | `experiments/kinetix/split_shift.py` (logic) | Needs only logged score, chunk age and label |
| Protocol structure: frozen before test runs, budget-matched fixed schedules, rate-matched random control, oracle bound, process-only gates | `docs/PROTOCOL.md`, `docs/QUALITY_GATES.md` | Design, not code |

## What must change

1. **The executor.** `src/reckon/kinetix/executor.py` is a JAX `lax.scan` over simulated time.
   On a robot it becomes a control loop at a fixed rate with inference on a second thread. The
   trigger, the forced refresh at `left <= d`, the one-request-in-flight rule and the
   drop-first-d rule port line for line. The delay d is no longer chosen: it is measured
   latency divided by the control period, so log it at every request.
2. **The staleness label.** In simulation the fresh chunk is sampled at every step. On hardware
   that would change the timing being studied. But the label can still be computed **offline**:
   log every observation and the executing chunk, then after the episode run the policy on each
   logged observation and compute D exactly as in simulation. That gives the evaluation label
   (false-trigger rate, oracle-labelled steps) without touching the live run. Only `trackfull`
   needs the label online, so it is dropped on hardware or run with a second inference device.
3. **Paired outcomes.** Common random numbers do not exist on a real arm. Use matched initial
   setups instead: a fixed set of object placements marked on the table, each run once per arm,
   with arm order randomized per placement. McNemar still applies to the pairs.
4. **The oracle.** It needs the label online, so on hardware it is only an offline bound
   (which steps *would* have triggered), not a run.

## A task that makes timing matter

Delay only matters when the world moves while a chunk executes. Static pick-and-place on a slow
arm will show no effect whatever the trigger does. Candidates for an SO-101:
- picking an object that is pushed or rolls during the grasp (a ramp or a slow conveyor);
- tracking and touching a moving target;
- pushing an object to a goal against a disturbance applied mid-episode.

A chunked imitation policy trained with the arm's standard open-source library (for example an
ACT-style policy) is a reasonable start. Sweep delay by adding a known sleep before a chunk is
delivered, on top of the measured latency.

## Sample size

For a paired binary outcome, the number of pairs needed for McNemar is roughly
`n = (z_a sqrt(p_d) + z_b sqrt(p_d - delta^2))^2 / delta^2`, with `p_d` the fraction of
discordant pairs and `delta` the difference in success rate. With 30% discordant pairs, a
10-point difference, two-sided 5% level and 80% power, that is about 230 pairs per contrast
(computed from the formula, not measured). Keep the number of primary contrasts small, as in the
simulation study, so Holm costs little power.

## What to log at every control step

Observation, executing chunk, chunk age, score, trigger decision, request flag, audit flag, and
for each request: send time, arrival time, measured delay in steps. Everything the analysis
scripts need follows from these.

## Publishing the extension

Hardware results plus the offline-label method would be the new content of an extended version.
Check the target journal's policy on overlap with prior publications before writing, and cite
the simulation paper.
