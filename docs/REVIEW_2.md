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
- **Pass B** (2026-11-04, about 09:40-10:05 MST, after the testbed TEST evaluation): the testbed results, the abstract, introduction,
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

## Pass B: dispositions

Pass B ran on 2026-11-04 from about 09:40 to 10:05 MST, on the testbed TEST results (the
REPLICATION runs and the overhead measurement did not exist yet; their placeholders were out of
scope). The reviewer again ran nothing and read sources, CSVs and figures as text and images. It
found every macro defined and every cross-reference resolved, and the campaign totals, H1 numbers
and efficiency table correct by hand. Its findings concern what six episodes can show, a
selection step that did nothing, claims stated more generally than the data allow, and
presentation. Dispositions, applied at about 10:10-11:20 MST. To keep the main text within 12 pages, the RCAEval details of 07 (rates by rule, the Online Boutique order, the injection measure, first episodes) moved to a paragraph of Appendix C (`app:rcaeval`) and the efficiency table to Appendix A; pass-A dispositions that cite 07 for those details now refer there.

| # | Sev. | Finding | Disposition |
|---|---|---|---|
| top 1, F1 | major | The pre-registered H2 and H3 tests could not have rejected (SIT-level at 6/6; McNemar rejects only at 6-0; smallest Holm p 0.25); "+0.0 [+0.0, +0.0]" reads as a precise zero; the discordance bounds of the lower SLOs and the AUROC difference unused | **fixed**: 07 H2 says the test could not have come out otherwise, with the 45.9% bound, the lead-time order (`*LeadEarlier/Later`, Wilcoxon p) and the AUROC difference; 07 H3 gives the smallest attainable Holm p (`TBConvTrackMinHolmP`); 08 "Not a well-powered test" gives the bounds of all three testbed settings (`TBSLO*DiscordHi`) against the benchmark's; abstract and intro say the spread "could not change a decision"; `table_paired` prints "--" when no episode is discordant |
| top 2, F2 | major | CAL-A held no eligible episode, so every configuration tied and the first in grid order was kept (also at the 95th and harness-free SLOs); not disclosed | **fixed**: DEVIATIONS D3 item 13 (existing stable-sort behavior, recorded now; at the 95th-percentile SLO one CUSUM configuration did win on false alarms, so 9 of 10 grids tied there); 06 (tie order), 07 campaign paragraph, H3 ("default configurations, not tuned ones"; SIT-spread at its heaviest smoothing), 08 bullets; `tab_grids` caption generated from `selection.csv` (`selection_ties`); `tab_slo_sensitivity` gains CAL-A eligible episodes and tied grids per threshold |
| top 3, F3 | major | "Three findings hold in every setting" false (transfer runs; Train Ticket; 80th-percentile SLO) | **fixed** in 08 ("Three findings stand out", TEST runs vs the transfer runs, the static detector ahead on Train Ticket), 09 ("TEST runs of both datasets"), 01 ("On the testbed's TEST runs") |
| top 4, F4 | major | Injection-aligned view over-read (10 vs 5, p = 0.30; 3 spread-first cases where the p95 never rose; RCAEval the reverse); pure scale predicts the p95 first, so 5.1 does not explain the testbed null; the horizon does | **fixed**: 07, 08, 09, 01, abstract and workshop now say the view is inconclusive about the shape and that the p95 crossed inside the warning horizon; new analysis (D3 item 14) counts the spread-first cases where the p95 never rose, the paired lag over injections where both crossed, and the injections followed by an eligible breach with the p95's lead before onset (`TBConvInjBreach*`); 07 states that a pure scale change would predict the p95 first |
| top 5, F5 | major | "Within one episode of the best" holds only per run; chained cells at the 80th SLO reverse it and are in no table | **fixed**: `tab_slo_sensitivity` has a chained panel; the claim is "under per-run tracking ... never more than `TBSLOStaticMaxGapTrack` episode behind" (abstract, 01, 08, workshop) and 07 gives the chained counts (`TBSLOEighty*ChainDetected`, `TBSLOEightyChainStaticGap`) |
| F6 | major | SLO inflation and the transfer runs' lack of episodes attributed to the build machine too firmly | **fixed** in 07 (both harness-free values, "may have raised it"), 08 (transfer T from SHIFT-CAL), workshop |
| F7 | minor | Event-study and summary captions describe the replication before it exists | **fixed**: the testbed panel titles name the runs pooled (`make_figures._testbed_set`); `tab_summary` caption mentions TEST + REP. and the transfer column only when they exist |
| F8 | minor | Workshop misstates what the protocol fixed | **fixed** (16 + 4 runs; D4/D5 as logged deviations; H1-H3 defined) |
| F9 | minor | 21 vs 26 injections | **fixed** in 07 (`TBConvInjected` and the clean-approach count) and the workshop |
| F10 | minor | Breach-aligned claim picks the favorable offset | **fixed** in 07 (both jump at -3; macros at -3 and -2) |
| F11 | minor | "Tens of points"; native thresholds have no target | **fixed** in 08 (`TBConvSplitNumOffTen`, `TBConvTrackNumOffTen`) and 09 ("up to `TBConvSplitMaxDevAll` points") |
| F12 | minor | Tracker qualifier missing ("at most one decision"; 54 of 56 chained) | **fixed** in abstract, 01, workshop; 07 adds the chained count (`RCChainVsSITLevelDiscord`) |
| F13 | minor | Efficiency result stated too generally | **fixed** ("in `EffNumModels` common latency models"; caption "single-window analogue of what H2 tests"; the table moved to Appendix A for length) |
| F14 | minor | Abstract realism | **fixed** (constraints an operator faces; arrival times and token counts) in abstract, 01, 06, workshop |
| F15 | minor | D1 window counts | **fixed** (`TBConvTrackKMin`-`KMax`, `TBConvTrackBoundMin`-`Max`) |
| F16 | minor | Pass-A items 3.6, 3.9, 3.12, 3.13, 1.5(d) missing | **fixed**: 07 (SIT-spread AUROC, K range) and the new RCAEval details paragraph of Appendix C (`app:rcaeval`: Train Ticket z-score below chance, injection-measure counts and pre-injection rates, PAC ranges), cited from 07; the main text keeps the RCAEval headline only, to stay within 12 pages |
| F17 | minor | D3 item ranges | **fixed** ("items 8-12" in 08 and B) |
| F18 | minor | Sign of the spread weight | **fixed** in 07 (`TBConvSpreadEWMAWeight`, `TBConvSpreadWeightSum`; "never made a warning earlier" on TEST) |
| F19 | minor | SIT-spread at chance; CUSUM and EWMA below chance for their rates | **fixed** in 07 (`*TrackChanceRecall` at each detector's realized rate) |
| F20 | minor | Lower SLOs are different questions | **fixed** in 07 and the abstract ("milder breaches"; pre-registered vs post hoc) |
| F21 | minor | "Exploratory" labels; captions vs first-crossing counts | **fixed** (labels in abstract-level claims, 01, 08; both captions explain the first-crossing counts; workshop caption no longer claims a lead) |
| F22 | minor | Harness check removed nothing from TEST | **fixed** in 08 and the generated `tab_harness` caption |
| F23 | nit | H1 labelling | **fixed** (heading "(H1; chained variant D1)", 06 adds SHIFT-TEST, "H1 holds but is uninformative") |
| F24 | nit | Chained rates above target; Wilson ignores dependence | **fixed** (07 "above the target for every detector"; 06, 08 and the main-table captions on Wilson intervals) |
| F25 | nit | Workshop wording | **fixed** (bound shrinking as 1/K; "each of five α"; `\max_{1 \le h \le H}` also in the pipeline figure; H1-H3 and "eligible" defined) |
| F26 | nit | Tables: dagger collisions and explanations, first-episode seed, "0 to 1", SHIFT AUROC on 2 windows, bootstrap on 4 runs | **fixed**: harness-free column marked with a double dagger; seed note in every table with a dagger; first-episode table without one; 07 and workshop say who detected what; `tab_auroc` omits datasets with fewer than ten pre-breach windows; paired captions give the runs the bootstrap rests on |
| F27 | nit | Figure overlaps; fractional ticks; unreferenced floats | **fixed** in `make_figures.py` (timeline legend and spacing, trade-off panels and labels, integer ticks); C introduces every appendix float and 07 cites the rolling figure |
| F28 | nit | "Answerable"; medians over different injections; AI-use sentence | **fixed** ("made the comparison fair"; paired lag `TBConvInjPairedLag`; sentence restructured) |
| B 1-13 | -- | Claims that depend on the REPLICATION runs and H5 | **testbed**: written after chunk 6; the campaign paragraph no longer counts runs it lists; D5 no longer promises power the design may not deliver |
| C | -- | `%TB-VERIFY` sentences already wrong | **fixed**: timeouts sentence uses `TBTimeoutRuns`; "within one episode" scoped to per-run tracking; PAC on the transfer runs "infinite at every α ≤ `TBShiftPACInfMaxAlpha`%" with the reason |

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

---

## Pass B: the reviewer's report (verbatim)

# Review 2, pass B: skeptical TMLR referee (testbed results and dependent text)

Scope: `paper/tmlr/main.tex` (all sections), `paper/workshop/ws_body.tex`, every generated table and figure that
carries a testbed number, and a re-check of the pass-A dispositions in `docs/REVIEW_2.md`. Branch `phase-6/paper`,
files as of 2026-11-04 ~09:40 MST.

Method: read-only. I ran nothing CPU-heavy: no python, LaTeX or PDF tools. I read sources, CSVs and JSON as text and
looked at the PNGs. Hand calculations are marked "(hand)". Line numbers refer to the files as they are now. Generated
captions (`paper/generated/tab_*.tex`) have to be fixed in `experiments/make_tables.py`.

Not reported as findings: `%TB-REPLICATION`, `%TB-H5` and the four `%TB-VERIFY` lines. Where a `%TB-VERIFY` sentence
is already wrong on the current data, for reasons that have nothing to do with the replication runs, I say so in
section C. Section B lists claims that depend on results that do not exist yet.

---

## Top 5

1. **(major) The pre-registered testbed tests could not have rejected, and the paper understates this.** SIT-level
   warned for all 6 eligible episodes, so the spread could not add any recall. With 6 episodes an exact two-sided
   McNemar test rejects only at 6–0. The Holm-adjusted H3 p is at least 8 × 0.03125 = 0.25 by construction. Yet the
   paper says "Six episodes cannot reveal a small effect" and "The testbed rules out large effects of the spread". In
   fact 0 of 6 discordant is compatible with up to 45.9% discordance (the macro exists but is unused). → F1
2. **(major) Hyperparameter selection did nothing on the testbed, and the paper does not say so.** CAL-A held **zero
   eligible episodes** at the pre-registered SLO. Every configuration of every detector tied (recall 0, lead 0, FA 5).
   The stable sort then kept the **first grid entry** for all ten detectors, and the same happened at the 95th and
   harness-free SLOs. `tab_grids` calls these "selected on CAL-A". One effect: SIT-spread ran with the heaviest
   smoothing in its grid (EWMA weight 0.1). → F2
3. **(major) "Three findings hold in every setting we tested" is false for two of the three.**
   - Finding 1: on SHIFT-TEST the chained tracker realized 0.0–14.7% (07 itself says "not near target").
   - Finding 3 ("the learned forecasters matched [the static p95]"): on Train Ticket the static detector beat
     SIT-forecast by 20–29 points (p_Holm 0.016, chained). At the 80th-percentile SLO it beat every forecaster.
   - The conclusion repeats "near their targets on both datasets". → F3
4. **(major) The injection-aligned inference is overstated, and the efficiency "explanation" conflicts with the
   paper's own testbed data.**
   - "The intuition is right about the shape" rests on 10 vs 5 injections, sign test p = 0.30. The spread was first
     in fewer than half of the 21 injections. In 3 of its 10 "firsts" the p95 never rose. RCAEval shows the reverse.
   - Under a pure scale change, the higher-SNR p95 should become unusual first. On the testbed the spread did (10:5;
     4:1 for the six breach-causing injections, by hand).
   - So §5.1 does not "explain" the testbed null. The horizon does: the p95 rises within 60 s and SIT-level is
     already at 6/6. → F4
5. **(major) "A tracked threshold on the p95 ... was within one episode of the best detector in every testbed
   setting" holds only for per-run tracking.** With the chained tracker at the 80th-percentile SLO, static warned for
   9/20 against 11/20 for SIT-forecast and SIT-level. That reverses the per-run order (12 vs 10). These cells appear
   in no table. The claim is in the abstract, the workshop paper (unmarked) and 07. → F5

---

## A. Numbered findings

### F1 (major) Power: the pre-registered H2 and H3 tests on the testbed were incapable of a positive result, and several sentences overstate what 6, 14 or 20 episodes show

- **Location:**
  - 07_results.tex:59-61
  - 07_results.tex:110-111
  - 08_discussion.tex:9-11 and 21-25
  - 00_abstract.tex:13-15
  - generated `tab_paired_TBConv_Track.tex`:11 and `tab_paired_TBConv_Chain.tex`:11
- **Problem:**
  - "Six episodes cannot reveal a small effect, but the settings with more episodes agree." (07:60-61)
  - "no comparison is significant after Holm correction" (07:110-111), presented as a result.
  - "The testbed rules out large effects of the spread, not small ones." (08:24-25)
  - "the discordance counts ... bound how large a missed effect could be" (08:10-11)
  - The H2 row shows "+0.0 [+0.0, +0.0]", which reads as a precise zero.
- **Evidence:**
  - `TBConvTrackVsSITLevelBoth` = 6, `...Neither` = 0: SIT-level was at ceiling, so no recall gain was possible.
  - Exact McNemar with n = 6 rejects at 0.05 only at 6–0 (p = 0.03125). H3: 8 × 0.03125 = 0.25 > 0.05, so no H3
    comparison could have been significant. The REVIEW_1 #7 safeguard (show the bootstrap interval so that a null is
    not read as "no effect") fails: the interval is degenerate.
  - Two-sided 95% Clopper–Pearson upper bounds on the discordant share:
    - 0/6: **45.9%** (`TBConvTrackVsSITLevelDiscordHi`, computed but unused)
    - 0/4 first episodes: **60.2%** (`...DiscordFirstHi`)
    - 1/20 (80th SLO): about **25%** (hand)
    - 1/14 (harness-free): about **34%** (hand)
  - The paper reports the RCAEval bounds (6.4%, 13.7%) but not these.
  - Lead time, the only margin left: SIT-forecast was never earlier and was later on 2 of 6 (15 s vs 30 s;
    `episodes.csv`, conv-09 onset 13 and conv-14 onset 11; Wilcoxon `TBConvTrackVsSITLevelLeadP` = 0.157).
  - Testbed AUROC difference `TBConvSITLevelAUROCDiff` = −0.003 [−0.022, +0.007] on 24 pre-breach windows. This is
    the most informative H2-related number, and it is unused.
- **Fix:**
  - 07:60-61: "The test could not have come out otherwise: SIT-level already warned for all six, so no gain in recall
    was possible, and with six episodes an exact McNemar test rejects only if every episode is discordant. Zero
    discordant episodes of six is compatible with a discordant share of up to \res{TBConvTrackVsSITLevelDiscordHi}\%.
    The spread did not help on the margin that remained: SIT-forecast warned no earlier than SIT-level on any episode
    (later on two; Wilcoxon $p = \res{TBConvTrackVsSITLevelLeadP}$), and their AUROCs differ by
    \res{TBConvSITLevelAUROCDiff} [\res{TBConvSITLevelAUROCDiffLo}, \res{TBConvSITLevelAUROCDiffHi}]."
  - 07:110-111: "...and with six episodes no H3 comparison could reach significance after Holm correction (the smallest
    attainable adjusted $p$ is 0.25)."
  - 08:24-25: "No testbed setting rules out a large effect: 0 of 6, 1 of 20 and 1 of 14 discordant episodes are
    compatible with discordant shares up to 46%, 25% and 34%; only the exploratory benchmark bounds it more tightly
    (6.4%, or 13.7% on first episodes)."
  - 08:9: change "did not add early warning" to "did not add measurable early warning".
  - Abstract:13-14: "In the pre-registered test both forecasters warned early for all 6 eligible test episodes, so the
    spread could not change a decision; ..."
  - `make_tables.py`: print "--" (or "n/a: no discordant episode") instead of "+0.0 [+0.0, +0.0]" when both
    discordance counts are 0.

### F2 (major) CAL-A selection was vacuous at the pre-registered SLO: every detector ran with the first configuration of its grid

- **Location:**
  - 06_setup.tex:73-76
  - generated `tab_grids.tex`:3
  - 04_method.tex:43-48 ("selected on calibration data")
  - 08_discussion.tex:31-33 ("under the same tuning budget") and 49 ("all choices use TRAIN and calibration runs")
- **Problem:**
  - "the configuration with the highest early recall on CAL-A at α = 0.05 is selected (... ties go to the longer
    median lead time, then fewer false alarms)"
  - Caption: "the configuration selected on CAL-A of the testbed".
- **Evidence:**
  - In `results/testbed/selection.csv`, every row for every detector reads `recall 0.0, eligible 0, lead_median 0.0,
    fa 5`. The FA count is about α·n under split conformal by construction, so it cannot break ties either.
  - `experiments/evaluate.py:185-187` sorts stably, so the first grid entry wins. This is not a pre-registered rule
    (PROTOCOL §4 stops at "fewer false alarms").
  - The chosen configurations in `results/testbed/meta.json` are exactly the first entries of the PROTOCOL §4 grids:
    ridge 0.1/EWMA 0.3, SIT-spread EWMA 0.1 with p75, z window 4, EWMA λ 0.1, CUSUM k 0.25, PH (0.05, 0.95), Holt
    (0.2, 0.05), GBT (3, 0.05, 100).
  - The same holds in `testbed-harnessfree/selection.csv` and `testbed-slo95/selection.csv` (eligible 0). Only
    `testbed-slo80` had 2 eligible episodes.
  - For context, RCAEval OB CAL-A had 2 eligible episodes, and all 8 SIT-forecast configurations tied.
  - `features.py:99`: ewma = λ·v + (1−λ)·ewma. SIT-spread's λ = 0.1 therefore has a memory of about 10 windows
    (2.5 min), longer than the 1-min horizon. Its 16.7% recall and AUROC 0.531 ([0.388, 0.696], at chance) may
    reflect that default, not the information in the spread.
  - The H2 ablation itself is unaffected, because both models got the same configuration.
- **Fix:**
  - Add to 06 after the selection sentence: "At the pre-registered SLO the two CAL-A runs held no eligible episode, so
    all configurations of every detector tied and the first configuration of each grid was kept (likewise at the 95th
    percentile and harness-free SLOs; at the 80th, CAL-A held two). In effect every detector ran with a configuration
    fixed in advance by grid order; for SIT-spread this is its heaviest smoothing."
  - Log the stable-sort fallback as a D3 clarification.
  - `tab_grids` caption: "the configuration used on the testbed (CAL-A held no eligible episode, so all
    configurations tied and the first in grid order was kept)".
  - 08:33: "...under the same tuning budget, which on the testbed reduced to the first configuration of each grid".
  - In 07 H3, qualify the SIT-spread result accordingly.

### F3 (major) "Three findings hold in every setting we tested" is contradicted by the paper's own results

- **Location:** 08_discussion.tex:4-12; 09_conclusion.tex:7-9; 01_intro.tex:55-56.
- **Problem:**
  - "Three findings hold in every setting we tested. First, ... carried across runs, delayed-feedback tracking kept
    every detector near its target on both datasets ... Third, a tracked threshold on the window's own p95 is a
    baseline that the learned forecasters matched but did not clearly beat."
  - Conclusion: "the tracker kept realized false-alarm rates near their targets on both datasets".
  - Intro: "On the testbed, tracking carried across runs held every detector within \res{TBConvChainMaxDevAll}
    points".
- **Evidence:**
  - Finding 1 fails on the testbed's own transfer runs: `TBShiftChainFAMin`–`Max` = 0.0–14.7% at 5%,
    `TBShiftChainMaxDevAll` = 13.1 points, and 07:146 says "not near target at this K".
  - Finding 1 is also loose at the 95th-percentile SLO, where chained CUSUM is at 10.2% (`slo_sensitivity.csv`).
  - Finding 3 fails on Train Ticket: static 57.1% vs SIT-forecast 37.1% per case, and 60.0% vs 31.4% chained, with
    p_Holm = 0.016 (`RCTT*`). GBT was at 51.4%.
  - Finding 3 also fails at the 80th-percentile SLO per run: static 12/20 vs SIT-forecast 10, SIT-level 11, GBT 11.
- **Fix:**
  - 08:4-12: "Three findings stand out. First, ... carried across runs, the tracker kept every detector within 2.9
    points of its target on the testbed's TEST runs and within 0.4 points on RCAEval, though not on the three short
    transfer runs (0.0–14.7% at 5%, K = 116) ... Third, no learned forecaster clearly beat a tracked threshold on the
    window's own p95: on the testbed it was never more than one episode behind the best detector under per-run
    tracking, and on Train Ticket it was clearly ahead of SIT-forecast."
  - Conclusion: "...near their targets on the TEST runs of both datasets".
  - Intro: "On the testbed's TEST runs, ...".

### F4 (major) The injection-aligned analysis is over-read, and the efficiency argument is offered as the explanation although the testbed data contradict its premise

- **Location:** 08_discussion.tex:13-15; 09_conclusion.tex:11-13; 07_results.tex:92-97; 01_intro.tex:60-64;
  00_abstract.tex:18-21; ws_body.tex:66-70 and 82-84.
- **Problem:**
  - "the distribution does sometimes widen a window before the tail rises, so the intuition is right about the shape"
    (08)
  - "the efficiency of sample quantiles explains why the spread adds so little" (09)
  - "This is what \cref{sec:efficiency} predicts when contention scales latency" (07:95-96)
  - "The latencies show why" (01:60)
- **Evidence** (`results/testbed/injection_first.csv`, recomputed by hand):
  - Spread first 10, p95 first 5, same 1, neither 5. Two-sided sign test p = 0.302, not significant. 10/21 is fewer
    than half, which misses D3.12's own reading ("Under the pre-tail hypothesis the spread would become unusual first
    in most injections").
  - In 3 of the 10 spread-first injections the p95 **never** became unusual within two minutes (conv-10@46,
    conv-15@30, conv-16@5), so there the distribution did not "widen before the tail rises". Over the 12 injections
    where both crossed: spread first 7, p95 first 4, tie 1 (sign test p ≈ 0.55).
  - RCAEval goes the other way: p95 first 6:3 and 9:4.
  - Under a pure scale change both log-statistics shift equally. The p95 has 1.5–2.5× the SNR (§5.1), so it should
    usually cross its own 95th percentile first, which is what RCAEval shows. The testbed shows the opposite: 10:5
    overall, and 4:1 (with 1 tie) for the six injections that preceded eligible breaches.
  - Hand mapping of breach onsets to injections from `episodes.csv` and `injection_first.csv`:

    | Run | Onset | Injection | Offset | Spread / p95 first crossing |
    |---|---|---|---|---|
    | conv-09 | 13 | 8 | 5 | 2 / 3 |
    | conv-09 | 29 | 24 | 5 | 2 / 2 |
    | conv-10 | 36 | 33 | 3 | 0 / 1 |
    | conv-11 | 34 | 30 | 4 | 1 / 2 |
    | conv-11 | 49 | 46 | 3 | 6 / 1 |
    | conv-14 | 11 | 8 | 3 | 0 / 1 |

  - So the testbed's own data do not support a pure-scale premise, and the null there is better explained by the
    horizon: the p95 crossed 2–3 windows before onset, and SIT-level warned for 6/6 with 30–45 s leads.
- **Fix:**
  - 08:13-15: "The injection-aligned view (exploratory) is inconclusive about the shape: on the testbed the spread
    became unusual first after 10 of 21 injections and the p95 after 5 (p = 0.30), on the benchmark the p95 led more
    often; where the spread did lead, by about a window, the p95 still crossed within the warning horizon, so the lead
    never became an earlier warning."
  - 09:12-13: replace "explains why" with "is consistent with this under a pure change of scale, but on the testbed
    the closer explanation is that the p95 itself rises within the warning horizon".
  - 07:95-97: "Under a pure change of scale §5.1 predicts the same null, but it would also make the higher-SNR p95 the
    first to become unusual, which it was not on the testbed; there the null is better explained by the p95 crossing
    within the warning horizon."
  - Optionally report the six-breach subset: "after the six injections that preceded an eligible breach, the spread
    was unusual first in four, by one window; SIT-forecast still warned no earlier than SIT-level".

### F5 (major) The "within one episode of the best" claim for the static detector holds only under per-run tracking, and the chained cells are not reported

- **Location:**
  - 00_abstract.tex:21-22 (`%TB-VERIFY`)
  - ws_body.tex:73-74 (not marked)
  - 07_results.tex:111-115
  - 01_intro.tex:64-65 (`%TB-VERIFY`)
  - 01_intro.tex:51-52 ("We report every cell")
- **Problem:**
  - "A tracked threshold on the p95 itself was within one episode of the best detector in every testbed setting."
  - "the static detector stays within one episode of the best".
- **Evidence:**
  - `results/summary/slo_sensitivity.csv`, q0.8, track-chain: static 0.45 (9/20), SIT-forecast 0.55 (11/20),
    SIT-level 0.55 (11/20), z-score 0.50, GBT 0.45. Static is two episodes behind the best. Its order against
    SIT-forecast reverses between per-run (12 vs 10) and chained (9 vs 11).
  - This is the same kind of reversal pass A made the authors report for Online Boutique.
  - `tab_slo_sensitivity` shows only per-run FA and recall; the chained cells, and the split, PAC and native cells in
    `results/testbed-slo*/runs.csv`, appear in no table.
  - The workshop sentence also cites `tab:summary`, which contains none of the SLO-sensitivity settings.
- **Fix:**
  - Abstract: "Under the pre-registered per-run tracker, a tracked threshold on the p95 itself was never more than one
    episode behind the best detector in any testbed setting." Do the same in ws_body:73 and 07:111.
  - Add after 07:115: "(chained: 9 of 20 against 11 for SIT-forecast and SIT-level at the 80th-percentile SLO)".
  - Add chained FA and recall columns to `tab_slo_sensitivity`, or drop "We report every cell".

### F6 (major) The high SLO, and the transfer runs' lack of episodes, are attributed to the build machine more firmly than the evidence allows

- **Location:** 07_results.tex:8-10; 08_discussion.tex:21-23; ws_body.tex:59-60.
- **Problem:**
  - "a threshold the disturbance inflated: without the TRAIN windows it may have affected, the rule gives 5.70 s" (07)
  - "The SLO rule, applied to TRAIN runs that the build machine disturbed (D7), set $T$ so high that the TEST runs
    hold only 6 eligible episodes and the transfer runs none" (08)
  - "The SLO rule, applied to TRAIN runs disturbed by the build machine, set T = 13.49 s" (workshop)
- **Evidence:**
  - `results/testbed/harness_train.csv`: `slo_unmarked_outside_s` = 12.68 s. 30 of the 46 marked windows lie inside
    injected episodes (17 of 31 in conv-01 and 13 of 15 in conv-02).
  - So the harness-only windows move T from 13.49 to 12.68 s. The drop to 5.70 s comes mostly from windows where the
    harness and injected contention coincide, and Appendix B D7 itself says these cannot be told apart.
  - The transfer threshold (71.09 s) was set from SHIFT-CAL (06:63-64, 07:141). The harness never touched that run
    (D7: no heavy command during a run from conv-03 on). So "and the transfer runs none" is not caused by the D7
    disturbance.
- **Fix:**
  - 07:8-10: "The pre-registered SLO rule gave T = 13.49 s. Build-machine activity in two TRAIN runs (D7) may have
    raised it: without every TRAIN window that overlaps logged activity the rule gives 5.70 s, but without only those
    outside injected episodes 12.68 s (\cref{app:protocol})."
  - 08:21-23: "The SLO rule set T = 13.49 s (5.70 s or 12.68 s without the TRAIN windows the build machine may have
    affected, D7), so the TEST runs hold only 6 eligible episodes; the transfer runs, whose T (71.09 s) came from
    SHIFT-CAL, hold none."
  - Workshop: "The pre-registered SLO rule set T = 13.49 s, leaving 6 eligible TEST episodes."

### F7 (minor) The event-study figure caption and the summary-table caption describe data that do not exist yet

- **Location:** fig_event_study.tex:10; generated `tab_summary.tex`:3.
- **Problem:**
  - "Testbed: TEST and REPLICATION runs"
  - "TEST + REP.: the eight TEST and eight REPLICATION runs pooled (deviation D5)"
- **Evidence:** The panels read "Testbed (6 episodes)" and "Testbed (21 injections)", which are TEST only (07:86).
  `tab_summary` has no TEST + REP. column, and no `TBRep*` or `TBPool*` macro exists.
- **Fix:** Make both strings conditional on the data in `make_figures.py` and `make_tables.py`, or say "TEST runs"
  until the replication results exist. See section B for the full list.

### F8 (minor) The workshop paper misstates what the protocol pre-registered

- **Location:** ws_body.tex:44-46.
- **Problem:** "A pre-registered protocol fixes \res{TBNumRuns} runs of 20 minutes split by time into TRAIN, CAL-A
  (selection), CAL-B (calibration), TEST, a model-shift set and a replication set."
- **Evidence:**
  - PROTOCOL §3.1 fixes 16 conversation runs plus 4 code-trace transfer runs.
  - The model-shift set is deviation D4, and the replication set is D5 (8 more runs, 28 in total). The 20 runs in
    `meta.json` do not include the replication set.
- **Fix:** "A protocol committed before the campaign fixes 16 runs of 20 minutes split by time into TRAIN, CAL-A
  (selection), CAL-B (calibration) and TEST, plus four transfer runs; logged deviations moved the transfer to a second
  model and added eight REPLICATION runs."

### F9 (minor) Injection count: the text says 21 injections in the TEST runs; there were 26

- **Location:** 07_results.tex:86; ws_body.tex:67-68.
- **Problem:** "Of the \res{TBConvInjN} injections in the testbed's TEST runs" (21).
- **Evidence:** `tab_runs` and `meta.json` give 3+3+4+3+3+3+3+4 = 26 injected episodes in TEST. D3.12 keeps only
  injections "whose preceding four windows are determined and not in breach". The figure caption says this, the text
  does not.
- **Fix:** "Of the \res{TBConvInjN} injections in the TEST runs whose preceding minute was determined and
  breach-free".

### F10 (minor) The breach-aligned claim "the level does the warning" picks the offset that favors it

- **Location:** 07_results.tex:79-81.
- **Problem:** "Aligned on breach onsets, the level does the warning: one window before onset the median ... p95 was
  17.64 times ... and its spread 5.05 times".
- **Evidence** (`results/summary/event_study.csv`, testbed-conv):
  - At k = −4: p95 log-ratio 0.29, spread −0.08.
  - At k = −3: p95 1.48 (4.4×), spread 1.67 (5.3×). Spread above p95 in 3 of 6 episodes.
  - Both statistics jump in the same window, three windows (45 s) before onset. The p95 pulls ahead only at −2.
  - SIT-forecast's leads were 15–45 s, so −3 to −1 is the relevant range.
- **Fix:** "Aligned on breach onsets, both statistics jump in the same window, three windows before onset; the p95
  then keeps rising (17.64 times its run's normal level one window before onset) while the spread levels off (5.05
  times)."

### F11 (minor) "Tens of points for some detectors" overstates; fixed thresholds do not "drift"; native thresholds have no target

- **Location:** 08_discussion.tex:7-8; 09_conclusion.tex:9.
- **Problem:**
  - "native thresholds, thresholds fixed after calibration and tracking restarted at every run were off by tens of
    points for some detectors"
  - "fixed thresholds drifted by tens of points for some detectors"
- **Evidence:**
  - At any α, only CUSUM is 20 or more points off (`tab_alpha_testbed`): split 35.1, PAC 23.8 and per-run 24.0 at 5%.
  - At 5%, split is more than 10 points off for four detectors: CUSUM, EWMA 14.8, SIT-spread 11.6, PH 11.1.
  - 07:34 says native thresholds "target no α", so they cannot be "off".
- **Fix:**
  - 08: "thresholds fixed after calibration and tracking restarted at every run missed the target by more than ten
    points for up to four detectors (by 24–35 for CUSUM)".
  - 09: "while fixed thresholds missed it by up to 35 points".

### F12 (minor) "At most one decision per setting" and "agreed on all 56" need the tracker qualifier (pass A 3.4 not applied to the abstract)

- **Location:** 00_abstract.tex:16-18; 01_intro.tex:59-60; ws_body.tex:65-66.
- **Evidence:** Chained RCAEval: OB 1–0 and TT 0–1 (`RCOBChainVsSITLevelOnlyRef` = 1, `RCTTChainVsSITLevelOnlyOther`
  = 1), so 54 of 56 agree. The abstract counts the 56 episodes as one "setting".
- **Fix:** Add "under the pre-registered per-run tracker" (abstract, intro). In the workshop: "and agreed on all 56
  RCAEval episodes under per-case tracking (54 chained)".

### F13 (minor) The efficiency result is stated more generally than shown

- **Location:** 00_abstract.tex:19-21; 01_intro.tex:76-78; 07_results.tex:96-97; ws_body.tex:11-12, 70-71; generated
  `tab_efficiency.tex`:3.
- **Problem:**
  - "the Bahadur representation ... shows that under a change of scale the spread adds at most 3.7%"
  - Caption: "Gain: ... which is what the ablation H2 measures".
- **Evidence:**
  - 3.7% is the maximum over five chosen models with i.i.d. requests per window. The p90–p50 spread already gives
    25.2% (`EffGainMaxPFifty`).
  - H2 measures early recall of a lagged ridge forecaster at a fixed FA target, not a single-window effective sample
    size.
  - I re-derived the Normal and shifted-exponential rows by hand (SNR 0.778/0.420, gain 1.24%; 0.687/0.374, gain
    0.04%). The table is correct.
- **Fix:**
  - Text: "... adds at most 3.7% in five common latency models".
  - Caption: "the single-window analogue of what the ablation H2 tests".

### F14 (minor) The abstract reintroduces the realism overclaim (pass A 2.4)

- **Location:** 00_abstract.tex:6 and 10.
- **Problem:** "We test this under the conditions an operator faces." and "replaying a production trace".
- **Evidence:** A 2-vCPU VM, a 360M model, seeded random-token prompts, lengths divided by 32, a stress-generator
  neighbor and a client on the same host (06, 08 "Not production GPU serving").
- **Fix:**
  - "We test this under the constraints an operator faces: a false-alarm rate fixed in advance, labels that arrive
    late and non-stationary traffic."
  - "replaying the arrival times and token counts of a production trace".

### F15 (minor) Appendix B D1 cites window counts the data contradict

- **Location:** B_protocol.tex:16-18.
- **Problem:** "Each 20-minute run contains only about 50–70 normal windows, so per run the bound ... (55/K ...,
  0.8–1.1 here) is vacuous".
- **Evidence:** `tab_h1`: testbed TEST K = 39–66 per run, bound 0.83–1.41 (`TBConvTrackKMin`/`Max`); SHIFT-TEST
  24–55; RCAEval 40–88.
- **Fix:** "Each 20-minute TEST run contained \res{TBConvTrackKMin}–\res{TBConvTrackKMax} normal windows, so per run
  the bound ($55/K$, 0.83–1.41) is vacuous".

### F16 (minor) Several pass-A dispositions marked "fixed" are absent from the current text

- **Location:** 07_results.tex:39-49, 66-73, 104-136.
- **Evidence:**
  - 3.13 says "fixed in 07 (H2 paragraph; macros *InjAlarmed, *InjPreRate)". No such macro is used. The text only
    says "the injection-based measure ... agrees", and the numbers pass A asked for are gone: static 25/30 and 28/30,
    SIT-forecast 16/30 and 20/30, SIT-spread 20/30 and 27/30 with 0.0% and 1.8% pre-injection alarms.
  - 1.5(d) said "07 (PAC ranges)". The RCAEval PAC sentence (`RCOBPACFAMin`/`Max` 4.0–7.2%, TT 1.0–4.7%) is not in
    07.
  - 3.9 said "with the range; macros *KMin, *KMax". No range is given.
  - 3.6: the SIT-spread AUROC sentence is gone.
  - 3.12: "z-score compared with [chance]" is absent (TT z-score 8.6% against 18.5% chance).
- **Fix:** Restore each sentence (pass A gave the wording), or change the dispositions in `docs/REVIEW_2.md`.

### F17 (minor) Inconsistent D3 item ranges between the Discussion and Appendix B

- **Location:** 08_discussion.tex:51-52; B_protocol.tex:11 and 51-52.
- **Problem:**
  - 08: "exploratory analyses (D3 items 9--12) were written after its primary results"
  - B: "five exploratory analyses (D3, items 8–12) were added or extended after its results were known"
  - B D6: "before the exploratory analyses of D3 items 9–12 were written"
- **Evidence:** DEVIATIONS D3.8 was added at 02:30 MST, after the code review (02:10–02:25), and extended to RCAEval
  at 04:40 MST, after the RCAEval results.
- **Fix:** Use "items 8–12" in 08 and in B D6.

### F18 (minor) "The forecaster does use the spread" omits the sign of the weight, which matters to the argument

- **Location:** 07_results.tex:73-76.
- **Evidence:** `results/summary/forecast_weights.csv` (testbed):
  - spread_ewma −0.555; spread lags +0.065, +0.050, +0.195; slope +0.009. The sum is −0.236, so a sustained widening
    lowers the forecast (ridge on correlated features, corr 0.79; read with care).
  - This fits the lead times: on the only two episodes where SIT-forecast and SIT-level differed, the spread was
    unusual three windows before onset, yet SIT-forecast warned later (F1).
- **Fix:** "... it puts 13.1% of its squared standardized weight on spread features, mostly on a negative EWMA term
  (exploratory), and that weight never made a warning earlier".

### F19 (minor) The pre-tail-only score is at chance on the testbed, and the text does not say so

- **Location:** 07_results.tex:107-110.
- **Problem:** "the spread alone (16.7%) warned less often at higher false-alarm rates".
- **Evidence:**
  - SIT-spread AUROC 0.531 [0.388, 0.696] (`TBConvSITSpreadAUROC`). Recall 1/6 is below the 18.5% chance level at α,
    let alone at its realized 11.1%.
  - CUSUM (33.3% at 29.0% FA) and EWMA (33.3% at 14.5%) are also below the chance level for their realized rates
    (about 75% and 47%, hand). Their AUROCs are 0.450 and 0.523.
  - Read this together with F2: these are first-grid-entry configurations.
- **Fix:** Add: "the spread alone was at chance (AUROC \res{TBConvSITSpreadAUROC}) with its default, most-smoothed
  configuration (F2)". Say the same for CUSUM and EWMA.

### F20 (minor) The lower-SLO settings are presented as "more episodes" for the same test

- **Location:** 07_results.tex:14-16 and 60-61, and 111 ("With more episodes the order at the top changes");
  00_abstract.tex:15-16.
- **Evidence:** T = 2.42 s and 5.70 s define milder breaches, with detectors refitted and recalibrated (D7 addendum,
  D3.4). They are different questions, not added power for the primary test. Also, 14 of the abstract's "20 and 14
  episodes" are post hoc.
- **Fix:**
  - "At lower thresholds, which define milder breaches (the pre-registered 80th percentile, 20 eligible episodes, and
    the post-hoc harness-free SLO, 14), the two forecasters also disagreed on at most one episode."
  - Abstract: "(20 episodes, pre-registered; 14, post hoc)".

### F21 (minor) The injection-aligned claims lose their "exploratory" label outside 07, and the figure does not show what the text counts

- **Location:** 00_abstract.tex:18-19; 01_intro.tex:60-62; 08_discussion.tex:13; 09_conclusion.tex:11; ws_body.tex:82-84.
- **Problem:** Workshop caption: "The spread (orange) sometimes leads after an injection, but the p95 (blue) is far
  above normal before a breach."
- **Evidence:**
  - In `fig_event_study.png` (bottom left, testbed) the median spread curve is **below** the p95 curve at every offset
    after the injection.
  - The "first unusual" counts use each statistic's own 95th percentile over normal windows, which the median curves
    do not show. A referee will see a contradiction.
- **Fix:**
  - Add "(exploratory)" at each place.
  - Add to both captions: "The text's first-crossing counts compare each statistic with its own 95th percentile over
    normal windows, which these medians do not show."
  - Workshop caption: drop "The spread (orange) sometimes leads after an injection".

### F22 (minor) The harness check on TEST removed nothing, but the text implies it did

- **Location:** 08_discussion.tex:55-56; generated `tab_harness.tex`:3.
- **Problem:** "post hoc we remove the windows that overlap logged activity (\cref{tab:harness})".
- **Evidence:** `results/testbed/harness_sensitivity.csv`: `overlap_windows` = 0 of 560 and `overlap_episodes` = 0,
  so every column pair is identical.
- **Fix:** "no TEST window overlapped logged activity (0 of 560; \cref{tab:harness}); removing the TRAIN windows that
  did changes the SLO, and we repeat the primary analysis at that SLO (\cref{tab:slo-sensitivity})". Add "(no TEST
  window overlapped)" to the caption.

### F23 (nit) H1 labelling and wording

- **Location:** 07_results.tex:21, 28; 06_setup.tex:8-10.
- **Problems:**
  - The heading "Tracking carried across runs controls the false-alarm rate (H1)" puts the H1 label on D1's chained
    variant.
  - 06's H1 omits SHIFT-TEST, which PROTOCOL §5 includes ("on the TEST and SHIFT-TEST runs").
  - "Every other rule failed for some detector": "failed" is undefined. Per-run tracking satisfies the pre-registered
    H1 criterion (760/760).
- **Fix:**
  - Heading: "... (H1; chained variant D1)".
  - 06: "on TEST and SHIFT-TEST runs".
  - 07:28: "Every other rule missed the target by more than 20 points for CUSUM."

### F24 (nit) The chained rates sit above target for every detector

- **Location:** 07_results.tex:24-28; 09_conclusion.tex:8.
- **Evidence** (`tab_alpha_testbed`, Chain rows):
  - All ten detectors are above α at 1%, 2.5% and 5%: 5.1–7.6% at 5%, and 1.2–3.9% at 1%, up to 3.9× the target.
  - Wilson intervals such as 6.0 [4.1, 8.6] treat 434 autocorrelated windows as independent (D3.3), and no caption
    says so.
- **Fix:**
  - Add: "slightly above target for every detector (an upward bias the delayed update makes plausible)".
  - Captions: "Wilson intervals ignore dependence between windows".

### F25 (nit) Workshop wording

- **Location and fix:**
  - ws_body.tex:21-23: "that rule keeps the long-run false-alarm rate near the target on non-stationary traffic". The
    guarantee at K = 434 is ±12.7 points; say "within a bound that shrinks as 1/K".
  - ws_body.tex:54: "at every α from 1% to 20%": say "at each of five α from 1% to 20%".
  - ws_body.tex:30 and fig_pipeline.tex:14: `\max_{h \le H}` should be `\max_{1 \le h \le H}`.
  - H1–H3 and "eligible" are used without definition in the workshop paper.

### F26 (nit) Tables

- `tab_slo_sensitivity`: † marks both the harness-free column (caption) and the "GBT forecaster$^\dagger$" row
  (unexplained there).
- `tab_rules_fa`, `tab_rules_recall`, `tab_alpha_testbed` and `tab_first_episode` use † with no explanation.
  `tab_first_episode` is seed 0, not the mean.
- 07:62-66 "the two split 0 to 1" and ws_body:62-64 "0–1" read as a range. Say "(SIT-level alone detected one,
  SIT-forecast alone none)".
- `tab_auroc` reports a SHIFT-TEST column computed on 2 pre-breach windows (`auroc.csv` n_pre = 2). Drop it or mark
  it as not meaningful.
- The run-level bootstrap in `tab_paired_TBConv_*` rests on 4 runs with episodes (conv-09, 10, 11, 14). Say so in the
  caption or the threats paragraph.

### F27 (nit) Figures

- `fig_tradeoff` and `fig_tradeoff_chain`: the "best baseline: ..." labels collide across panels; the "RCAEval Online
  Boutique" and "RCAEval Train Ticket" titles overlap; the empty SHIFT-TEST panel (no eligible episode) still names a
  "best baseline".
- `fig_timeline`: the "p95" and "median" legend entries overlap; the "Alarms (G3 tracking, α = 0.05)" label covers the
  orange pre-breach ticks; the title runs wider than the axes.
- `fig_event_study`: fractional x ticks (−7.5, −2.5, 2.5) on an integer window axis.
- `fig:rolling` and `fig:timeline`, the testbed's only rolling-FA and time-series views, are never referenced in the
  text. So are `tab:main-chain`, `tab:rules-recall`, `tab:paired-TBConv-Chain`, `tab:alpha-shift` and the four
  `tab:paired-RC*` tables.

### F28 (nit) Wording that slightly overclaims

- 09_conclusion.tex:7: "made the question answerable". At the pre-registered SLO it did not (F1); say "made the
  comparison fair".
- 07_results.tex:89-90: "at a median of 2.0 against 3.0 windows". These medians are over different injections (15
  and 13). The paired median over the 12 injections where both crossed is 1 window (hand). Say so, or report the
  paired value.
- ai_use.tex:3-5: "..., the code review and the second manuscript review as separate agents that had not written what
  they reviewed, and drafted ..." does not parse. Put the clause in parentheses or dashes.

---

## B. Claims that depend on results that do not exist yet (replication D5, overhead H5)

1. fig_event_study.tex:10, "Testbed: TEST and REPLICATION runs" (false now; F7). D3.12 also pre-specifies REPLICATION
   injections, so the counts in 07:86 will change.
2. Generated `tab_summary.tex`:3, "TEST + REP. ..." (no such column; F7).
3. 06_setup.tex:36-43: "The campaign has \res{TBNumRuns} [20] runs" and then lists 4+2+2+8+4+8 = 28. The REPLICATION
   set is "evaluated with the TEST analysis's detectors and calibration, alone and pooled with TEST", which has not
   happened.
4. ws_body.tex:44-46: "fixes 20 runs ... and a replication set" (also F8).
5. 07_results.tex:16: "and the REPLICATION runs (\cref{sec:res-more}) add more". sec:res-more has no replication
   text.
6. 07_results.tex:138: heading "Transfer, replication and overhead (H4, H5)". Only H4 is there.
7. 08_discussion.tex:23-24: "the lower thresholds and the REPLICATION runs add episodes".
8. B_protocol.tex:47-49 (D5): "were added ..., evaluated with ...".
9. 01_intro.tex:51-52: "We report every cell of the evaluation". The replication, pooled and H5 cells are missing, and
   so are the non-per-run SLO-sensitivity cells (F5).
10. C_results.tex:51-55 and 89: `\restab{tab_replication}`, `tab_pooled`, `tab_paired_TBPool_Track` and
    `tab_overhead` will render "[NOT YET RUN]" boxes.
11. TBNumRuns and TBNumRequests in the abstract, the intro contribution "56,640 logged requests" and 07:5 will change
    if the generator counts the replication runs. Decide whether "20 runs" means the evaluated runs or the campaign.
12. Planning note, not a finding: D5 says the pooled TEST+REP analysis gives "the paired tests more power". With
    SIT-level at 6/6 on TEST, pooling adds H2 power only if SIT-level misses replication episodes. Do not promise
    power the design cannot deliver.
13. `paper/CLAIMS.md` is stale: it lists testbed macros as "NOT YET RUN" with contexts that no longer exist. Regenerate
    it (`experiments.claims --check`, already in STATE next actions).

## C. Notes on the `%TB-VERIFY` sentences (not counted as findings; these issues do not depend on the replication)

- 00_abstract.tex:21-22: "within one episode ... in every testbed setting" is already false under chained tracking at
  the 80th SLO (F5). "at most one decision per setting" holds for RCAEval only per application (chained 1 + 1; F12).
- 01_intro.tex:64-65: "as good as the learned forecasters, within one episode". At the 80th SLO per run, static beat
  SIT-forecast by two (12 vs 10), so "within one episode" as |Δ| ≤ 1 is false. Chained, it trailed by two (F5).
- 07_results.tex:6: "in the TRAIN run that the build machine disturbed". Two TRAIN runs were disturbed (08:53). Say
  "in conv-02, one of the two TRAIN runs that the build machine disturbed (D7)".
- 07_results.tex:147-148: "PAC thresholds never alarmed" holds only at α ≤ 5%. In `tab_alpha_shift`, PAC realized
  33.6–35.3% at α = 10% for several detectors. Add "at α = 5%". The likely reason is that PAC needs n ≥ 45 at
  α = 0.05 but only n ≥ 22 at α = 0.1; I could not check SHIFT-CAL's normal-window count from the saved files.

## D. Re-check of pass A's "fixed" dispositions

- **Efficiency §5.1 and the gain column: verified.**
  - Text, eq. (snr), `tab_efficiency` and `results/theory/efficiency.csv` agree.
  - Hand checks of two rows match: Normal SNR 0.778/0.420, gain +1.24%, corr 0.439; shifted exponential 0.687/0.374,
    gain +0.04%, corr 0.562.
  - The A_proofs gain derivation is correct.
  - Remaining issues: the generality in the abstract and caption (F13), and the use of the result as the testbed
    explanation (F4).
- **Appendix B deviation record: mostly fixed.**
  - Correct: Addendum A, D3 items 5–12 with their timing, "before any detector was run on testbed data", D6 as an AI
    agent, D7's exclusion rule and both thresholds.
  - Still wrong: D1's window counts (F15) and the item ranges 9–12 vs 8–12 (F17).
- **The 06 hypotheses paragraph: present and accurate.** Minor gap: SHIFT-TEST is missing from H1 (F23).
- **Confirmed fixed in the current text:** 1.2, 1.3, 1.4, 1.6, 1.7, 1.8, 1.9, 1.10, 1.11, 2.1, 2.3, 3.5, 3.8, 3.10,
  3.11, 3.14, 3.16, 4.3 (except the item range), 4.5, 4.6, 4.7, 4.8, 5.1, 5.2, 5.3, 5.4 (the clause was removed), 5.5,
  6.1, 6.2, 6.4, 6.5, 6.6, 6.8, 7.1, 7.2, 7.3, 7.5, 7.7, 7.8.
- **Regressed or partial:**
  - 1.1: the conclusion's "explains why" is back (F4).
  - 2.4: the abstract's "conditions an operator faces" (F14).
  - 3.4: abstract qualifier (F12).
  - 3.6, 3.9, 3.12, 3.13 and 1.5(d): sentences or macros missing (F16).
  - 6.3: the caption mentions TEST + REP. (F7).
  - 6.7: several tables and figures are still unreferenced (F27).

## E. Checked and correct

- **Macros and cross-references.**
  - All 138 macros used in `sections/*.tex` and `ws_body.tex` are defined in `numbers.tex`.
  - Every `\cref`/`\ref` target has a `\label`.
- **Campaign totals** (`meta.json`): 20 runs; 16 × 3,000 + 4 × 2,160 = 56,640 requests; 79 timeouts, all in conv-02;
  3 errors; 69 injected episodes; 434 normal windows = 1.81 h.
- **H1 numbers.**
  - Chained FA 5.1–7.6% at 5%; maximum deviation 2.9 points (CUSUM at α = 1%).
  - Split 3.0–40.1% (dev 35.1), PAC 1.8–28.8%, per-run 3.2–29.0%, native 0.0–64.1%.
  - CUSUM 40.1 / 29.0 / 7.6; per-run median K 54 (39–66); chained K 434, bound 0.127.
  - 760/760 and 95/95 cells.
- **Table agreement.** `tab_summary` matches `tab_main` and `tab_shift` cell by cell. Lead medians and IQRs re-derived
  from `episodes.csv` (30 (19–41), 30 (30–41), 30 (19–30)). Wilson 6/6 lower bound 61.0. F1 0.51.
- **Paired tests.** Holm-adjusted p (0.500, 0.875, 1.000 ...) re-derived. The H2 McNemar counts match at every SLO and
  for both trackers (`slo_sensitivity.csv`: chained 0/0 everywhere).
- **Event study.** Ratios exp(2.870) = 17.64 and exp(1.619) = 5.05; RCAEval 10/21 and 19/35, OB 6.17×.
- **Injection-aligned counts** (re-tallied row by row): 10/5/1/5; sign test p = 4944/32768 × 2 = 0.302; medians 2 and
  3; RCAEval 3/6 and 4/9.
- **SLO sensitivity:** 2.42, 13.49, 32.38 and 5.70 s; eligible 20/6/2/14; 80th SLO 12/10/11/11 of 20 per run;
  harness-free 10/11/10 of 14.
- **Other:** forecaster weights (13.1%, 0.79); `ChanceRecall` 18.5%; PAC n ≥ 45 at (0.05, 0.1); 55/K < 0.05 for
  K > 1,100 (4.6 h).
