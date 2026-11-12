# Protocol for the Kinetix study

**Status: frozen on 2026-11-11, before any run on the test seeds.** Later changes go in a dated
"Deviations" section at the end; nothing above it is edited.

Development so far used one level-agnostic pilot on seeds 502 and 1000 (fixed schedules, an
oracle trigger and a random trigger on four levels, 128 episodes each). No test seed (2000 and
above, 3000 and above) has been run.

## Question

A policy returns a chunk of 8 actions per query and a query takes `d` control steps. At equal
inference cost, does choosing *when* to re-query from an online score beat re-querying on a fixed
schedule? And when the threshold of that trigger is calibrated to a nominal false-trigger rate,
does the rate hold once the trigger itself decides which states are visited?

## Setting

- Simulator and policies: Kinetix levels with the released real-time-chunking imitation policies
  (pins in `environments/kinetix/PINS.md`), the same wrapper stack and 5 flow steps as upstream's
  evaluation. Simulation only.
- Execution: `src/reckon/kinetix/executor.py`. New chunks are sampled with upstream's guided
  real-time chunking ("exp" schedule, guidance weight capped at 5), conditioned on the chunk
  being executed, with the delay and the number of actions left taken per environment.
- Delay regimes: `d1` (1 step), `d2` (2 steps), `burst` (1 step, 3 steps while in a burst; a
  two-state Markov chain per environment, enter 0.1, exit 0.3).
- Levels: the first six in upstream's order: `grasp_easy`, `catapult`, `cartpole_thrust`,
  `hard_lunar_lander`, `mjc_half_cheetah`, `mjc_swimmer`. The order is upstream's, so no level is
  chosen by its results. If time allows, the remaining six are run with the same protocol and
  reported as an extension, never mixed in after seeing results.
- Episodes: 128 per arm per level per regime (seed 2000), the first episode of each environment,
  as upstream reports.

## Definitions

- **Staleness label.** At every step one fresh chunk is sampled (guided, as above). `D` is the
  root-mean-square difference between the old chunk and the fresh one over the first two actions
  the fresh chunk would supply if requested now (those after the delay).
  A step is *normal* when `D < eps`. `eps` is the 0.9 quantile of `D` when the policy is
  re-queried at every step with no delay (seed 3002), per level.
- **Eligible step.** No request is in flight and at least one step has passed since the last one.
- **False trigger.** `score > threshold` at an eligible normal step. The false-trigger rate is
  false triggers over eligible normal steps.
- **Cost.** Requests per control step, forced and audit requests included.
- **Matched fixed schedule.** For an arm with cost `r`, the fixed schedule with the smallest cost
  that is at least `r` (the baseline is never given less budget than the arm).

## Arms (per level and regime)

| Arm | What it does |
|---|---|
| `fixed_s` | Request every `s` steps, `s` from `max(1, d)` to `8 - d` |
| `random_p` | Request with probability `p` at eligible steps, `p` in 0.1, 0.25, 0.5 |
| `oracle` | Request when the step is not normal (uses the label; an upper reference, not deployable) |
| `split_a` | Observation-drift score; split-conformal threshold at `alpha` in 0.1, 0.2, 0.4, from one random eligible normal step per episode of a calibration run under the longest fixed schedule (seed 3000) |
| `trackfull_a` | Same start; threshold then tracks `tau += eta (trigger - alpha)` on every eligible normal step (needs every label: simulation only) |
| `trackipw_a` | Tracks using only labels seen at requests, with audit requests at probability 0.05 and inverse-probability weights |
| `tracknaive_a` | Same labels and audits, no weights |
| `rate_p` | No labels: threshold tracks a target trigger rate over eligible steps, 0.1, 0.2, 0.4 |
| `lsplit_a`, `lrate_p` | As `split_a` and `rate_p` with a learned score: logistic regression of "stale" on per-dimension observation drift and chunk age, fit on seed 3003, calibrated on seed 3004 |

`eta` is 0.002 of the calibration score range per label. Thresholds are shared by the batch.

## Endpoints

- **Primary.** Solve rate of an arm minus solve rate of its matched fixed schedule, paired by
  environment index, pooled over the six levels, per regime.
- **Primary contrasts (12).** `split_a0.2`, `lsplit_a0.2`, `rate_p0.2`, `lrate_p0.2`, each in
  `d1`, `d2`, `burst`. Exact McNemar tests, Holm-corrected over these 12. Paired bootstrap 95%
  intervals. All other comparisons are descriptive.
- **Calibration endpoint.** Empirical false-trigger rate, with an episode-bootstrap 95% interval,
  next to nominal `alpha`, for `split`, `lsplit`, `trackfull`, `trackipw`, `tracknaive`.
- **Controls, always reported.** `random_p` (does the score carry information beyond the cost?),
  `oracle` (how much is there to gain?), every `fixed_s`.
- Also reported: share of steps executed while not normal, starved steps, forced requests.

## Rules

- A nonsignificant difference is reported as "not shown", never as "equivalent".
- If a calibrator misses its nominal rate, that is a result and is reported as prominently as any
  other.
- If the oracle does not beat matched fixed schedules, the paper says that re-query timing has
  little to gain in this setting.
- A run that crashes is rerun with the same seed; the log is kept. No run is dropped for its
  result.
- Every number in a document is produced by `experiments/kinetix/analyze.py` from saved runs.

## Deviations

- 2026-11-11, before any test-seed run: chunk generation changed from unconditioned sampling to
  upstream's guided real-time chunking, and the label was moved to the actions after the delay.
  Reason: on the development pilot (one level, 128 episodes per arm, seeds 502 and 1000),
  unconditioned re-sampling made more frequent re-querying no better and sometimes worse, which
  confounds "when to re-query" with switching between unrelated samples. The text above was
  updated to match; the earlier wording is in commit `bd51ed0`. Development runs continue on
  seeds 502 and 1000 only.
- 2026-11-11, before any test-seed run: a precision rule was added (`docs/QUALITY_GATES.md`, G5).
  If the pooled 95% interval half-width of any primary contrast exceeds 4 points, one more block
  of 128 episodes per arm is run on the next test seed for every arm, level and regime, at most
  twice. The decision depends only on interval width, never on the direction of an effect.
- 2026-11-11, before any test-seed run, after the development pilot on two levels (seeds 502 and
  1000, guided chunks): the run budget was cut to fit about 13 hours of CPU time. Changes:
  - Regimes: `d1` and `burst` are primary. `d2` moves to a secondary study, run after the primary
    campaign with the same arms, and reported separately.
  - Primary contrasts: 8 (`split_a0.2`, `lsplit_a0.2`, `rate_p0.2`, `lrate_p0.2`, in `d1` and
    `burst`), Holm-corrected over these 8.
  - `trackfull`, `trackipw`, `tracknaive` run at `alpha = 0.2` only; `lrate` at 0.2 only.
  - Precision rule (G5): at most one extra block (seed 2001), run for every fixed schedule and the
    four primary trigger arms on every level and regime, since those are the arms the primary
    contrasts use.
  Reason: the pilot measured about 150 s per run of 128 episodes on 2 CPU cores. None of these
  choices depends on which arm did better in the pilot.
- 2026-11-11, after the primary analysis and before any `d2` result was analyzed (the `d2` files were
  only checked to load): the secondary `d2` study tests the same four contrasts as the primary family
  (`split_a0.2`, `lsplit_a0.2`, `rate_p0.2`, `lrate_p0.2`), exact McNemar, Holm-corrected within `d2`
  only. These results are reported separately and do not change the primary family.
