# What SIT guarantees, exactly

This file is the single source of truth for SIT's statistical claims. The paper states the same
results with the same wording (`paper/sections/05_guarantees.tex`); if the two ever differ, this file
wins and the paper is wrong.

## 1. Setting and events

- Time is divided into windows `t = 1, 2, ...` of length `Δ` seconds. Window `t` holds the latencies
  of requests whose latency **became observable** during it (for time to first token: when the
  first token arrived, or at the client timeout for requests that never produced one). `Q_t(p)` is the empirical `p`-quantile of those
  latencies (linear interpolation, Hyndman–Fan type 7).
- A window with fewer than `n_min` completed requests is **undetermined**.
- The SLO is "`p95` latency at most `T`". Window `t` is **in breach** when `Q_t(0.95) > T`.
- The **horizon** is `H ≥ 1` windows.
- Window `t` is **normal** when it is determined, not in breach, and windows `t+1, ..., t+H` are all
  determined and not in breach. Normal windows are the breach-free windows of the claims below.
- Window `t` is **pre-breach** when it is determined, not in breach, and some window in
  `t+1, ..., t+H` is in breach. (An undetermined window is labeled undetermined whatever follows.)
- At the end of window `t` the detector computes a **score** `s_t` from data available at that
  time and raises an **alarm** `A_t = 1{s_t > τ_t}`.
- A **false alarm** is an alarm on a normal window. The **false-alarm rate** is the fraction of
  normal windows that raise an alarm.

Being normal depends on the next `H` windows, so it is known only `H` windows later. Alarms on
pre-breach windows are early warnings; alarms on in-breach windows are late detections. Neither
counts as a false alarm.

## 2. Guarantee G1 — split conformal threshold (marginal, finite sample)

Calibration uses `n` normal windows with scores `S_1, ..., S_n`. Let
`k = ⌈(n + 1)(1 − α)⌉` and `τ = S_(k)`, the `k`-th smallest score (`τ = +∞` if `k > n`).

**Claim.** If the scores of the `n` calibration normal windows and of a test normal window are
**exchangeable**, then

    P(a normal test window raises an alarm) = P(S_{n+1} > τ) ≤ α,

and, if the scores are almost surely distinct, `P(S_{n+1} > τ) ≥ α − 1/(n + 1)`. The probability
is over the calibration windows and the test window jointly.

**What it does not say.** It is a statement about the average over calibration sets, not about
the particular calibration set in use. It says nothing about recall or lead time. It does **not**
hold on real latency traces, because consecutive windows are autocorrelated and the load and
interference processes drift, so calibration and test windows are not exchangeable. **G1 is
therefore not claimed for any real trace.** On real traces we report the measured false-alarm rate
next to `α` (§5).

## 3. Guarantee G2 — PAC threshold (training-conditional)

Let `k* = min{k : P(Binomial(n, 1 − α) ≥ k) ≤ δ}` and `τ = S_(k*)` (`τ = +∞` if no such
`k ≤ n` exists; the detector then reports that more calibration data is needed).

**Claim.** If calibration and test normal-window scores are i.i.d. with a continuous distribution,
then with probability at least `1 − δ` over the calibration set,

    P(S_test > τ | calibration set) ≤ α.

This is the Neyman–Pearson "umbrella" threshold: the coverage of the `k`-th order statistic is
`Beta(k, n − k + 1)` distributed, and `k*` is chosen so that the coverage falls below `1 − α` with
probability at most `δ`. Same caveat as G1: i.i.d. normal windows are an idealization that real
traces violate, so G2 is checked on synthetic data only and is not claimed for real traces.

## 4. Guarantee G3 — delayed-feedback quantile tracking (deterministic, long run)

This is the guarantee SIT relies on for real, non-stationary traffic.

**Algorithm.** Scores are clipped to `[0, B]`. Start with a threshold `τ_1 ∈ [0, B]` and a step
size `η > 0`. At the end of each window `t`:

1. compute `s_t`, raise the alarm `A_t = 1{s_t > τ_t}` with the current threshold, and remember
   `(t, A_t)`;
2. window `u = t − H` now has a known label. If `u` was normal, update
   `τ ← τ + η (A_u − α)`. If it was not normal, do nothing.

**Claim (Theorem 1 in the paper, label `thm:track`; `docs/PROTOCOL.md` calls it Theorem 3).** For **every** sequence of scores in `[0, B]` and every
sequence of breach labels — no exchangeability, stationarity or independence is assumed — the
threshold stays in `[−ηα(H + 1), B + η(1 − α)(H + 1)]`, and after the labels of the first `K`
normal windows are known,

    | (number of false alarms among them) / K − α |  ≤  (B/η + H + 1) / K.

So the long-run false-alarm rate on normal windows converges to `α` at rate `O(1/K)`, for any
traffic, drift or interference pattern.

**Proof sketch.** An upward step requires `A_u = 1`, so `τ_u < s_u ≤ B` when window `u` was
decided; between deciding `u` and applying its own update, at most `H` other updates arrive
(windows `u − H, ..., u − 1`), each at most `η(1 − α)`. Hence `τ < B + η(1 − α)(H + 1)` right
after any upward step. The lower bound is symmetric. Summing the updates telescopes:
`τ_final − τ_1 = η Σ_k (A_k − α)`, and both thresholds lie in the bounded range. The full proof is
in the paper's appendix and is checked numerically, including adversarial sequences, in
`tests/test_calibrate.py`.

**What it does not say.**
- It controls the **long-run average**. Over a short stretch the false-alarm rate can be far from
  `α`, for example right after an abrupt change; we report rolling false-alarm rates.
- It says nothing about any single window: it is not a probability statement.
- It says nothing about recall or lead time. A score of pure noise, tracked by the same rule,
  satisfies it and warns early for only about `1 − (1 − α)^H` of episodes (18.5% at `α = 5%`,
  `H = 4`); usefulness is an empirical question answered in the evaluation.
- The bound depends on `B/η`: a small step size gives a smoother threshold but a slower
  convergence of the average.

## 5. What we report on every dataset

- The measured false-alarm rate on normal test windows, with a 95% Wilson interval, next to the
  nominal `α`, for every method and every calibration rule (G1, G2, G3 and uncalibrated defaults).
- For G3, the bound `(B/η + H + 1)/K` and the realized rate for every tracking cell, per run (or
  case) and chained; on the primary (testbed) data also the rolling false-alarm rate over time.
  On RCAEval the rates are tabulated for every rule and `α` instead.
- Shortfalls (measured rate above `α` beyond its interval) are reported in the main text, not
  hidden in an appendix.

## 6. Summary of where each guarantee is claimed

| Guarantee | Assumption | Claimed on synthetic data | Claimed on real traces |
|---|---|---|---|
| G1 split conformal | exchangeable normal-window scores | yes (checked) | **no** (measured only) |
| G2 PAC threshold | i.i.d. normal-window scores | yes (checked) | **no** (measured only) |
| G3 delayed quantile tracking | none (scores clipped to `[0, B]`) | yes (checked) | **yes** (long-run average only) |
