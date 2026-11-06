# The calibration guarantee, re-derived for v0.2 (G3, Theorem 1 and its corollaries)

This note re-derives guarantee G3 of `docs/GUARANTEE.md` from the code, not from the v0.1 proof,
states every assumption, separates what is established from what is new here, and adds five
results: a tightened constant, variable delays, tightness, a localized (sliding-block) version,
and bounds on adaptation speed and alarm storms. `tests/test_tracker_adversarial.py` checks each
statement with adversarial, property-based inputs; the test that checks a result is named after
it, and `tests/test_theory_exhaustive.py` checks the tracking results on every short sequence.
Everything here is an internal check by the AI system that wrote it. **[human]**: an
independent mathematician should verify sections 2-6 and 9 before the claims appear in a journal.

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

## 5. Proposition 3 (the `B/eta` term is attained) and the constant of the implementation

*For every `alpha` and `H`, a sequence started at `tau_0 = lo` has `K (A/K - alpha) >= B/eta - 1`.*

Start at `tau_0 = lo` and give every window the score `hi` and a normal label. Every window alarms
until `tau` exceeds `hi`, which takes `B / (eta (1-alpha))` applied updates. Over that prefix,
`K (A/K - alpha) = K (1 - alpha) >= B/eta - (1-alpha)`. No bound of the form `c B/(eta K)` with
`c < 1` holds for this update rule **when the start may lie anywhere in `[lo, hi]`**. The `H + 1`
term is attained only up to the factor `max(alpha, 1-alpha)` of Theorem 1'.

**The implemented start is not arbitrary.** `fit` sets `tau_0` to the split-conformal threshold of
the CAL-B normal scores, clipped to `[lo, hi]`, and `[lo, hi]` is their range widened by half its
span on each side. So `tau_0` is at least the smallest calibration score, `lo + B/4`, and, when the
split-conformal rank exists (at least 19 normal windows at `alpha = 0.05`), at most the largest,
`hi - B/4`. The signed bounds of section 3 with the stream's own `tau_0`,

`-((tau_0 - lo)/eta + alpha (H+1)) <= A - alpha K <= (hi - tau_0)/eta + (1-alpha)(H+1)`,

then give `|A/K - alpha| <= (0.75 B/eta + (H+1) max(alpha, 1-alpha)) / K`, which is `42.25/K` at the
defaults instead of `54.75/K`. With fewer CAL-B normal windows the threshold is infinite, `tau_0`
is clipped to `hi`, and the constant is `B/eta + alpha (H+1)`. Proposition 3's sequence needs
`tau_0 = lo`, which `fit` never produces, so it shows the tightness of the rule, not of the
implementation. `experiments/production/guarantee.py` reports both constants per stream.

*Tests:* `test_bound_is_attained_up_to_one_window` (sets `tau_0 = lo` by hand) and
`test_fitted_start_lies_in_the_middle_half_of_the_range`.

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
the tracker under-alarms for a long time; after one that raises them it over-alarms only
briefly. The sign of a finite-stream error is a separate matter: by the telescoping identity it
is the sign of `tau_T - tau_0`. A chained rate above alpha, as in v0.1 (audit A2), means the
threshold ended above where it started, a net climb that the remaining updates had not undone;
Proposition 5 says why such a climb is undone slowly. *Tests:*
`test_downward_adaptation_takes_at_least_delta_over_eta_alpha_windows` (both directions, with the
number of applied updates checked against the lower bounds and shown to attain them within one).

**Proposition 6 (alarm storms on normal windows are bounded).** Every alarmed normal window adds
`+eta (1-alpha)` to `tau`, applied `H` windows later, and `tau` never falls below
`lo - eta alpha (H+1)`. Write `x = (B/eta + alpha (H+1)) / (1 - alpha)`. A run of consecutive
windows that are all **normal** and all alarm has length at most

`H + ceil(x)`,

which is 57 windows at `B/eta = 50`, `alpha = 0.05` and `H = 4` (about 14 minutes of 15 s
windows, 4.75 hours of 300 s windows). The proof: decisions at the `H + 1` steps
`t_1, ..., t_1 + H` precede the storm's first update; the decision at `t_1 + H + j` has had `j`
storm increments applied on top of a threshold that Lemma 1 keeps at or above
`lo - eta alpha (H+1)`, and an alarm needs a clipped score above the threshold, at most `hi`, so
it can alarm only while `j < x`, that is for `j <= ceil(x) - 1`. The bound is attained: `H + 1`
quiet windows at `tau_0 = lo` take `tau` exactly to the floor, and a storm of top scores then
alarms for exactly that many windows. (Corrected 2026-11-05: the first version gave
`H + 1 + floor(x)`, which is the same number unless `x` is an integer, when it is one too many.
Exhaustive enumeration found the difference: `tests/test_theory_exhaustive.py`.)

**The restriction to normal windows matters.** Windows that are undetermined, in breach or
before a breach give no feedback, so alarms on them do not raise the threshold. If a stream has
an undetermined window at least once in every `H + 1`, no window is normal and an alarm run can
last indefinitely. On sparse production strata (for example glm-5.1/B, 227 of 2,880 TEST windows
determined) this is the common case; the proposition says nothing there.

**Silences are bounded too, loosely.** The mirror argument bounds a run of consecutive normal
windows without an alarm by `H + ceil(y)`, `y = (B/eta + (1-alpha)(H+1)) / alpha`: each quiet
normal window applies `-eta alpha`, a decision is quiet only while `tau >= lo` (the lowest clipped
score), and `tau` stays **strictly** below `hi + eta (1-alpha)(H+1)` (an alarm needs a threshold
strictly below `hi`, so the last window decided at or below `hi` that adds an increment was
decided strictly below it), so `j < y`. At the defaults `y = 1,095` exactly, and the bound is
1,099 windows (4.6 hours of 15 s windows, 3.8 days of 300 s windows): too long to be of
operational use. It is attained from a start just below `hi`. (Corrected 2026-11-05: the first
version said `H + 1 + floor(y)`, 1,100 at the defaults, "attained within one"; at the defaults
`y` is an integer and the exact maximum is 1,099.) These are statements in exact arithmetic. The
implementation accumulates `tau += eta (a - alpha)` in floating point, and rounding can make an
attaining sequence one window longer: from `tau_0 = 1 - 2^-53` on `[0, 1]` the silence lasts 1,100
windows in the library and 1,099 in exact rational arithmetic (review A3, 2026-11-06). Computing
`tau` from integer counters would remove the drift, but it would also change the registered
pipeline's floating-point path, so the implementation is left as registered and the bounds are
stated for exact arithmetic. Neither bound says anything about breaches missed. *Tests:* `test_alarm_storms_are_bounded`, `test_alarm_storm_bound_is_attained_from_the_floor`,
`test_silences_on_normal_windows_are_bounded`, and the exhaustive checks of
`tests/test_theory_exhaustive.py` (every sequence of up to 10 windows, small parameters).

## 7. What the guarantee does not say

- **Nothing about recall or lead time.** A threshold above every score satisfies the bound
  asymptotically while detecting nothing.
- **Nothing short-horizon.** For `K` below about 58 normal windows the bound exceeds
  `max(alpha, 1-alpha)` and is vacuous; at `K = 120` it is 45.6 points, valid but of no use. On
  the production traces, three of the four FreeInference strata had 14-120 normal TEST windows:
  at `alpha = 0.05` their chained false-alarm rates ranged from 0 to 36% (up to 64% at
  `alpha = 0.2`) without contradicting Theorem 1. The bound bites only in the busiest stratum
  (3,469 normal windows, bound 1.6 points, every detector within 0.7 points of every target).
- **The range is fixed at calibration.** Scores beyond `[lo, hi]` are clipped. After a regime
  change that moves every score above `hi`, every window alarms until Proposition 6's limit; after
  that, quiet normal windows pull the threshold back below `hi` and alarms recur at rate `alpha`,
  as Theorem 1 requires, but they no longer depend on the score (corrected 2026-11-06, review A9:
  an earlier version said that none alarms afterwards). The bound holds; the detector is useless
  until it is recalibrated.
- **Restarts and checkpoints.** The state is `(tau, lo, hi, eta, alpha)` plus the queue of
  pending windows. Restoring all of it continues the run exactly. Restoring `tau` without the
  queue drops at most `H` labels, which Proposition 2 covers. Restarting from `tau_0` starts a new
  unit with its own bound.

## 8. What is established and what is new

- **Established.** The update `tau <- tau + eta (err - alpha)` and the `O(1/K)` long-run bound
  from boundedness and telescoping are the online quantile tracking of adaptive conformal
  inference ([Gibbs and Candès 2021](https://proceedings.neurips.cc/paper/2021/hash/0d441de75945e5acbc865406fc9a2559-Abstract.html)),
  with extensions to localized and strongly adaptive guarantees (Gibbs and Candès 2024; Bhatnagar
  et al. 2023) and PID-style control (Angelopoulos, Candès and Tibshirani 2023; corrected
  2026-11-05 from "Angelopoulos, Barber and Bates", who wrote the decaying-step-size paper).
  Fixed delays are covered for multi-step forecasting (Hallberg Szabadváry 2024) and by
  [El Halabi and Brandt 2026](https://arxiv.org/abs/2609.07251), who split a `tau`-delayed
  recursion into `tau` interleaved ACI sequences, prove a range lemma for each, and bound the
  long-run miscoverage with an additive `tau/T` term; they do not treat skipped, selective or
  variable delays. Online learning with variable delays is older (Joulani et al. 2013). All are
  in `paper/references.bib`.
- **What this note adds, and how much it is.** The arguments are short adaptations of the
  boundedness-and-telescoping argument; no new technique is claimed, and each result may be
  folklore. The closest prior result (review A2, added 2026-11-06) is Corollary 1 of Wang and
  Hyndman (2024, arXiv:2410.13115v2): a single update chain whose feedback is `h` steps stale, on
  scores in `[-b, b]`, has long-run error at most `(b + eta h)/(eta (T - h))`; with `h = H + 1` and
  every window normal this is Algorithm 1's update, and its Proposition 3 plays the role of our
  range lemma. Hallberg Szabadvary (2024) runs ACI per horizon and inherits ACI's guarantees
  without a delay analysis; El Halabi and Brandt (2026) split a fixed-delay recursion into
  interleaved sequences. What remains here: feedback restricted to the windows that the detector's
  own later labels mark normal, and lost labels (both direct consequences of the single-sequence
  argument, since a skipped update changes neither the in-flight count nor the telescoping
  identity); bounded variable and out-of-order delays (Proposition 2), where the bound covers only
  the labels that were applied, so label loss that correlates with alarms is not controlled; the
  `max(alpha, 1-alpha)` constant and the constant of the implemented start; the tightness of
  `B/eta` for this tracker (Proposition 3); and the adaptation, storm and silence bounds
  (Propositions 5-6), which restate the long-run guarantee as operational limits. Proposition 7 is
  an elementary observation about one-parameter families; Proposition 8 is a closed form for a
  two-class mixture. **[human]** A specialist in online conformal prediction should judge which of
  these are already known.
- **How each was checked here** (by the AI system that wrote them; not a substitute for the
  human review above). Each statement has a property-based adversarial test
  (`tests/test_tracker_adversarial.py`). Lemma 1, Theorem 1', Corollary 4, Proposition 2 and
  Proposition 6 are also checked exhaustively on every sequence of scores, labels and delays up to
  a short length, for parameters small enough that the bounds are reachable, and the run bounds
  are shown to be exact there (`tests/test_theory_exhaustive.py`). That check found the
  off-by-one in Proposition 6's first statement. Propositions 7-8 and the two-parameter
  counterexample are checked in closed form (`tests/test_mixture.py`,
  `tests/test_spread_theory.py`).

## 9. When can a spread carry information the p95 does not? (theory for RQ1/RQ3)

Write the window's latency distribution as `F_theta`, with exact quantiles `q_p(theta)`. *Exact*
means the quantiles of the window's distribution itself, as with unlimited requests per window;
*empirical* means the quantiles of the requests a window actually holds.

Five questions are easy to run together; this section keeps them apart (audit F09):

1. **Deterministic dependence.** Is the exact spread `q_90 - q_75` a function of the exact `q_95`
   over the distributions the stress can produce?
2. **Statistical sufficiency.** Does the window's p95 carry everything the window holds about the
   stress parameter `theta`? (Exact quantiles: a question about the family. Empirical: about the
   requests of one window.)
3. **Predictive information.** Given the p95 history, does the spread change the conditional
   probability of a future breach?
4. **Finite-sample efficiency.** With `n` requests per window, which statistic, or which
   combination, measures the change with less sampling noise?
5. **Operational advantage.** Does a calibrated detector that uses the spread reach higher early
   recall at the same false-alarm rate, on a given workload?

Only the fifth is what the paper measures. The first four explain or fail to explain its answer,
each under its own assumptions.

**Proposition 7 (one-parameter path: the exact spread is a function of the exact p95).** Suppose
that at every time the window's distribution lies on one and the same one-parameter path
`theta -> F_theta` (`theta` in an interval), and that `q_95(theta)` is strictly monotone along
it. Then the exact spread is `g(q_95)` with `g = (q_90 - q_75) o q_95^{-1}` (deterministic
dependence). Consequently, for any event `Y` whatever, the conditional probability of `Y` given
the histories of the exact p95 and the exact spread equals its conditional probability given the
exact p95 history alone: the exact spread adds no predictive information, because it is a
function of what is already conditioned on. No assumption on `Y` is needed for this; what is
needed is the single path. An alarm `1{spread > c}` equals `1{g(q_95) > c}`; it is a one-sided
threshold on the p95 only when `g` is monotone, and otherwise the set `{q : g(q) > c}` need not be
a half-line (`tests/test_spread_theory.py` gives a path with strictly rising p95 and a spread that
rises and falls). (Corrected 2026-11-04 after an outside review: the first version said "a
threshold on the exact p95" without the monotonicity condition.) Location paths (`g` constant),
scale paths (`g` increasing) and the body stretch of the overlapping mixture model below, where
the p95 rises strictly, if slowly, are such paths.

*Proof.* Strict monotonicity makes `theta = q_95^{-1}(q)` a function of the p95, so
`q_90 - q_75 = (q_90 - q_75)(q_95^{-1}(q_95)) =: g(q_95)` at every time, and the sigma-field
generated by both histories equals the one generated by the p95 history. If `g` is
non-decreasing, `1{g(q_95) > c} = 1{q_95 > g^{-1}(c)}` for the appropriate generalized inverse.

**Several stress parameters: Proposition 7 does not apply.** (Corrected 2026-11-05, audit F09.
The first version added "with several stress directions the same holds direction by direction";
that is true of each one-parameter path taken alone and false of the family.) Take a shifted
exponential latency, a fixed service time `m` plus an exponential waiting time of scale `s`:
`q_p = m - s ln(1-p)`, so `q_95 = m + 2.996 s` and the spread is `s ln 2.5 = 0.916 s`. The exact
p95 is strictly increasing in `m` and in `s` separately, yet the states `(m, s) = (3, 1)` and
`(0, 2.0014)` have the same exact p95 (5.996) and spreads 0.916 and 1.834: the exact spread
identifies `s`, which the exact p95 does not (no deterministic dependence, and the p95 is not
sufficient for `theta = (m, s)`). If what happens next depends on `s`, for instance a further
rise in load that multiplies the waiting-time scale by 1.5 (in heavy traffic the mean wait grows
like `1/(1 - rho)`), the next exact p95 is 7.49 from the first state and 8.99 from the second;
with an SLO of 8 only the second breaches. With two latent factors, then, the exact spread can
carry predictive information that the exact p95 lacks, although the p95 responds to both. What
restores Proposition 7's conclusion for a breach event `Y` is a sufficiency assumption on the
target: that `P(Y | theta)` depends on `theta` only through `q_95(theta)`; then
`P(Y | p95, spread) = P(Y | p95)` by the tower property. Nothing in this study tests that
assumption on production data. *Tests:* `tests/test_spread_theory.py`.

**Empirical quantiles: sufficiency fails and the question is efficiency.** With `n` requests per
window the empirical p95 is not sufficient for `theta` even on a one-parameter path (the other
order statistics carry information about `theta` too), so the empirical spread can add
information in finite windows. How much is an efficiency question, and the answer depends on the
direction of the change (corrected 2026-11-06, review A1; an earlier version read the scale figure
as covering location-scale changes). The Bahadur representation gives the joint noise of the
empirical quantiles. Under a change of *scale*, where every quantile grows in proportion, the best
linear combination of level and spread had an effective sample size at most 3.7% larger than the
level alone in the five models v0.1 evaluated (`experiments/theory.py`,
`results/theory/efficiency.csv`). Under a change of *location*, where every quantile moves by the
same amount, the exact spread does not move, but its noise is correlated with the p95's
(correlation 0.44-0.62), so as a control variate it raises the effective sample size by
`rho^2/(1 - rho^2)`: 24-63% asymptotically and 30-79% at 50 requests per window
(`experiments/theory_v2.py`, `results/theory/efficiency_v2.csv`). The p90-p50 pair gains up to 25%
even under scale changes. A single queue's heavy-traffic slowdown is of the scale kind (the waiting
time is approximately exponential with mean `~ 1/(1 - rho)`, Kingman); in the two-factor model above
a change in the waiting scale gains nothing and a change in the fixed service time gains 46%.

**Proposition 8 (a slow subpopulation can hide a body stretch from the p95).** Let a fast class
(share `1 - pi`, quantile function `Q_f`) and a slow class (share `pi`, quantile function `Q_s`) form
the window, and suppose first that the slow class lies entirely above the fast one. The mixture
quantile is then `Q_f(p / (1 - pi))` for `p < 1 - pi` and `Q_s((p - 1 + pi) / pi)` for
`p > 1 - pi`. If `0.05 < pi < 0.10`, the p95 lies in the slow class and the p75 and p90 in the fast
class. A stress that stretches the fast class (contention scaling `Q_f` by a rising `sigma(t)`)
moves the spread and leaves the p95 exactly unchanged as long as the stretched fast class puts no
mass above the current p95; disjoint classes guarantee this (corrected 2026-11-06, review A7: overlap
is not the condition; with overlap the p95 can stay put, as for a fast U(0, sigma) class and a slow
U(0.5, 10) class at pi = 0.08, where the p95 is 4.0625 for every sigma from 1 to 4). Here the exact spread carries information the exact p95
lacks: the p95 does not register the stress at all, a degenerate case of the one-parameter
proposition. For `pi > 0.10` the p90 lies in the slow class too, and for `pi < 0.05` the p95 lies in
the fast class and moves with the stretch (at `pi = 0.10` and `pi = 0.05` the p90, respectively
the p95, sits at the top of the fast class).

With the overlapping log-normal classes below, the p95 rises with the stretch from the start
(checked numerically, not implied by overlap), so Proposition 7 applies again: in exact quantiles the spread's lead is one of
sensitivity, not of information. What remains is the efficiency question, which the simulation
answers. *Tests:* `tests/test_mixture.py` checks the closed form and the insensitive p95 on
disjoint uniform classes, and that the p95 rises strictly along the simulated stretch.

**What the exact paths and finite windows show** (`experiments/mixture.py`; fast class log-normal
with median `sigma`, slow class log-normal with median 8, both with shape 0.5; ramps over
`t in [0, 1]`; synthetic). Along the body stretch with `pi = 0.08`, the exact p95 has risen 0.6% by
`t = 0.1`, the spread 23%.

| Stress | Spread up 25% at t | p95 up 25% at t | Spread crosses its own 95th pct first (n = 50 / 200 / 1,000 requests per window) | p95 first |
|---|---|---|---|---|
| Body stretch, slow class holds the top 8% | 0.115 | 0.635 | 6% / 23% / 64% | 80% / 53% / 13% |
| Body stretch, no slow class | 0.085 | 0.085 | 8% / 2% / 2% | 63% / 79% / 61% |
| Slow share 1% to 10% | 0.310 | 0.305 | 20% / 26% / 18% | 49% / 41% / 50% |

The rest of each row is "same window"; "neither" is at most 1.5%. The first two columns compare
25% relative rises: they measure sensitivity, not information.

So, within these simulated models (three stresses, these parameters):

1. **In exact quantiles, only the body stretch under a slow subpopulation moves the spread far
   ahead of the p95** (25% up at `t = 0.115` against 0.635). It adds information only insofar as
   the p95 is insensitive to the stretch: exactly with disjoint classes, approximately with
   overlapping ones.
2. **Sampling noise removes the advantage at the smaller window sizes simulated.** With 50 requests
   per window, the p95 crosses its own threshold first in 80% of body-stretch ramps: a few extra
   slow requests in a window push the empirical `q_90` into the slow class and inflate the spread's
   noise and threshold. In these mixtures the spread crosses first in most ramps only at about
   1,000 requests per window (64%). That number belongs to these mixtures and parameters; it is
   not a general minimum window size, and another process could move the crossover in either
   direction.
3. **In small windows a spread-first crossing says little about the stress.** At 50 and 200
   requests per window the spread crosses first in 20% and 26% of tail-growth ramps, as often as
   or more often than under body stretch (6% and 23%), although tail growth gives it no advantage.
   In the other two stresses the p95 crosses first or in the same window in 92-98% (body stretch
   without a slow class) and 74-82% (growing slow share) of ramps, at every window size.

Within these simulations, the spread added early warning only under a body stretch beneath a slow
subpopulation that holds the p95, and only with large windows. These are findings about three
simulated stresses, neither necessary nor sufficient conditions for other latency processes: with
several latent factors (above) the exact spread can carry predictive information whenever the
p95 does not determine the factor that drives the next breach. The production windows of this
study hold 20 to about 150 requests. The empirical answer on production TTFT (FreeInference,
`PROTOCOL_P.md`) is consistent with the simulations without confirming their mechanism: no
detectable gain, with an upper bound of 9.6 points that treats episodes as independent
(`docs/RESULTS_V2.md` gives the cluster-robust versions, which are wider).
