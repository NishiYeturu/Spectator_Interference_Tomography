# The calibration guarantee, re-derived for v0.2 (G3, Theorem 1 and its corollaries)

This note re-derives guarantee G3 of `docs/GUARANTEE.md` from the code, not from the v0.1 proof,
states every assumption, separates what is established from what is new here, and adds five
results: a tightened constant, variable delays, tightness, a localized (sliding-block) version,
and bounds on adaptation speed and alarm storms. `tests/test_tracker_adversarial.py` checks each
statement with adversarial, property-based inputs; the test that checks a result is named after
it. Everything here is an internal check by the AI system that wrote it. **[human]**: an
independent mathematician should verify sections 2-6 before the claims appear in a journal.

## 1. Setting, exactly as implemented

`DelayedQuantileTracker` (`src/sit/calibrate.py`) driven by `Detector` (`src/sit/detector.py`):

- Calibration fixes an interval `[lo, hi]`: the range of the CAL-B normal scores widened by half
  its span on each side. Write `B = hi - lo`, step `eta = 0.02 B`, target `alpha in (0, 1)`. The
  starting threshold `tau_0` is the split-conformal threshold of CAL-B, clipped to `[lo, hi]`.
- Window `t`: score `s_t` (any real, `+-inf` or NaN). The decision uses `c_t = clip(s_t)` with NaN
  mapped to `lo` and `+-inf` to the nearest end, and `a_t = 1{c_t > tau_t}`.
- Feedback: after deciding window `t`, the tracker receives the label of window `u = t - H` (the
  oldest pending window), and only if that window is **normal**, i.e. it was determined, was not
  in breach, and all of its `H` following windows were determined and not in breach. Then
  `tau <- tau + eta (a_u - alpha)`. Pre-breach, in-breach, undetermined and unlabeled windows give
  no feedback. This is selective feedback: whether a window updates the threshold depends on
  labels that may depend on the scores and on the alarms in any way.

No assumption is made on the scores, the labels or their dependence: everything below holds for
every sequence, including sequences chosen by an adversary who sees every threshold and alarm.

## 2. Lemma 1 (range)

*If `tau_0 in [lo, hi]`, then `lo - eta alpha (H+1) <= tau_t <= hi + eta (1 - alpha)(H+1)` for
all `t`.*

**Proof.** Each step changes `tau` by `-eta alpha`, `0` or `+eta (1-alpha)`. Suppose `tau_t > hi`
and let `s < t` be the last step with `tau_s <= hi`. For `s < r < t`, `tau_r > hi >= c_r`, so
`a_r = 0`. The increment applied at step `r` concerns window `r - H`; it can be positive only if
`a_{r-H} = 1`, which requires `r - H <= s`. Among the steps `s, ..., t-1`, at most `H + 1` (those
with `r <= s + H`) can apply a positive increment. Hence
`tau_t <= tau_s + (H+1) eta (1-alpha) <= hi + (H+1) eta (1-alpha)`. The lower bound is
symmetric: while `tau < lo`, every decision alarms (`c >= lo > tau`), so only windows decided
before `tau` fell below `lo` can apply a decrease, at most `H + 1` of them. QED.

Note that NaN scores map to `lo`, so they alarm only when `tau < lo`, which the lemma bounds;
infinite scores are clipped. Undetermined windows decide with whatever score they have but never
give feedback, so they do not enter the argument.

## 3. Theorem 1 (v0.1) and Theorem 1' (tighter constant)

Let `K` be the number of normal windows whose feedback has been applied and `A` the number of
those that alarmed. Every applied update changes `tau` by `eta (a - alpha)`, so the updates
telescope:

`tau_T = tau_0 + eta (A - alpha K)`, hence `A - alpha K = (tau_T - tau_0) / eta`.

With `tau_0 in [lo, hi]` and Lemma 1,

`-(B/eta + alpha (H+1)) <= A - alpha K <= B/eta + (1 - alpha)(H+1)`.

- **Theorem 1 (v0.1):** `|A/K - alpha| <= (B/eta + H + 1) / K`.
- **Theorem 1' (new constant):** `|A/K - alpha| <= (B/eta + (H+1) max(alpha, 1-alpha)) / K`, and
  more precisely the signed bounds above. At `alpha = 0.05` the delay term shrinks from `H + 1` to
  `0.95 (H + 1)`. The gain is small because `B/eta = 50` dominates.

In the evaluation, `K` is the count of NORMAL-class windows: a window is NORMAL only if its
whole horizon lies inside the run (`sit.labels.window_classes`), so every NORMAL window's
feedback is applied before the run ends, and `K` equals the number of updates. Per-run tracking
gives one bound per run; chained tracking carries `tau` across runs, is one unit, and loses no
update.

*Tests:* `test_range_and_rate_bound_hold_for_adversarial_labels` (Lemma 1, Theorem 1, Theorem 1'
on every prefix, with NaN and infinite scores and four adversarial label policies, including
"normal only when the window alarmed").

## 4. Proposition 2 (variable and out-of-order delays)

*If the label of window `u` arrives after `D_u <= D` windows (any order, several labels may arrive
at once, some labels may never arrive), Lemma 1 and Theorem 1' hold with `H` replaced by `D`.*

**Proof.** The argument of Lemma 1 only uses that a positive increment applied at or after step
`s` comes from a window decided at or before `s` and applied within `D` steps of it. At most
`D + 1` windows (`s - D, ..., s`) qualify, whatever the order of arrival. Labels that never
arrive simply remove terms from the telescoping sum. QED.

*Test:* `test_variable_delays_keep_the_bound_with_the_maximum_delay`.

## 5. Proposition 3 (the `B/eta` term is attained)

*For every `alpha` and `H`, a sequence exists with `K (A/K - alpha) >= B/eta - 1`.*

Start at `tau_0 = lo` and give every window the score `hi` and a normal label. Every window alarms
until `tau` exceeds `hi`, which takes `B / (eta (1-alpha))` applied updates. Over that prefix,
`K (A/K - alpha) = K (1 - alpha) >= B/eta - (1-alpha)`. No bound of the form `c B/(eta K)` with
`c < 1` holds for this tracker. The `H + 1` term is attained only up to the factor
`max(alpha, 1-alpha)` of Theorem 1'.

*Test:* `test_bound_is_attained_up_to_one_window`.

## 6. Corollaries that bound behaviour over finite stretches

**Corollary 4 (localized guarantee).** The telescoping identity holds between any two steps, and
Lemma 1 bounds `tau` at both ends. So over **any** block of `K` consecutive applied updates, not
only those counted from the start,

`|A_block/K - alpha| <= (B + eta (H+1)) / (eta K) = (B/eta + H + 1) / K`.

The guarantee is therefore uniform over time: after a distribution shift, the block of updates
that follows it obeys the same bound as the whole stream. It follows directly from the
boundedness of `tau` and is not claimed as new; adaptive conformal methods that target such
localized guarantees explicitly are cited in section 8.

**Proposition 5 (adaptation speed is asymmetric).** Each update moves `tau` down by at most
`eta alpha` and up by at most `eta (1-alpha)`. To lower the threshold by `Delta` takes at least
`Delta/(eta alpha)` updates, and to raise it at least `Delta/(eta (1-alpha))`. With
`eta = 0.02 B` and `alpha = 0.05`, crossing the whole range takes

| Direction | Updates | 15 s windows (testbed) | 300 s windows (production traces) |
|---|---|---|---|
| Down (detector became quieter) | at least 1,000 | at least 4.2 h | at least 83 h |
| Up (detector became noisier) | at least 52.6 | at least 13 min | at least 4.4 h |

counting one update per normal window. After a shift that lowers the scores of normal windows,
the tracker under-alarms for a long time. This is the mechanism behind v0.1's upward bias of the
chained false-alarm rate (audit A2), and it bounds how fast any recalibration of this kind can
recover. *Test:* `test_downward_adaptation_takes_at_least_delta_over_eta_alpha_windows`.

**Proposition 6 (alarm storms are bounded).** Every alarmed normal window adds `+eta (1-alpha)`
to `tau`, applied `H` windows later, and `tau` never starts below `lo - eta alpha (H+1)`. A run of
consecutive alarmed normal windows therefore has length at most

`H + 1 + (B/eta + alpha (H+1)) / (1 - alpha)`,

which is 57.9, so at most 57 windows, at `B/eta = 50`, `alpha = 0.05` and `H = 4` (about
14 minutes of 15 s windows, 4.75 hours of 300 s windows). The proof: decisions at the `H + 1`
steps `t_1, ..., t_1 + H` precede the storm's first update; the decision at `t_1 + H + j` has had
`j` storm increments applied on top of a threshold that Lemma 1 keeps at or above
`lo - eta alpha (H+1)`, so it can alarm only while
`j < (B/eta + alpha (H+1))/(1 - alpha)`. *Test:* `test_alarm_storms_are_bounded`. Silences have no comparable bound: a threshold above every score is
allowed to stay there for up to the times of Proposition 5.

## 7. What the guarantee does not say

- **Nothing about recall or lead time.** A threshold above every score satisfies the bound
  asymptotically while detecting nothing.
- **Nothing short-horizon.** For `K` below about `B/eta = 50` normal windows the bound exceeds
  `max(alpha, 1-alpha)` and is vacuous. On the production traces, three of the four
  FreeInference strata had 14-120 normal TEST windows: their chained false-alarm rates ranged
  from 0 to 36% without contradicting Theorem 1. The bound bites only in the busiest stratum
  (3,469 normal windows, bound 1.6 points, every detector within 0.7 points of every target).
- **The range is fixed at calibration.** Scores beyond `[lo, hi]` are clipped. After a regime
  change that moves every score above `hi`, every window alarms until Proposition 6's limit, and
  none alarms afterwards. The bound holds; the detector is useless until it is recalibrated.
- **Restarts and checkpoints.** The state is `(tau, lo, hi, eta, alpha)` plus the queue of
  pending windows. Restoring all of it continues the run exactly. Restoring `tau` without the
  queue drops at most `H` labels, which Proposition 2 covers. Restarting from `tau_0` starts a new
  unit with its own bound.

## 8. What is established and what is new

- **Established.** The update `tau <- tau + eta (err - alpha)` and the `O(1/K)` long-run bound
  from boundedness and telescoping are the online quantile tracking of adaptive conformal
  inference ([Gibbs and Candès 2021](https://proceedings.neurips.cc/paper/2021/hash/0d441de75945e5acbc865406fc9a2559-Abstract.html)),
  with extensions to localized and strongly adaptive guarantees (Gibbs and Candès 2024; Bhatnagar
  et al. 2023), PID-style control (Angelopoulos, Barber and Bates 2023) and delayed feedback
  (El Halabi and Brandt 2026; online learning with delays, Joulani et al. 2013). All are in
  `paper/references.bib`.
- **New here, modest.** The detector's own labels choose which windows give feedback (selective
  feedback driven by future breaches), together with the delayed range lemma that makes the
  `O(1/K)` argument go through for it. Also new: the `max(alpha, 1-alpha)` constant, variable
  delays (Proposition 2), the tightness of `B/eta` for this tracker (Proposition 3), and the
  adaptation and alarm-storm bounds (Propositions 5-6), which turn the long-run statement into
  operational ones. **[human]** A specialist should judge whether the selective-feedback lemma is
  already folklore.

## 9. When can a spread carry information the p95 does not? (theory for RQ1/RQ3)

Write the window's latency distribution as `F_theta`, with exact quantiles `q_p(theta)`.

**Proposition 7 (one-factor families: no incremental information).** If `theta` is
one-dimensional and `q_95(theta)` is strictly monotone, the exact spread `q_90 - q_75` is a
deterministic function of `q_95`. So the spread adds no information about `theta`, and none about
any future breach that depends on the past only through `theta`. With empirical quantiles it can
only reduce estimation noise; v0.1's efficiency analysis bounds that gain at 3.7% of effective
sample size for location-scale changes (`experiments/theory.py`, `results/theory/efficiency.csv`).
Queueing slowdowns in heavy traffic are of this kind: the waiting time is approximately
exponential with mean `~ 1/(1 - rho)` (Kingman), a scale family, so the spread and the p95 move
in proportion.

**Proposition 8 (two factors: the spread can lead).** Let a fast class (share `1 - pi`, quantile
function `Q_f`) and a slow class (share `pi`, quantile function `Q_s`, lying above the fast class)
form the window. For `p < 1 - pi` the mixture quantile is `Q_f(p / (1 - pi))`; for `p > 1 - pi` it
is `Q_s((p - 1 + pi) / pi)`. Three stresses move the statistics in different orders:

- *Body stretch with a slow class holding the tail* (`pi >= 0.05`; contention scales `Q_f` by a
  rising `sigma(t)`). `q_75` and `q_90` lie in the fast class and grow with `sigma`; `q_95` lies in
  the slow class and does not move until the stretched fast class overtakes the slow class's
  lower quantiles. Then `q_95` rises and can breach. **The spread leads.**
- *Body stretch without a slow class in the top 5%* (`pi < 0.05`). Every quantile below `1 - pi`
  scales with `sigma`, so the spread and `q_95` move in proportion: a one-factor family
  (Proposition 7). Neither leads.
- *Tail growth* (`pi(t)` rising, the fast class unchanged). `q_95 = Q_f(0.95/(1 - pi))` climbs
  steeply as `pi -> 0.05` and then jumps into the slow class; `q_90` follows once `pi > 0.1`. In
  relative terms the two rise together (below).

**What the exact paths and finite windows show** (`experiments/mixture.py`; fast class
log-normal with median `sigma`, slow class log-normal with median 8, both with shape 0.5; ramps
over `t in [0, 1]`; synthetic):

| Stress | Spread up 25% at t | p95 up 25% at t | Spread crosses its own 95th pct first (n = 50 / 200 / 1,000 requests per window) | p95 first |
|---|---|---|---|---|
| Body stretch, slow class holds the top 8% | 0.115 | 0.635 | 6% / 23% / 64% | 80% / 53% / 13% |
| Body stretch, no slow class | 0.085 | 0.085 | 8% / 2% / 2% | 63% / 79% / 61% |
| Slow share 1% to 10% | 0.310 | 0.305 | 20% / 26% / 18% | 49% / 41% / 50% |

(The rest of each row is "same window"; "neither" is at most 1.4%.)

So, within these models:

1. **Only body-first degradation under a slow tail lets the spread lead**, by a wide margin in the
   exact quantiles (t = 0.115 against 0.635).
2. **Sampling noise removes the lead at realistic window sizes.** With 50 requests per window,
   the p95 still crosses its own threshold first in 80% of ramps, because a few extra slow
   requests in a window push the empirical `q_90` into the slow class and inflate the spread's
   noise and threshold. The lead appears in most ramps only at about 1,000 requests per window.
3. **In the other two stresses the p95 crosses first or in the same window** in 92-98% of ramps
   (body stretch without a slow class) and 74-82% (growing slow share), at every window size. This
   is what Proposition 7 and v0.1's efficiency analysis predict for one-factor changes.

The spread can therefore add early warning only when degradation stretches the body under a slow
subpopulation and windows are large. Its value is lost in one-factor (scale) slowdowns, when slow
subpopulations grow, and in small windows. These are sufficient conditions within the models,
not a characterization of every latency process. The production windows of this study hold 20 to
about 150 requests. The empirical answer on production TTFT (FreeInference, `PROTOCOL_P.md`) is an
upper bound of 9.6 points on the gain, consistent with this analysis.
