# Mathematical investigation, final pass (2026-11-06)

The directive asked whether the project holds an original mathematical contribution, without
inventing one to raise its rating. This records what was investigated, what holds (with proofs),
what is standard or elementary, and what was not established. Everything here was done by an AI
system and checked only by tests and simulation; a person with a background in probability must
verify it before any of it is relied on (`docs/AUTHOR_CHECKLIST.md` section 3). **No new theorem
is added to the paper.**

## Result A. The day-level bound without identically distributed days (standard)

*Setting.* Days d = 1..n are independent; x_d in [0, 1] is day d's share of eligible episodes
detected early only by SIT-forecast, with mean mu_d. For a candidate mean m in (0, 1) and a fixed
bet lam = c / (1 - m), c in (0, 1), let K_n(m) = prod_d (1 - lam (x_d - m)).

*Claim.* With mbar = (1/n) sum_d mu_d, P(K_n(mbar) >= 1/alpha) <= alpha. Hence the set
{m : K_n(m) < 1/alpha} contains mbar with probability at least 1 - alpha, and its supremum is a
valid one-sided upper bound on the average of the days' means, without assuming the days share
one mean.

*Proof.* Each factor is positive: x_d - m <= 1 - m, so 1 - lam (x_d - m) >= 1 - c > 0. By
independence E K_n(mbar) = prod_d (1 - lam (mu_d - mbar)). The factors are positive with
arithmetic mean 1 - lam (1/n) sum_d (mu_d - mbar) = 1, so by the inequality of arithmetic and
geometric means their product is at most 1. Markov's inequality finishes it. QED.

*Status.* Standard (a fixed-bet product and Markov's inequality); not claimed as new.

*What it covers, and what it does not* (corrected after the final AI review pass). It bounds the
average of the observed days' own means, a day-weighted statement about days 324-366. It does not
license a statement about "a new day": that estimand is defined only if days are exchangeable,
and then the registered running bound applies anyway. The registered HP4-3 bound rejects m
whenever the running capital reaches 1/alpha, which Ville's inequality justifies only when every
day has the same mean. Without that, it can fail badly: with 70% quiet days followed by a block
of high days whose average is exactly 10 points, the running bound wrongly fell below 10 points in
100% of 4,000 replications, the final-time form in 0% (`experiments/production/day_level_checks.py`).
On the TEST days both forms give 9.6 points. So: per day, a 10-point gain is excluded for the
average of the 43 observed days without further assumption, and for a new day only if days are
exchangeable, which the TEST period's trends (episodes per day fall, missing TTFTs vary from 0 to
91% of a stream's day) call into question. The protocol's wording that the bound needs "no other
assumption" is corrected in its deviation log (D2).

*Discretization.* Each factor 1 - c (x_d - m) / (1 - m) increases with m (the derivative of
(x - m)/(1 - m) in m is (x - 1)/(1 - m)^2 <= 0), so the capital, and with it rejection, is monotone
in m. Both implementations evaluate a grid of step 0.0005, so the exact bound exceeds the reported
one by less than 0.05 points: at most 9.65 on the TEST days, still below the margin.

*A floor.* If all n shares are 0, any valid bound is at least 1 - alpha^(1/n) (6.7 points for
n = 43, alpha = 0.05): a Bernoulli(theta) day share is 0 on all n days with probability
(1 - theta)^n, which exceeds alpha for theta below that value. Elementary; it is the power
statement of `docs/PROTOCOL_P4.md`.

## Result B. A growing slow class reaches the p95 first (elementary)

*Setting.* A window's latency mixes a fast class F (share 1 - w) with a slow class G (share w)
whose support lies above F's; F is continuous with quantile function Q_F.

*Claim.* For a level p in (0, 1): if w < 1 - p the mixture's p-quantile is Q_F(p / (1 - w)), in
the fast class; if w > 1 - p it is Q_G((p - (1 - w)) / w), in the slow class. So as the slow share
grows from 0, the p95 enters the slow class at w = 0.05, the p90 at 0.10 and the p75 at 0.25, and
for w < 0.05 the spread p90 - p75 is the fast class's spread at the rescaled levels
0.9/(1 - w) and 0.75/(1 - w).

*Proof.* On F's support the mixture's distribution function is (1 - w) F(x), which reaches p
inside that support exactly when p / (1 - w) < 1; above it, the distribution function is
(1 - w) + w G(x). Solve each for p. QED.

*What it says, and its condition* (corrected after the final AI review pass). The p95 is the
first of the three quantiles to enter the slow class, at w = 0.05. Whether that is the first
*breach* depends on where the SLO lies: if the SLO is below the slow class's support, the p95
breaches at w = 0.05 while the spread's quantiles are still in the fast class; in general the
breach comes at w = 0.05 / (1 - G(SLO)), which precedes the p90's entry (w = 0.10) only if
G(SLO) < 0.5. Counterexample to the unconditional reading: F = U(0, 1), G = U(5, 6) and an SLO of
5.6 give no breach until w = 0.125, while at w = 0.10 the spread is already 4.17 against 0.15
normally, so the spread warns first. The exponential example below has overlapping supports and
so lies just outside the stated setting (the error is about 2e-22). With an exponential fast class
the p95 rises from 3.0 to 6.9 (times 2.3) between w = 0 and 0.049 while the spread rises from 0.92
to 1.37 (times 1.5). This is the complement of the manuscript's Proposition 8 (a fixed slow class
that holds the p95 can hide a stretched body). The one-year trace's exploratory crossing order,
once corrected, does not discriminate: among 198 episodes in which both statistics left their
normal ranges before onset, the spread was first in 87 and the p95 in 111 (sign test p = 0.10).
The trace has no class labels, so it could not show what kind its incidents were in any case.

*Checks.* `tests/test_growing_slow_class.py`: the formula against quantiles of 400,000-request
samples at seven slow shares, the entry shares 0.05, 0.10 and 0.25, and the exponential example.

*Status.* Elementary and almost certainly known; not in the paper. The authors may cite it in the
discussion as an interpretation if a person has checked it.

## What was attempted and not established

- **A general impossibility result** ("a calibrated detector cannot gain from the spread"): false
  in general. The manuscript's two-factor counterexample and the efficiency gains under location
  changes (24-63%) show that the spread can carry information; any such theorem would need
  conditions that the data cannot be shown to satisfy. Not pursued further.
- **A finite-sample guarantee for early recall**: the tracking guarantee is about false alarms on
  normal windows; recall depends on the alternative, and nothing distribution-free was found.
- **Sharper constants for Theorem 1**: Proposition 3 already shows that its `B/eta` term is
  attained (`docs/PROOFS_V2.md` section 5); nothing new.

## Verification status

| Item | Proof | Machine check | Human check |
|---|---|---|---|
| Result A | Above | `day_level_checks.py` (second implementation with the same arithmetic, so a weak check; coverage in seven settings, including heterogeneous day means, where the running bound fails and the final-time form holds) | Needed |
| Floor 1 - alpha^(1/n) | Above | `tests/test_day_level.py` | Needed |
| Result B | Above | `tests/test_growing_slow_class.py` | Needed |
| Existing theorems (Lemma 1, Theorem 1, Propositions 2-8) | `docs/PROOFS_V2.md` | `docs/MATH_VERIFICATION.md` | Needed, as before |
