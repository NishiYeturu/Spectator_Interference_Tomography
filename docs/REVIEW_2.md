# Adversarial review 2 (after the results)

Review 2 checks every claim in the paper against `results/` and `paper/CLAIMS.md`, the wording of
the guarantee against `docs/GUARANTEE.md`, and whether the text over- or under-states the
findings. It runs in two passes, each by a separate AI agent that had not written the paper,
with the stance of a skeptical TMLR referee who wants to reject:

- **Pass A** (2026-11-04, 07:47-08:18 MST): everything that does not depend on the testbed
  (problem, method, guarantees and proofs, related work, RCAEval and synthetic results, setup,
  protocol appendix, discussion, captions, statements). The reviewer only read files and looked up
  citations; it ran nothing, because the testbed campaign was measuring latency on the same
  machine. Its full report is reproduced at the end of this file.
- **Pass B** (after the testbed evaluation): the testbed results, the abstract, introduction,
  discussion and conclusion that depend on them, and a re-check of pass A's fixes.

Each finding has a disposition: **fixed** (where), **analysis** (answered by a new or existing
analysis, labeled as such), **limitation** (stated in the paper), or **testbed** (to be applied
when the testbed text is written; checked in pass B).

## Pass A: dispositions

The reviewer found every number in the text correctly transcribed from `numbers.tex` and its
source files, and the proof of Theorem 1 correct line by line against the code. Its findings
concern inference and wording.

| # | Sev. | Finding | Disposition |
|---|---|---|---|
| top 1, 3.1 | major | "Strongest detector at the operating point" not supported: realized FA rates differ per case, the H3 test is not significant per case, the order on Online Boutique reverses with the chained tracker | **fixed** in 07 (H3 paragraph by application and tracker variant, pre-registered vs secondary labels), H3 heading "under the same calibration", 03 ("same calibration"; realized rate reported next to every recall), `tab_summary` caption; **testbed** for the abstract |
| top 2, 4.1, 4.2 | major | RCAEval is exploratory by protocol; Appendix B overstated when deviations were decided and omitted D3 items and Addendum A | **fixed** in 01, 06 (heading "exploratory by protocol"), B (Addendum A, D3 items 7-12 with their timing, "before any detector was run on testbed data"), 08 (internal threats); **testbed** for the abstract |
| top 3, 3.2, 3.3 | major | H1 overstated on RCAEval (native thresholds target no α; per-case tracking no better than split conformal); RCAEval split/PAC/chained cells missing | **fixed**: 07 H1 paragraph rewritten (chained vs per-case, worst deviations of all rules, PAC and native ranges); new `tab_rules_rcaeval_fa`, `tab_rules_rcaeval_recall`, `tab_alpha_rcaeval_ob`, `tab_alpha_rcaeval_tt`; calibration-figure caption points to them; **testbed** for the H1 heading |
| top 4, 5.1, 3.7 | major | RCAEval cannot test the pre-tail mechanism (repeat breaches, p95 already high, lead time at the cap); event study aligned on breach onset only | **limitation** (new bullet in 08 "Not a test of the pre-tail mechanism on RCAEval"); **analysis**: injection-aligned event study with first-crossing comparison on both datasets (`experiments/event_study.py`, D3 item 12, specified before any testbed TEST result); event-study benchmark worded "pure scale slowdown", with the location-scale caveat |
| top 5, 1.1 | major | The efficiency analysis compares stand-alone SNRs; H2 needs the incremental SNR | **analysis**: `experiments/theory.py` computes the gain in effective sample size from adding the spread to the level (joint Bahadur covariance; test against a hand calculation); new table column and macros `EffGain*`; 05, A, 01 rewritten around it |
| 7.1 | major | H1-H5 and success criteria never stated | **fixed**: "Hypotheses" paragraph at the start of 06 |
| 1.2 | minor | "Proportional slowdown" misdescribes two latency models | **fixed**: "relative increase κ of the stochastic part (a proportional slowdown for the scale families)" in 05, A, `tab_efficiency` caption, 01, event-study caption |
| 1.3 | minor | How B is set | **fixed** in 04 (calibration range widened by half its width; non-finite scores) |
| 1.4 | minor | Exact quantiles vs the DDSketch described | **fixed** in 04 (results use exact quantiles; the sketch is what H5 times) |
| 1.5 | minor | Paper vs GUARANTEE.md: timeout rule, +∞ conventions, rolling plot on every dataset, PAC shortfall | **fixed**: 03 (timeout), 05 (+∞ conventions), 07 (PAC ranges), GUARANTEE §5 (rolling plot on the primary data; RCAEval tabulated) |
| 1.6 | minor | Relation to prior delayed-feedback results misdescribed; intermittent-feedback work not cited | **fixed** in 01, 02, 04, A: the interleaving arguments of prior work vs one threshold's overshoot (additive delay); `wang2025mirror` cited and contrasted (random feedback with known probability, expected miscoverage). The exact form of the prior bound was not verified from its full text, so no improvement is claimed |
| 1.7 | minor | "Informative once K reaches a few hundred" | **fixed** in 05 (below α only for K > 1,100) |
| 1.8 | nit | Non-causal "does not say" example | **fixed** in 05 and GUARANTEE (tracked noise score; chance level `ChanceRecall`) |
| 1.9 | minor | SIT-spread's quantile pair; SIT-level's own configuration | **fixed** in 04 |
| 1.10 | nit | ℓ_t > 0 only for determined windows | **fixed** in 04 |
| 1.11 | minor | Lead time capped at HΔ | **fixed** in 03; early recall defined there (7.3) |
| 2.1 | minor | BACC described imprecisely | **fixed** in 02 |
| 2.2 | minor | Missing intermittent-feedback reference | **fixed** (see 1.6) |
| 2.3 | minor | "Widely shared intuition" unsupported | **fixed** in 01 ("natural intuition") |
| 2.4 | minor | Realism overstated; random-token prompts not stated | **fixed** in 01 and 06 |
| 3.4 | minor | "Every episode" needs the rule qualifier | **fixed** in 07; **testbed** for the abstract |
| 3.5 | minor | Clopper-Pearson bound assumes independent episodes | **analysis**: bound on first episodes only (`first_discordance.csv`, macros `*DiscordFirst*`); 07 reports both |
| 3.6 | minor | Spread-alone AUROC unresolved on OB; AUROC exploratory | **fixed** in 07 |
| 3.8 | minor | "Bound held in every cell" reads as evidence | **fixed** in 07 and the `tab_h1` caption (implementation check; identical GBT seeds) |
| 3.9 | minor | Median K applied to both applications | **fixed** in 07 (per application, with the range; macros `*KMin`, `*KMax`) |
| 3.10 | minor | Holm family under-specified | **fixed** in 06 (H2 single test; H3 Holm within dataset and tracker variant); multiplicity in 08 |
| 3.11 | minor | Synthetic G1/G2 check described as using the simulator | **fixed** in 06 and 07 |
| 3.12 | minor | No chance level for early recall | **fixed**: `ChanceRecall` in 05, 07 and the summary caption; z-score compared with it |
| 3.13 | minor | Pre-specified injection measure absent from the main text | **fixed** in 07 (H2 paragraph; macros `*InjAlarmed`, `*InjPreRate`) |
| 3.14 | minor | Contribution bullets | **fixed** in 01 |
| 3.15 | nit | "Runs" vs "cases" in the abstract | **testbed** (abstract rewrite) |
| 3.16 | nit | Synthetic mean FA omitted | **fixed** in 07 |
| 4.3 | minor | D6 review was by an AI agent | **fixed** in B and the AI-use statement |
| 4.4 | minor | D1 rationale applies to the chained variant too | **fixed** in B |
| 4.5 | minor | Pre-registered details missing from the setup | **fixed** in 06 (selection and ties, warm-ups, native thresholds of SIT-spread and Page-Hinkley, D4/D5 flags, third RCAEval application, RCAEval splits by repetition); 4.5(g) also under External threats |
| 4.6 | minor | Introduction says the protocol fixed what deviations changed | **fixed** in 01 |
| 4.7 | minor | D7 summary misstated the exclusion rule; omitted its addendum | **fixed** in B |
| 4.8 | nit | D2 summary | **fixed** in B |
| 5.2 | minor | Client-side measurement threat stated wrongly | **fixed** in 08 |
| 5.3 | minor | Statistical threats paragraph | **fixed** in 08 |
| 5.4 | minor | External threat depends on testbed results | **testbed** (marked `%TB-VERIFY` in 08) |
| 5.5 | minor | Ranking depends on α and tracker; RCAEval TEST faults have TRAIN counterparts | **limitation** (new bullet and External threats in 08) |
| 6.1 | minor | `fig_tradeoff` caption and legend | **fixed** (caption; α rendered in the legend) |
| 6.2 | minor | `tab_h1` caption | **fixed** (see 3.8) |
| 6.3 | minor | `tab_summary` caption mentions intervals it does not show | **fixed** (`seed_note(intervals=False)`, matched-FA caveat, chance level) |
| 6.4 | minor | `tab_efficiency` caption | **fixed** (see 1.1, 1.2) |
| 6.5 | minor | `fig_calibration_rcaeval` has no numbers table | **fixed** (see 3.3) |
| 6.6 | nit | Event-study caption | **fixed** |
| 6.7 | nit | Dead or unreferenced items | **fixed**: unused `fig_efficiency.tex` removed; paired and injection tables referenced; `tab:summary` **testbed** |
| 6.8 | nit | Drift adjective | **fixed** (8% per hour, one wording) |
| 7.2 | minor | Notation clashes (B, δ, ε, z, U/L) | **fixed**: breach indicator β_t, slowdown κ, spread floor ε₀, features x_t, threshold bounds τ_min/τ_max |
| 7.3 | minor | Terms used before definition | **fixed** (early recall in 03; "seven baselines" in 06) |
| 7.4 | minor | AI-use statement incomplete | **fixed** (AI reviews named; protocol changes and decisions logged); the authors' review sentence stays an owner action (`docs/RELEASE_CHECKLIST.md` item 11) |
| 7.5 | nit | Broader impact overclaims | **fixed** |
| 7.6 | nit | Double-blind hygiene of the artifact | **fixed** in `docs/RELEASE_CHECKLIST.md` item 11 (phase 7) |
| 7.7 | nit | Theorem numbering differs between docs and paper | **fixed** (note in B; GUARANTEE names both) |
| 7.8 | nit | SIT expansion; "operator"; "30 and 30" | **fixed** in 01, 06, 07 |

## Pass B

Not yet run.

---

## Pass A: the reviewer's report (verbatim)

# Review 2, pass A: skeptical TMLR referee (findings only)

Scope: the TMLR build (`paper/tmlr/main.tex`, branch `phase-6/paper`), all content that does not depend on the
testbed. TB macros, `%TB-...`, `%RESULTS-PARAGRAPH`, `%DISCUSSION-FINDINGS` and the `09_conclusion` stub are not
reported. Every numeric sentence outside those markers was checked against `paper/generated/numbers.tex` and the
source CSV named in `results/summary/numbers.csv`. Nothing was executed: I only read files (plus web lookups for
citations). The "my calculation" figures in finding 5.1 were done by hand from the Bahadur covariances and should
be recomputed in `experiments/theory.py`.

Line numbers refer to the files as they are on `phase-6/paper` today.

---

## The 5 most important findings

1. **(major) The H3 headline is not supported at matched false-alarm rates** (abstract:16-18, 07_results:92-96,
   07:83 heading, 03:41-43). The sentence is "a tracked threshold on the window's own p95 was the strongest detector
   at the operating point". It fails in four ways. (a) Under the pre-registered per-case tracker the realized
   false-alarm (FA) rates are not matched: Online Boutique (OB) static 4.6% vs SIT-forecast 3.7%, CUSUM 9.6%.
   (b) The pre-registered H3 test is not significant in either application (p_Holm 1.000 for OB, 0.109 for Train
   Ticket, TT). (c) Under the chained tracker, the only variant that does match FA rates (4.9–5.0%), SIT-forecast
   beats the static detector on OB: 57.1% vs 52.4%, with 3 vs 2 discordant episodes. (d) The one significant result,
   TT chained, comes from the rule that D3.1 calls secondary. → Finding 3.1.
2. **(major) The pre-registration status of RCAEval and the deviation record are misstated**
   (abstract:10-13, B_protocol:4-7, 08:36-39). PROTOCOL §3.2 says RCAEval's "use is exploratory". Yet the abstract
   puts it inside "a pre-registered evaluation", and today every headline number comes from RCAEval. Appendix B says
   all deviations "were decided before any TEST-split result was computed". That is false for D3.8–D3.11, which were
   added after the RCAEval detector results were known. Appendix B also omits D3.5 and D3.7–D3.11 (the very analyses
   used to interpret RCAEval) and never mentions Addendum A. → Findings 4.1, 4.2.
3. **(major) H1 is overstated on RCAEval, and the cells that would show it are missing**
   (abstract:13-16, 07:19 heading, 07:32-39, 01:48-49, C_results:4).
   - The abstract compares the chained tracker with *native* thresholds "for a 5% target". Native thresholds have
     no target, and only the OB range is quoted.
   - Under the pre-registered per-case rule, tracking did no better than fixed split-conformal thresholds. Worst
     deviation over all α: 4.9 vs 5.2 pp on OB, 5.2 vs 3.6 pp on TT. At α = 5% on OB: 3.7–9.6% vs 4.9–7.9%.
   - The RCAEval split, PAC and chained cells appear in no table. The text cites `tab:rules-fa`, which is
     testbed-only. This contradicts "we report every cell".
   → Findings 3.2, 3.3.
4. **(major) RCAEval cannot test the pre-tail hypothesis as the paper frames it, and the paper does not say so.**
   - Most eligible episodes are repeat breaches during a fault that stays on: only 25 of 56 are the first in their
     case.
   - Seven windows before onset, the median OB episode's p95 is already 4.4× its normal level; at −4 it is 6.2×.
   - Lead time is capped at HΔ = 60 s by definition, and the median sits at the cap for 9 of 10 detectors on OB.
   - The event study is aligned on breach onset, not on the logged injection time.

   → Findings 5.1, 3.7.
5. **(major) The efficiency argument does not address H2** (abstract:18-20, 05:61-84, 01:63-65).
   - Eq. (snr) and Table `tab:efficiency` compare the spread and the level as stand-alone statistics. That bears on
     SIT-spread vs static. H2 asks whether the spread adds anything to a model that already has the level.
   - Under the same Bahadur model, adding the spread to the level raises the effective sample size by only 0.05–3.7%
     (my calculation). That quantity is what would "explain" the H2 null; the stand-alone ratio does not.
   - "Proportional slowdown" also misdescribes two of the five models. Under those models, the event study's
     benchmark ("about half, as a proportional slowdown predicts") is wrong.

   → Findings 1.1 (efficiency), 3.7.

---

## 1. Problem statement, method, guarantees, proofs (vs `docs/GUARANTEE.md`)

**Checked and correct.** I went through the Theorem 1 proof (A_proofs:24-52) line by line against the code
(`src/sit/detector.py:74-93`, `src/sit/calibrate.py:166-226`, `src/sit/labels.py`) and found no error. Timing: at
the end of window t the detector decides A_t with τ_t, then applies the update of u = t−H. The updates applied
between deciding u and applying u's own update are those of u−H…u, which is H+1 of them, so the overshoot bound
B + η(1−α)(H+1) is right, and so is the lower bound. Telescoping works because updates are applied in decision
order. The bound (B/η+H+1)/K = 55/K at η = 0.02B, H = 4 is right. The episode merge rule (gap < H), eligibility
(o−H…o−1 determined and clean) and the label delay all match `labels.py`. The G1 and G2 proofs are correct. The
efficiency formulas in eq. (snr) are correct, and I reproduced all five rows of `results/theory/efficiency.csv`.

### 1.1 (major) The efficiency analysis compares stand-alone SNRs; H2 needs the incremental SNR
- **Location:** 05_guarantees:61-84; abstract:18-20; 01_intro:63-65; `tab_efficiency.tex` caption.
- **Problem:** "In all \res{EffNumModels} models the p95 level has the higher signal-to-noise ratio ... So the
  pre-tail hypothesis can only pay off if contention changes the *shape* ...", and in the abstract, "A
  Bahadur-representation argument explains why". The comparison shows that the spread alone is a worse statistic
  than the level alone (SIT-spread vs static). H2 tests SIT-forecast vs SIT-level, which is whether the spread adds
  information to a model that already sees the level. A statistic with a lower SNR can still add information when
  combined with a correlated one.
- **Evidence:** My calculation uses the same Bahadur joint covariances, Cov(q̂_{p1}, q̂_{p2}) =
  p1(1−p2)/(f1 f2). For each model it gives the best linear combination of p95 and spread, expressed as the ratio
  of combined SNR² to level-only SNR²:

  | Model | Gain in effective sample size |
  |---|---|
  | Normal (scale about the mean) | +1.2% |
  | Shifted exponential | +0.05% |
  | Gamma(2) | +1.5% |
  | Log-normal σ=0.5 | +3.7% (the spread enters with a negative, noise-cancelling weight) |
  | Log-normal σ=1 | +0.5% |

  The conclusion survives and gets stronger, but the argument as written is not the one that answers H2.
- **Fix:**
  - Add a column "SNR of level+spread (optimal linear combination) / SNR of level" to `tab:efficiency`, computed in
    `experiments/theory.py`.
  - Rewrite 05:78-81 as: "In all five models the p95 level has the higher signal-to-noise ratio, by a factor of 1.5
    to 2.5, and adding the spread to the level gains at most a few percent in effective sample size (Table ...).
    Under a change of scale, then, the spread carries almost no information the level lacks."
  - In the abstract, replace "explains why" with "is consistent with this: ... and adding the spread to the p95 gains
    at most a few percent".

### 1.2 (minor) "Proportional slowdown" does not describe the model of §5.1 for two of the five latency models
- **Location:** abstract:19 ("under proportional slowdowns"); 01:64 ("for proportional slowdowns in common latency
  models"); 05:64-66 ("contention multiplies the stochastic part by 1+δ"); `tab_efficiency` caption ("per unit
  proportional slowdown"); 07:77 and fig_event_study:8 (see 3.7).
- **Problem and evidence:** "Normal (scale about the mean)" and "Shifted exponential (queueing delay)"
  (`results/theory/efficiency.csv`) keep the location fixed and scale only σZ. That is not a proportional slowdown
  of latency. Only the Gamma and log-normal rows are pure scale families. The 1.5–2.5 range holds for both
  readings, so the numbers stand; the wording does not.
- **Fix:** Say "a relative increase δ of the stochastic part (a proportional slowdown for the scale families)", and
  use the same phrase in the abstract, introduction and caption.

### 1.3 (minor) How B is set is not described
- **Location:** 04_method:58-59.
- **Problem:** "Scores are clipped to $[0, B]$ (a fixed range from calibration data)."
- **Evidence:** In `calibrate.py:198-207`, [lo, hi] = [min − 0.5·span, max + 0.5·span] of the CAL-B normal scores
  (PROTOCOL §4, "margin 0.5"), so B = 2 × span and η = 0.02B depends on it. τ₁ is the split-conformal threshold
  clipped to [lo, hi]. NaN maps to lo and +∞ to hi (D6.11).
- **Fix:** "Scores are clipped to [lo, hi], the range of the CAL-B normal-window scores widened by half its width on
  each side; we write B = hi − lo (equivalently, shift scores to [0, B]). The initial threshold is the
  split-conformal threshold clipped to this range; non-finite scores map to the ends of the range."

### 1.4 (minor) The evaluation uses exact quantiles; the described implementation uses a DDSketch with another convention
- **Location:** 04_method:80-82; 03:8; 04:17.
- **Problem:** The paper says "The window quantiles come from a DDSketch ... ε = 1%", and "$\ell_t > 0$ exactly when
  window $t$ is in breach".
- **Evidence:** `experiments/data.py:72,181` call `windows_from_requests` with the default `method="exact"`
  (`windows.py:117,157`: NumPy linear, type 7). `sketch.py:13-14` uses the lower empirical quantile ⌊q(n−1)⌋ with 1%
  relative error. A deployed detector therefore derives its normal labels from sketch quantiles, and these can
  disagree with the evaluation labels near T.
- **Fix:** Add to §4.4: "All reported results use exact per-window quantiles (linear interpolation); the sketch path
  is what the overhead measurement (H5) times. A deployment that uses the sketch derives its labels from sketch
  quantiles, and Theorem 1 then holds for those labels."

### 1.5 (minor) The paper differs from `docs/GUARANTEE.md`, which says "this file wins"
- **Location:** 03:6-8; 05:9-12 (Prop. 1); 05:15-20 (Prop. 2); A_proofs:5.
- **Problems and evidence:**
  - (a) The window definition omits the timeout rule. GUARANTEE §1 says "or at the client timeout for requests that
    never produced one", and PROTOCOL §2 places timeouts at send + 120 s with TTFT = 120 s. It also omits "type 7".
  - (b) Prop. 1 omits "τ = +∞ if k > n". The proof assumes "k ≤ n" without saying so; for α = 0.05 that requires
    n ≥ 19.
  - (c) Prop. 2 omits "τ = +∞ if no such k ≤ n exists". k* exists only for n ≥ 45 at α = 0.05, δ = 0.1.
  - (d) GUARANTEE §5 promises "on every dataset" a rolling FA plot and main-text reporting of shortfalls. RCAEval
    has no rolling plot. The PAC shortfall on OB (up to 7.2%, `RCOBPACFAMax`; Wilson about [6.2, 8.3] on 2,322
    windows) is never mentioned: the main text reports PAC only on synthetic data (07:130-131).
- **Fix:**
  - Add the timeout clause to §3 and the "+∞" conventions to both propositions.
  - Add one sentence on PAC to 07:35-39, e.g. "PAC thresholds realized 4.0–7.2% (OB) and 1.0–4.7% (TT)".
  - Either add an RCAEval rolling-FA panel or amend GUARANTEE §5.

### 1.6 (minor) The proof's relation to prior work is misdescribed and undersold
- **Location:** A_proofs:54-60; 04_method:70-73.
- **Problem:** The paper says "the counting argument above is a direct adaptation" and "\cref{thm:track} adapts that
  argument".
- **Evidence:** El Halabi & Brandt (arXiv 2609.07251, checked) prove |(1/T)Σ err_t − α| ≤ (1/(γT))
  Σ_{θ=1}^{τ} max{α₁^(θ), 1−α₁^(θ)} + τ/T. They get this by splitting the stream into τ interleaved ACI sequences,
  which gives at most τ(1/γ+1)/T, multiplicative in the delay. The counting argument here bounds the overshoot of
  one threshold and gives (B/η + H + 1)/K, additive in H. At B/η = 50 and H = 4 that is about 55/K vs about 204/K.
  Separately, intermittent or label-selected feedback with deterministic long-term coverage is in
  `wang2025mirror` (arXiv 2503.10345). That entry is in `references.bib` but is not cited.
- **Fix:** Replace A_proofs:58-60 with: "Delayed feedback for adaptive conformal inference was treated by
  \citet{szabadvary2024multistep} and \citet{elhalabi2026delayedaci} by splitting the stream into H interleaved
  sequences, which yields a bound of order H·(B/η)/K. The counting argument above instead bounds the overshoot of a
  single threshold, so the delay enters additively; updates restricted to label-selected windows are in the spirit
  of intermittent-feedback online conformal prediction \citep{wang2025mirror}." Make the same change in 04:70-73
  and 02:51. If an additive delayed bound already exists in the literature, cite it; if not, this is a small
  improvement the paper can claim.

### 1.7 (minor) "Informative only once K reaches a few hundred" understates
- **Location:** 05:57-59.
- **Evidence:** 55/K < α = 0.05 requires K > 1,100 normal windows, about 4.6 h of 15-s windows. At K = 300 the bound
  is 0.18, which only guarantees FA ≤ 23% for α = 5%.
- **Fix:** "... is 55/K: it constrains the rate once K is in the hundreds, and falls below α = 5% only for K > 1,100
  normal windows (about 4.6 hours)."

### 1.8 (nit) The "does not say" example is non-causal and not deterministic
- **Location:** 05:54-55.
- **Problem:** "alarming on every non-normal window, and at random with probability α on normal ones, would also
  satisfy it". This rule needs future labels, and random alarms meet the bound only with high probability.
- **Fix:** Use the causal example: "a score of pure noise, tracked by rule (eq:track), satisfies the same bound and
  warns early in only about 1−(1−α)^H ≈ 19% of episodes at α = 5%." The same number gives a useful chance level for
  the tables (finding 3.12).

### 1.9 (minor) SIT-spread's definition hides its second quantile pair; SIT-level's configuration is its own
- **Location:** 04:46, 04:43-44, 08:23.
- **Problems:**
  - "SIT-spread ... The EWMA of $r_t$ alone" is defined with (p_lo, p_hi) = (0.75, 0.90). But the pre-registered
    grid includes (0.50, 0.90) (PROTOCOL §4, `registry.py:96`), and on TT the selected configuration is p_lo = 0.5
    (`results/rcaeval/meta.json`). The TT "pre-tail only" score is therefore p90−p50. This is the unexplained
    "two quantile pairs" in 08:23.
  - "SIT-level ... The same model without spread features": each model has its own CAL-A selection. On TT the ridge
    penalty is 100 for SIT-forecast and 10 for SIT-level.
- **Fix:**
  - "SIT-spread: the EWMA of r_t, with the quantile pair (0.75, 0.90) or (0.50, 0.90) chosen on CAL-A (Train Ticket
    selected p90−p50)."
  - "SIT-level: the same model without spread features, with its own hyperparameters selected on CAL-A."

### 1.10 (nit) "ℓ_t > 0 exactly when window t is in breach" holds only for determined windows
- **Location:** 04:17.
- **Evidence:** Undetermined windows carry the previous value forward (04:27-28).
- **Fix:** "so for a determined window ℓ_t > 0 exactly when it is in breach".

### 1.11 (minor) Lead time is capped at HΔ = 60 s, but §3 never says so
- **Location:** 03:29-30.
- **Evidence:** a ∈ {o−H, …, o−1}, so Δ(o−a) ≤ 60 s. Most medians in `tab_rcaeval_ob/tt` are exactly 60 (60–60).
- **Fix:** Add "so lead time is at most HΔ = 60 s; detectors that warn earlier than one minute get no extra credit."

---

## 2. Related work and novelty (vs `docs/NOVELTY.md`)

### Citations spot-checked (9 of the most load-bearing)
All of these exist and say what the paper says, with the two exceptions noted in 2.1 and 2.2.

| Key | Result |
|---|---|
| `du2026latencyprism` (arXiv 2601.09258) | GBDT latency model plus a residual control chart with UCL = min(μ + 3σ, θmax). FPR is measured, not controlled. No breach forecasting. OK. |
| `cheng2026cotail` (arXiv 2609.05425) | Named CoTail; per-stage P95/P99 "tail amplification"; an offline diagnostic. OK. |
| `darzi2025predictable` (arXiv 2508.20274) | "The policy is triggered when a tenant's p99 latency exceeds a threshold" (Y = 3 windows). No forecasting. OK. |
| `qiu2020firm` | "congestion intensity", the p99/p50 ratio, is a feature of an SVM that localizes culprit instances. Operating point chosen empirically. OK. |
| `yu2026tracingslo` | §6.1: "Calibration and uncertainty quantification represent another under-addressed dimension." OK. |
| `martinez2026adaptivecad` (ICLR 2026) | W1-ACAS, adaptive conformal anomaly detection for signal monitoring. OK. |
| `elhalabi2026delayedaci` | Exists; delayed ACI with a phase (interleaving) argument. OK, but see 1.6. |
| `liu2026bacc` | Imprecise; see 2.1. |
| `wang2025mirror` | Relevant and in the bib but not cited; see 1.6. |

No overclaim found in "None of these forecasts a breach ahead of time with a controlled false-alarm rate"
(02:40-41). The novelty framing matches NOVELTY.md: G3 is called an adaptation, not new theory.

### 2.1 (minor) BACC is described imprecisely
- **Location:** 02:55-56.
- **Problem:** "BACC uses adaptive conformal inference to calibrate load forecasts for SLO-driven autoscaling".
- **Evidence:** The abstract of arXiv 2606.20575 says it "combines online conformal calibration of workload
  forecasts with observed SLO outcomes". The forecasts are calibrated with split-conformal quantiles, and an
  ACI-form update adjusts a risk tolerance using SLO-pacing error "rather than coverage feedback".
- **Fix:** "BACC calibrates workload forecasts conformally and adapts its risk tolerance with an ACI-style update
  driven by SLO outcomes \citep{liu2026bacc}; it controls capacity, not alarms."

### 2.2 (minor) Missing prior work for label-selected updates
`wang2025mirror` should be cited in 02:49-51 and A_proofs:58-60; see 1.6.

### 2.3 (minor) "A widely shared intuition" has no systems evidence
- **Location:** 01:13; also abstract:4 ("A common intuition").
- **Evidence:** The only support cited is `scheffer2009early` (critical transitions in ecology and climate).
- **Fix:** "A natural intuition", or cite practitioner sources. FIRM's p99/p50 feature (02:23-25) is the nearest
  systems precedent for using distribution shape.

### 2.4 (minor) The introduction overstates realism
- **Location:** 01:20-21.
- **Problem:** "real serving traffic, realistic interference".
- **Evidence:** Interference is a seeded stress generator (08:15-18, "Not real tenants"). Prompts are seeded random
  token ids, end-of-sequence is ignored, and lengths are divided by 32 (PROTOCOL §3.1, DATA.md §1). The paper never
  says that prompts are random tokens or that EOS is ignored.
- **Fix:** In 01:20-21: "replayed production arrivals on a real inference server, scheduled contention of two
  kinds, and a false-alarm rate fixed in advance". In 06:17-18 add: "prompts are seeded random token ids and
  generation ignores end-of-sequence, so each request produces exactly its scaled trace output length."

---

## 3. RCAEval and synthetic results, abstract and introduction

**Checked and correct.** Every macro-backed number in 07 (outside the TB markers), the abstract and the
introduction matches `numbers.tex` and its source CSV. That covers recalls, FA ranges, the McNemar counts and
p-values (e.g. 0.015625 × 7 = 0.109 and 0.00195 × 8 = 0.016 under Holm with 8 members), the AUROC differences and
intervals, the event-study ratios and counts, the forecaster weights (46.7%, 0.93, 1.3%, 0.66), first-episode
recall, the synthetic results, and the 0/56 two-sided Clopper–Pearson bound (1 − 0.025^{1/56} = 6.4%). The issues
below are about wording and inference, not about transcription.

### 3.1 (major) "Strongest detector at the operating point" and "matched false-alarm rates"
- **Location:** abstract:16-18; 07_results:92-96, 07:115-116 ("at that operating point the window's own p95 was the
  better warning"); 07:83 heading "Classical detectors at matched false-alarm rates (H3)"; 01:60-62; 03:41-43.
- **Problem:** The text says "a tracked threshold on the window's own p95 was the strongest detector at the operating
  point", and "On RCAEval the simplest detector was the strongest at the operating point".
- **Evidence** (`results/summary/pooled.csv`, `paired.csv`, α = 0.05):
  - **OB, per-case tracker (pre-registered):** static 66.7% (14/21) at FA 4.6% vs SIT-forecast 52.4% (11/21) at FA
    3.7%. Discordant 3 vs 0, McNemar p = 0.25, p_Holm = 1.000. The other realized FA rates range from 3.7% to 9.6%
    (CUSUM), so they are not matched.
  - **OB, chained tracker (FA matched at 4.9–5.0%):** SIT-forecast 57.1% (12/21) vs static 52.4% (11/21),
    discordant 3 vs 2. SIT-forecast has the highest recall of all ten detectors (`RCOBSITForecastChainRecall`).
    `fig_tradeoff_chain` (appendix) shows this, while the main-text `fig_tradeoff` shows only the per-case view.
  - **TT, per-case tracker:** static 57.1% vs 37.1%, 7 vs 0, p = 0.016, p_Holm = 0.109, not significant.
  - **TT, chained tracker:** 60.0% vs 31.4%, 10 vs 0, p_Holm = 0.016. D3.1 makes chained the *secondary* rule for
    H2 and H3.
  - **First eligible episode only:** TT static 3/15 vs SIT-forecast 2/15. Most of the TT advantage comes from repeat
    episodes.
  - **Robustness across α:** On OB chained, the detector with the highest early recall changes with α. It is CUSUM
    at α = 1% (28.6%) and 2.5% (52.4%), SIT-forecast at 5% (57.1%) and static at 10% (76.2%); at 20%, static,
    SIT-level and CUSUM tie at 85.7%.
- **Fix:**
  - **Abstract:** "... and on one of the two benchmark applications a tracked threshold on the window's own p95
    detected more breaches early than every other detector (60.0% against 31.4% for SIT-forecast; significant after
    Holm correction only in the secondary, chained analysis)."
  - **07:92-96:** "On Train Ticket the simplest detector warned most often. A static threshold on the window's own
    p95, tracked like every other score, warned early in 57.1% of the episodes (chained: 60.0%), against 37.1%
    (31.4%) for SIT-forecast. On Online Boutique the order depends on the tracker. Per case, where the realized
    false-alarm rates differ (4.6% and 3.7%), the static detector warned in 66.7% against 52.4%. Chained, where both
    are at 5.0% and 4.9%, SIT-forecast warned in 57.1% against 52.4%."
  - Label the McNemar results "(pre-registered rule)" and "(secondary rule, D3)".
  - Rename the H3 heading "Classical detectors under the same calibration (H3)".
  - In 03:41-43 replace "at matched false-alarm rates ... so differences in recall and lead time come from the scores
    themselves" with "under matched calibration (the same rule and target α); realized rates are equal only once the
    tracker has seen enough normal windows (Theorem 1), so we report the realized rate next to every recall."

### 3.2 (major) H1 claims on RCAEval are overstated
- **Location:** abstract:13-16; 07:19 heading "Tracking controls the false-alarm rate; fixed thresholds do not
  (H1)"; 07:32-39.
- **Problem:** The abstract says "the tracker, carried across a benchmark application's test cases, held each of ten
  detectors within 0.2 and 0.4 percentage points of its target, where default thresholds realized 0.1–9.4% false
  alarms for a 5% target."
- **Evidence:**
  - Native thresholds (z > 3, 80% of the SLO, and so on) target no α.
  - 0.1–9.4% is OB only; TT is 0.0–6.4% (`RCTTNativeFAMin/Max`).
  - The fair comparison is the split-conformal thresholds calibrated for 5%: 4.9–7.9% and 1.4–6.7%.
  - The chained tracker is deviation D1, but the abstract presents it as part of the pre-registered evaluation.
  - Under the pre-registered per-case tracker, worst deviation over all five α: tracking 4.9 pp (OB) and 5.2 pp
    (TT), against split 5.2 and 3.6, and PAC 5.2 and 4.0 (`RC*TrackMaxDevAll`, `RC*SplitMaxDevAll`,
    `RC*PACMaxDevAll`). At α = 5% on OB: per-case track 3.7–9.6% vs split 4.9–7.9%. On RCAEval, "fixed thresholds
    do not [control]" is true only relative to the chained variant.
- **Fix:**
  - **Abstract:** "...the tracker, carried across a benchmark application's test cases (a variant fixed before any
    test result), held each of ten detectors within 0.2 (Online Boutique) and 0.4 (Train Ticket) percentage points
    of its target at every α, where split-conformal thresholds calibrated for 5% realized 4.9–7.9% and 1.4–6.7%."
  - **07 after line 35:** "Restarted at every case, as pre-registered, the tracker did no better than the fixed
    split-conformal threshold: worst deviations of 4.9 and 5.2 points against 5.2 and 3.6."
  - Revisit the H1 heading once the testbed results are in, e.g. "Chained tracking controls the false-alarm rate;
    fixed and per-run thresholds do not".

### 3.3 (major) The RCAEval split, PAC and chained cells are not in the paper; a cross-reference points to the wrong table
- **Location:** 07:39 "(\cref{tab:rules-fa})"; 01:48-49 "we report every cell of the evaluation"; C_results:4 "This
  appendix reports every remaining cell of the evaluation."
- **Evidence:**
  - `make_tables.py:962-966` builds `tab_rules_fa` from `["testbed-conv", "testbed-shift"]` only.
  - `tab_rcaeval_ob/tt` show native and per-case track only.
  - `fig_calibration_rcaeval` inherits "Numbers: \cref{tab:alpha-testbed}" (testbed-only).
  - The RCAEval split, PAC and chained FA and recall values at the five α exist only in
    `results/summary/pooled.csv`. Among them is the OB reversal from 3.1.
- **Fix:** Add, for each RCAEval application, split, PAC and chained (FA, recall) columns at α = 5% to
  `tab_rcaeval_ob/tt` (or a `tab_rules_rcaeval`), plus an α-sweep table like `tab_alpha_testbed`. Point 07:39 and
  the calibration-figure caption to them.

### 3.4 (minor) H2 "every episode" needs the rule qualifier
- **Location:** abstract:16-17 ("made the same decision ... on every eligible benchmark episode"); 07:66-67 ("yet
  its decisions match the level-only model's on every episode").
- **Evidence:** True only under the per-case tracker at α = 5%. With the chained tracker the models split 1–0 on OB
  and 0–1 on TT (`RCOBChainVsSITLevelOnlyRef` = 1, `RCTTChainVsSITLevelOnlyOther` = 1). The 07:49-51 text has the
  qualifier; the abstract and 07:66-67 do not.
- **Fix:** Abstract: "under the pre-registered tracker, ... on all 56 eligible benchmark episodes (54 of 56 with the
  chained tracker)". At 07:66-67: "under per-case tracking".

### 3.5 (minor) The Clopper–Pearson bound assumes independent episodes, which the paper itself rules out later
- **Location:** 07:54-57.
- **Problem:** "the share of episodes on which the spread changes the decision is at most 6.4% (Clopper--Pearson 95%
  upper bound; exploratory)".
- **Evidence:** 07:103-106 notes that only 25 of the 56 episodes are first in their case. With 25 independent units
  (0 discordant), the two-sided 95% upper bound is 1 − 0.025^{1/25} = 13.7%.
- **Fix:** "...the two-sided 95% Clopper–Pearson upper bound on the share of discordant episodes is 6.4% if episodes
  are independent, and 13.7% if only each case's first episode is counted (exploratory)."

### 3.6 (minor) "The spread on its own is a weaker score" is not resolved on OB; AUROC is not labeled exploratory in the text
- **Location:** 07:61-63, 07:57-61, 07:110-112.
- **Evidence:** OB SIT-forecast − SIT-spread AUROC difference +0.028 [−0.000, +0.074] (`auroc.csv` diff_lo =
  −0.00034). TT +0.124 [+0.035, +0.194]. D3.7 calls the AUROC analysis exploratory; only the table caption says so.
- **Fix:** "On Train Ticket the spread alone is clearly the weaker score (AUROC 0.744 against 0.869); on Online
  Boutique the difference (+0.028 [−0.000, +0.074]) is not resolved." Add "(exploratory)" at 07:57 and 07:112.

### 3.7 (minor) The event study's benchmark and alignment
- **Location:** 07:76-78; fig_event_study.tex:8-9.
- **Problem:** "about half, as a proportional slowdown predicts, rather than the large majority the pre-tail
  hypothesis needs"; caption: "Under a proportional slowdown the spread and the p95 rise together".
- **Evidence:**
  - Under a *pure scale* change both log-ratios rise by log(1+δ), so noise splits them about 50/50.
  - Under the location–scale models the paper itself uses in §5.1, the spread's log-ratio rises by log(1+δ) while
    the p95's rises by log((μ+σ(1+δ)z95)/(μ+σz95)) < log(1+δ). Examples are "Normal (scale about the mean)" and
    "Shifted exponential", where scaling σZ leaves μ alone. Under those models the spread "rises more" in nearly
    every episode without any pre-tail effect. So "spread rose more than p95" does not separate the hypotheses
    unless latency is a pure scale family.
  - The comparison at −1 also says nothing about precedence.
- **Fix:**
  - Say "as a pure scale (proportional) slowdown predicts", or replace the statistic with a timing comparison: the
    first window in which each statistic exceeds, say, 1.5× its normal level.
  - For RCAEval, add an injection-aligned version (the logged injection times are in `results/rcaeval/meta.json`);
    see 5.1.

### 3.8 (minor) "The bound held in 95/95 ... and 2850/2850 cells" reads as evidence
- **Location:** 07:30-32; `tab_h1` caption.
- **Evidence:** The bound is deterministic, so it cannot fail without a bug. The 95 cells are 19 detector–seed pairs
  × 5 α, and the ten GBT seeds give identical models (D6.6), so there are only 50 distinct cells.
- **Fix:** "As it must, the bound held in every cell (95 per application: 19 detector–seed pairs × 5 α, of which
  the ten GBT seeds are identical); this checks the implementation, not the data."

### 3.9 (minor) "About 87 normal windows" is OB's median and is applied to both applications; the α of the ranges is implicit
- **Location:** 07:32-35.
- **Evidence:** `RCOBTrackK` = 87 and `RCTTTrackK` = 82 are medians over cases (`make_tables.py:1263`). Per-case K
  ranges from 40 to 88, with means of 77 and 74.
- **Fix:** "...sees a median of 87 (Online Boutique) and 82 (Train Ticket) normal windows, between 40 and 88, before
  each restart, ... and at α = 5% realized rates ranged from ...".

### 3.10 (minor) The Holm family and multiplicity are under-specified
- **Location:** 06:80-83; 07:98-99.
- **Problem:** "correcting the eight comparisons with SIT-forecast for multiplicity".
- **Evidence:** There are nine comparisons with SIT-forecast. The Holm family is the eight H3 comparisons (all except
  SIT-level, which is the single H2 test), corrected separately per application and per tracker variant
  (`paired.csv`, column `family`). Across 2 applications × 2 variants there are 32 H3 tests; Bonferroni over all
  32 would put the one significant p (0.00195) at 0.0625.
- **Fix:** In 06: "The pre-registered H2 test (SIT-forecast against SIT-level) is a single test; the eight H3
  comparisons (SIT-forecast against each other detector) are Holm-corrected within each dataset and tracker
  variant." Mention cross-dataset and cross-variant multiplicity in the Statistical threats (5.3).

### 3.11 (minor) The synthetic check is described as using the queueing simulator for G1/G2; "strong" vs "slow" drift
- **Location:** 06:49-52; `tab_synthetic` caption.
- **Problem:** "A labeled synthetic queueing simulator checks the guarantees where their assumptions hold
  (exchangeable scores) and where they are violated on purpose (strong drift)."
- **Evidence:** `experiments/run_synthetic.py:36-64` (S1) draws i.i.d. Student-t(3) scores directly, with no
  simulator and no detector. Only S2 uses the queueing simulator (drift 8%/h, 64–79% of windows in breach). The table
  caption calls the S2 drift "slow".
- **Fix:** "G1 and G2 are checked on i.i.d. Student-t scores (exchangeable by construction), and G3 on a synthetic
  queueing simulator whose service time drifts upward by 8% per hour." Use one adjective for the drift throughout.

### 3.12 (minor) No chance level for early recall
- **Location:** `tab_summary`, `tab_rcaeval_ob/tt`, 07:92-116.
- **Evidence:** A tracked noise score alarms on about α of windows, so it warns early in about 1−(1−α)^4 ≈ 18.5% of
  episodes at α = 5%. The rolling z-score scores 8.6% on TT (and has AUROC 0.43/0.45), below chance, yet it is
  presented as a baseline without comment.
- **Fix:** Add "chance (random score): ≈ 19%" to the summary table caption, and note that the z-score is at or below
  chance.

### 3.13 (minor) The pre-specified injection-based measure is absent from the main text
- **Location:** 07 (nowhere); `tab_rcaeval_injection` appears only in the appendix and is never referenced.
- **Evidence:**
  - Addendum A pre-specifies the measure, and PROTOCOL §5 says "Negative and null results go in the main text".
  - Static alarmed after injection in 25/30 (OB) and 28/30 (TT) cases, vs SIT-forecast 16/30 and 20/30.
  - SIT-spread alarmed in 20/30 and 27/30, with 0.0% and 1.8% pre-injection alarm rates. That bears on whether the
    spread carries fault signal that the breach-based metric misses.
- **Fix:** Add one or two sentences to 07 (H2 or H3) that cite `tab:rcaeval-injection`.

### 3.14 (minor) Contribution bullets
- **Location:** 01:57-59 and 01:60-62.
- **Problems:**
  - "a calibration layer that gives any score a false-alarm guarantee holding for every data sequence" drops
    "long-run" (cf. REVIEW_1 #2).
  - "A pre-registered test of the pre-tail hypothesis against nine detectors at matched false-alarm rates" conflates
    H2 (one ablation) with H3 (eight comparisons, no pre-committed direction), and "matched false-alarm rates" (3.1).
- **Fix:**
  - "... a *long-run* false-alarm guarantee that holds for every data sequence".
  - "A pre-registered ablation test of the pre-tail hypothesis, and a comparison with eight further detectors under
    the same calibration, ...".

### 3.15 (nit) The abstract's benchmark size uses "runs"
- **Location:** abstract:12-13.
- **Problem:** "(\res{RCOBCases} + \res{RCTTCases} runs)". Elsewhere these are "cases", and the comparisons use the
  30 + 30 TEST cases.
- **Fix:** "(two applications, 90 fault-injection cases each, 30 held out for testing)".

### 3.16 (nit) Per-stream synthetic numbers cite the hourly figure; the split's mean FA is omitted
- **Location:** 07:132-136.
- **Evidence:** The per-stream values are in `tab:synthetic` (right half), while `fig:synthetic` shows hourly rates.
  The split threshold's mean FA over the five streams is 5.1% (`SynDriftSplitFA`); its problem is spread across
  streams, not bias.
- **Fix:** Cite `\cref{tab:synthetic,fig:synthetic}`, and add "(mean 5.1%)" after the split range.

---

## 4. Setup (06) and protocol appendix (B) against PROTOCOL.md and DEVIATIONS.md

### 4.1 (major) RCAEval is exploratory by the protocol's own text
- **Location:** abstract:10-13; 06:40-47; 07:96-103 (Holm-corrected McNemar tests presented as confirmatory).
- **Problem:** The abstract opens "In a pre-registered evaluation on an open LLM-serving testbed ... and on a public
  microservice fault benchmark". The setup says "fixed in a protocol addendum before any detector was run on these
  data" and never uses the word "exploratory".
- **Evidence:** PROTOCOL §3.2: "Its use is exploratory: the exact windowing and SLO rule for it are fixed in a dated
  addendum ... **before** any detector is run on it." Addendum A is dated 2026-11-04, after the freeze. Until the
  testbed runs, every number in the abstract is RCAEval.
- **Fix:**
  - **Abstract:** "In a pre-registered evaluation on an open LLM-serving testbed (...), and an exploratory one, with
    its analysis fixed before any detector was run, on a public microservice fault benchmark (...)".
  - **06:40:** "Public microservice fault benchmark (secondary, exploratory by protocol)."
  - **07:** present RCAEval p-values as exploratory.

### 4.2 (major) The deviation record in Appendix B and the Threats section is inaccurate and incomplete
- **Location:** B_protocol:4-7; B_protocol:20-24 (D3 summary); 08:36-39.
- **Problem:** Appendix B says "all were decided before any TEST-split result was computed, and before any detector
  was run on campaign data". The Threats section says "every TEST run was evaluated once by a script written before
  the evaluation. Seven departures from the protocol were decided after it was frozen and before any detector ran on
  campaign data".
- **Evidence** (DEVIATIONS.md):
  - D3.8 extended the event study to RCAEval "at about 04:40 MST, after the RCAEval detector results were known".
  - D3.9 (forecaster weights, 04:50), D3.10 (first-episode recall, 05:00) and D3.11 (discordance bound, 05:00) were
    all added after the RCAEval results.
  - The appendix's D3 summary lists only D3.1–3.4 and 3.6. It omits D3.5 (injection measure), D3.7 (AUROC,
    exploratory), D3.8, D3.9, D3.10 and D3.11, which are exactly the analyses 07 uses to interpret RCAEval.
  - Addendum A (the RCAEval windowing, SLO rule and splits) appears nowhere in Appendix B.
- **Fix:**
  - **B_protocol:6-7:** "...all were decided before any testbed TEST result was computed. Four exploratory analyses
    (D3.8–D3.11: the event study on RCAEval, the forecaster weights, first-episode recall and the discordance bound)
    were added after the RCAEval results were known and are labeled exploratory wherever they appear."
  - Expand D3 in the appendix to list items 5 and 7–11 with their times. Add an "Addendum A" item: RCAEval cases,
    latency definition, 60-s warm-up, SLO rule and splits by repetition, fixed on 2026-11-04 before any detector was
    run on RCAEval.
  - **08:36-39:** "...every testbed TEST run was evaluated once by a script written before the evaluation; on RCAEval,
    four exploratory analyses were written after its primary results (Appendix B)."

### 4.3 (minor) D6 does not say the "independent review" was by an AI agent, or what it covered
- **Location:** B_protocol:36-41.
- **Problem:** "An independent review of the analysis code, by a reviewer that had not written it, found no leakage
  and no error in labels, metrics, the tracker or the tests".
- **Evidence:** CODE_REVIEW.md: "Reviewer: a separate AI agent that had not written the code", 02:10–02:25 MST. That
  was before any RCAEval result, and before `event_study.py` (the RCAEval extension), `forecast_weights.py`, the
  first-episode analysis and the discordance code existed.
- **Fix:** "An independent review of the analysis code by a separate AI agent that had not written it
  (docs/CODE_REVIEW.md; before any result, and before the exploratory analyses D3.8–D3.11 were written) found ...".

### 4.4 (minor) D1's rationale applies equally to the chained variant
- **Location:** B_protocol:10-13.
- **Problem:** "so per-run evaluation of hypothesis H1 could not fail and would be uninformative".
- **Evidence:** The bound is a deterministic theorem, so the chained check cannot fail either, absent bugs. Per run,
  55/K with K ≈ 50–70 is 0.79–1.1. DEVIATIONS D1's "exceeds 1" is true only for K < 55.
- **Fix:** "Per run, the bound (0.8–1.1 for 50–70 normal windows) is vacuous, so the pre-registered H1 criterion
  carries no information. Chaining makes K large enough for the bound to constrain the rate (2.4 points at
  K = 2,322 on RCAEval). As a theorem the bound cannot fail in either form; what is informative is how close the
  realized rate comes to α."

### 4.5 (minor) The setup omits pre-registered details and does not flag deviations where they apply
- **Location:** 06:15-35, 06:40-47, 06:61-72.
- **Evidence** (PROTOCOL §2–4, Addendum A, D2/D4/D5, `registry.py`, `baselines.py`):
  - (a) Selection ranks configurations by early recall on CAL-A *with split-conformal thresholds on CAL-A normal
    windows*, breaking ties by larger median lead time and then fewer false alarms.
  - (b) A warm-up of 150 s is dropped on the testbed; RCAEval drops the first 60 s and the trailing partial window.
  - (c) The list of native thresholds omits SIT-spread (three-sigma) and Page–Hinkley (λ = 25,
    `baselines.py:257-258`).
  - (d) The tracker's margin 0.5 (see 1.3).
  - (e) The model-shift transfer (06:28-32) is D4 and the REPLICATION set (06:32-35) is D5; the setup says neither.
  - (f) RE2 has a third system, Sock Shop, excluded because it has no per-request traces.
  - (g) RCAEval splits are by repetition, so every TEST (service, fault) pair also appears in TRAIN and CAL. Unlike
    the testbed, these are not splits in time.
- **Fix:** Add these clauses. Item (g) also belongs under External threats.

### 4.6 (minor) The introduction says the protocol fixed things that deviations later changed
- **Location:** 01:48-49.
- **Problem:** "Hypotheses, splits, tuning budgets and statistical tests were fixed in a protocol committed before
  the main experiment".
- **Evidence:** D4 replaced the pre-registered transfer hypothesis (code trace → second model). D2 changed the rate.
  D1 and D5 added analyses.
- **Fix:** Append: "; seven logged deviations, all made before any detector saw testbed data, changed the request
  rate and the transfer setting and added a replication set and a chained tracker (Appendix B)."

### 4.7 (minor) D7 omits its addendum and misstates the exclusion rule
- **Location:** B_protocol:46.
- **Problem:** "Both runs are kept, as the exclusion rule requires."
- **Evidence:** The exclusion rule removes runs that crashed or had >5% non-timeout errors; it never requires keeping
  a run. Neither run meets it. The 07:45 MST addendum to D7 (the primary TEST analysis re-run post hoc at the
  harness-free SLO, reported as a fourth column of the SLO-sensitivity table) is not mentioned.
- **Fix:** "Neither run meets the exclusion rule, so both are kept, as the protocol requires. Post hoc, we also
  repeat the primary TEST analysis at the harness-free threshold (Table ...)."

### 4.8 (nit) D2 summary
"shortened episodes" omits the longer quiet periods (75 → 90 s) and the matrix renormalization. These are minor and
can stay in DEVIATIONS.md, but "shortened episodes and lengthened quiet periods" is more accurate.

---

## 5. Discussion: "What this does not show" and threats to validity

### 5.1 (major) Missing limitation: RCAEval episodes are mostly re-breaches during a fault that is already active, and lead time saturates
- **Location:** 08:6-31 (missing bullet); 08:54-57 (External).
- **Evidence:**
  - Only 10/21 (OB) and 15/35 (TT) eligible episodes are first in their case (`RCOBFirstEpisodes`,
    `RCTTFirstEpisodes`).
  - In `results/summary/event_study.csv`, the median OB episode's p95 log-ratio is 1.477 at −7 (4.4× normal) and
    1.824 at −4 (6.2×), so the "pre-breach" minute already has a severely degraded p95.
  - For the median OB episode, T exceeds 6× the case's normal p95: at −1 the p95 is 6.17× normal and still not in
    breach. On RCAEval a "breach" therefore means a severe fault.
  - The median lead time equals the cap HΔ = 60 s for 9 of 10 detectors on OB (with IQR 60–60 for 8 of them) and
    for 7 of 10 on TT.
  - Early warning on RCAEval thus mostly means "the alarm is already on during an ongoing fault". That favors level
    detectors by construction and cannot test whether contention *first* widens the distribution, which is the
    hypothesis the title asks about.
- **Fix:**
  - Add a bullet: "**Not a test of the pre-tail mechanism on RCAEval.** Its faults stay on until a case ends; most
    eligible episodes are repeat breaches during an active fault (31 of 56), and in the minute before onset the
    median Online Boutique episode's p95 is already six times its normal level. Lead times sit at the one-minute cap.
    The benchmark tests warning of repeat breaches more than warning of contention onset."
  - Add an injection-aligned event study, which is possible because the logged injection times are in
    `results/rcaeval/meta.json`.
  - State the 60-s cap in §3 (1.11).

### 5.2 (minor) The construct-validity statement about the client is wrong
- **Location:** 08:50-52.
- **Problem:** "so client and server share the interference; a remote client would see added network delay but not
  less contention."
- **Evidence:** The client process runs on the contended 2-vCPU host, so the measured TTFT includes slowdown of the
  client itself. A remote client would not be slowed by the neighbor.
- **Fix:** "Time to first token is measured by a client on the same host, so the measurement includes any slowdown
  of the client process itself; a remote client would add network delay but would not itself be slowed by the
  neighbor."

### 5.3 (minor) The Statistical paragraph does not fit RCAEval or the tests that carry significance
- **Location:** 08:59-62.
- **Problem:** "the differences in recall that carry our comparisons use a bootstrap over whole runs, which accounts
  for within-run dependence but rests on only eight TEST runs."
- **Evidence:** RCAEval has 30 TEST cases per application. The significance claims come from McNemar tests, which
  treat episodes as independent (07:103-104). Multiplicity across 2 datasets × 2 tracker variants × 5 α, plus the
  exploratory analyses added after the RCAEval results, is not discussed.
- **Fix:** "...use a bootstrap over whole runs or cases (eight testbed TEST runs, thirty cases per RCAEval
  application); the McNemar tests that we report as significant treat episodes as independent and are corrected only
  within each dataset and tracker variant, so the one significant RCAEval result (Train Ticket, chained) should be
  read as exploratory."

### 5.4 (minor) An External threat depends on testbed results not yet computed
- **Location:** 08:56-57.
- **Problem:** "so its episodes are fewer and longer than the testbed's".
- **Fix:** Mark it `%TB-` and verify it once the testbed results exist.

### 5.5 (minor) Two further limitations a referee will raise
- **Evidence and fix:**
  - (a) The H3 ranking depends on α and on the tracker variant. On OB chained, the leader is CUSUM, SIT-forecast or
    static depending on α (3.1). Add "Not a ranking across operating points".
  - (b) RCAEval TEST faults have exact counterparts in TRAIN (4.5g); add this to External threats.

---

## 6. Figure and table captions

### 6.1 (minor) `fig_tradeoff`: the caption is specific to the testbed and the main figure tells only half the story
- **Location:** fig_tradeoff.tex:4-7.
- **Problem:** "(G3 tracking, restarted per run)". For RCAEval it is per case. "(aqua)": the rendered colour is
  green, and the legend says "alpha = 0.05" in plain text.
- **Evidence:** The main-text panel shows static best on OB. The appendix's chained panel (`fig_tradeoff_chain`)
  shows SIT-forecast above static at α = 5% on OB (3.1).
- **Fix:** "...restarted at each run or case"; "(green)"; render "α" in the legend; and add "With the tracker
  carried across runs or cases (\cref{fig:tradeoff-chain}) the order on Online Boutique reverses at α = 5%."

### 6.2 (minor) `tab_h1` caption
- **Location:** `make_tables.py:1234-1241`.
- **Problem:** "checked on real traffic for every tracking cell (all detectors, all five α, all GBT seeds)".
- **Fix:** Add "(the ten GBT seeds give identical models, D6)" and "the bound holds by construction; this column
  checks the implementation" (3.8).

### 6.3 (minor) `tab_summary` caption refers to things the table does not contain
- **Location:** `make_tables.py:1193-1199`.
- **Problem:** "$^\dagger$Mean over ten training seeds (interval from the first seed)". The table has no intervals.
- **Fix:** Drop the interval clause for this table. The "TEST + REP." and "Transfer" columns appear only with the
  testbed, which is fine. Also note that realized FA differs across rows, so "Best recall per column in bold" is not
  at matched FA (3.1).

### 6.4 (minor) `tab_efficiency` caption says "per unit proportional slowdown"
See 1.2; add the incremental-SNR column from 1.1.

### 6.5 (minor) `fig_calibration_rcaeval` has no numbers table
It inherits "Numbers: \cref{tab:alpha-testbed}", which is testbed-only. Fix with 3.3.

### 6.6 (nit) `fig_event_study` caption
"Under a proportional slowdown" should be "Under a pure scale slowdown" (3.7).

### 6.7 (nit) Dead or unreferenced items
`fig_efficiency.tex` is never `\input`. `tab:summary`, `tab:paired-*` and `tab:rcaeval-injection` are never
referenced in the text: 07:96-103 quotes the paired tables' numbers without citing them. Add the `\cref`s.

### 6.8 (nit) Drift adjective
"slow drift" (`tab_synthetic`) vs "strong drift" (06:52); see 3.11.

---

## 7. Presentation, notation, AI-use and broader-impact statements

### 7.1 (major) H1–H5 and their success criteria are never stated in the paper
- **Location:** The labels are used at 04:44, 05:84, 07:19/44/83, B_protocol:12/21, fig_calibration_shift:5, but no
  section defines them.
- **Evidence:** They are defined only in PROTOCOL §1 and §5. For example, H2 is directional ("SIT-forecast ...
  detects more eligible test episodes early than SIT-level") with a two-sided McNemar test and the fallback wording
  "the spread did not add measurable early-warning value". H1 is "supported if the tracking bound holds", and H3 is
  "reported without a pre-committed direction".
- **Fix:** Add a short "Hypotheses" paragraph at the start of §6. Quote H1–H5 and the success criteria in one line
  each, mark H4 as changed by D4, and say that the abstract's H2 wording is the pre-registered fallback.

### 7.2 (minor) Notation clashes
- **Location and evidence:**
  - B is both the score range (04:58, 05:29-37, abstract:9) and part of the breach indicator B_t (03:12).
  - δ is both the PAC confidence (04:56, 06:72) and the slowdown (05:65-67).
  - ε is both the spread floor (04:20-21) and the DDSketch accuracy (04:81).
  - z_t is the standardized features (04:39) and z_p the standardized quantile (05:70-77).
  - U_i = F(S_i) (A_proofs:18) and U := B + η(1−α)(H+1) (A_proofs:37) appear in the same appendix.
- **Fix:** Rename, e.g. breach indicator β_t, score range R, slowdown κ, spread floor ε₀, features x_t, and threshold
  bounds τ_max and τ_min.

### 7.3 (minor) Terms used before they are defined
"Early recall" (first used at 06:67) is never defined; define it in §3 as "the fraction of eligible episodes
detected early". "H2" at 04:44 is fixed by 7.1. "Seven classical detectors" (06:62) includes a gradient-boosted
forecaster; say "seven baselines".

### 7.4 (minor) The AI-use statement is incomplete and partly unverifiable
- **Location:** ai_use.tex:1-7.
- **Problems and evidence:**
  - (a) It does not say that the internal code review (D6, CODE_REVIEW.md) and the adversarial reviews
    (docs/REVIEW_1.md and this review) were done by AI agents, while Appendix B calls the code review "independent".
  - (b) "every decision it made without them is logged with its reason" is an absolute claim that is hard to verify.
    DECISIONS.md has 8 entries; analysis and wording choices are not all logged.
  - (c) TMLR policy: "LLMs may be used as general-purpose assistive tools", and authors must "take full
    responsibility for all content" (jmlr.org/tmlr/editorial-policies.html). The source comment (ai_use.tex:6-7)
    shows the authors have not yet reviewed all code, data and text. That must happen, and the sentence must be
    added, before submission.
- **Fix:** "An AI system (Claude, Anthropic) wrote most of the software, ran the testbed campaign and the analyses,
  reviewed the code and the manuscript as separate agents (docs/CODE_REVIEW.md, docs/REVIEW_*.md), and drafted this
  manuscript, from a study specification written by the authors. Changes to the protocol and design decisions taken
  without the authors are logged with their reasons (docs/DEVIATIONS.md, docs/DECISIONS.md). The AI system is not
  an author; the authors reviewed all code, data and text and are responsible for the content." The last clause
  should be added only once it is true.

### 7.5 (nit) Broader impact overclaims
- **Location:** impact.tex:4-5.
- **Problem:** "We state these limits next to every result." The H3 paragraph, for example, does not.
- **Fix:** "We state these limits in Section 5 and in the discussion of every result that depends on them."

### 7.6 (nit) Double-blind hygiene for the artifact
The AI-use statement points reviewers to `docs/DECISIONS.md`, which names the repository owner (D1,
`ayaan-kk/SIT-2`), the commit identity (D3) and both authors (D6). `CITATION.cff` and `.zenodo.json` also name them.
If the artifact is shared during review, anonymize these files and the git history.

### 7.7 (nit) Theorem numbering differs between the docs and the paper
PROTOCOL §1 (H1), DEVIATIONS D1 and `calibrate.py:86` say "Theorem 3"; the paper's theorem is Theorem 1. A reader
who follows Appendix B to `docs/DEVIATIONS.md` sees a different number. Align them, or note it.

### 7.8 (nit) Wording
- The expansion "SIT (SLO interference tracking)" (01:31) describes something the method does not do: it forecasts
  breaches and never tracks interference.
- 06:41: "a different system, kind of fault and operator" — "operator" is unclear.
- 07:14: "their 30 and 30 TEST cases" should read "their 30 TEST cases each".
