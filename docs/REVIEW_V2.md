# Internal review of v0.2 (reviews A-F and H, and an outside review G)

These are internal checks by AI systems, not peer review. "Separate" means a different AI
instance briefed with the files, not an independent human reviewer.

The remediation of 2026-11-05/06 ran five further internal review passes, lettered A-E in
`docs/REMEDIATION.md` (mathematics, statistics, systems, experimental design, a skeptical TMLR
referee); they are distinct from reviews A-H below, and their findings and resolutions are recorded
there, in `docs/MATH_VERIFICATION.md`, `docs/STATS_VERIFICATION.md` and
`docs/GPU_HARNESS_VERIFICATION.md`. Each finding was verified against the
repository before it was acted on; where a reviewer was wrong or overstated, the disposition says
so. Items marked **[human]** need a human expert and are repeated in the release checklist.

| Review | Scope | Reviewer | Status |
|---|---|---|---|
| A | Theory: Lemma 1, Theorem 1/1', Propositions 2-6, their tests | Separate AI instance, briefed with the files only | Done (this file) |
| B | Spread theory: Propositions 7-8, mixture computations | Same | Done |
| C | Statistics of the production studies | Same | Done |
| D | Spot checks of every number in `docs/RESULTS_V2.md` against the result files | Same | Done |
| E | Provenance: registration times against data reads | Author's own audit (`docs/CHANGES_V2.md`) | Done |
| F | The whole manuscript after the coding-agent study: numbers against result files, claims, registration labels, consistency, statistics, length (2026-11-04, about 21:30) | Separate AI instance, briefed with the files only, no heavy commands while Campaign B ran | Done (section F below) |

The reviewer read code, protocols, results and the manuscript sources and ran no heavy command.
It reproduced from the result files: 24/20 detections, 5/1 discordant episodes, McNemar
p = 0.219, the 9.57-point bound, 19.8 and 8.75, the bootstrap interval [-1.4, +10.3], the AUROCs,
HP1's 0.68 points against a 1.6-point bound, the sparse-strata errors of 44/11/35 points, the
fixed-threshold ranges and the sensitivity table. It found Lemma 1, Theorem 1/1', Proposition 2
(including several labels arriving at once), the block bound and Propositions 5-6 correct as
stated for the implemented order of operations, and confirmed that the count of normal windows
equals the number of applied updates in the evaluation.

## Findings and dispositions

### A. Theory

| # | Severity | Finding | Verified | Disposition |
|---|---|---|---|---|
| A1 | Major | "An alarm storm lasts at most 57 windows" drops Proposition 6's restriction to normal windows; with an undetermined window in every stretch of H+1 no feedback arrives and an alarm run is unbounded (glm-5.1/B: 227 of 2,880 TEST windows determined) | Yes | Statement restricted to runs of normal windows everywhere (PROOFS_V2 section 6, paper section 5 and appendix A, results, portfolio); the sparse-stream caveat added |
| A2 | Minor | The bias mechanism was backwards: under-alarming after a quieter shift pushes the rate down; an upward finite-stream error means `tau_T > tau_0` | Yes | Rewritten from the telescoping identity |
| A3 | Minor | Proposition 3's tightness needs `tau_0 = lo`, which `fit` never produces; the implemented start lies in `[lo + B/4, hi - B/4]` | Yes | Tightness stated for arbitrary starts; the implementation's constant (42.25 instead of 54.75 at the defaults) added with a property test; `guarantee.py` reports both per stream |
| A4 | Minor | Silences do have a bound (1,100 normal windows); the old `55/K` survived next to `54.75/K`; 45.8 points at K = 120 is weak, not vacuous | Yes | Silence bound added, proved and tested at its attaining sequence; constants and wording fixed |
| A5 | Minor | Tests re-implement the loop instead of driving `Detector`; Proposition 5's upward bound untested (the test asserted the reverse); the storm test never starts at the floor; the delay test used only the v0.1 constant and finite scores | Yes | New tests: through `Detector.update` with an adaptive adversary; both directions of Proposition 5 with exact update counts; storm and silence bounds at their attaining sequences; delays with Theorem 1', NaN and infinite scores, random starts |

### B. Spread theory

| # | Severity | Finding | Verified | Disposition |
|---|---|---|---|---|
| B6 | Major | Propositions 7 and 8 contradicted each other: the simulated body stretch is a one-parameter path on which the exact p95 rises strictly, so Proposition 7 applies; the "lead" compared 25% relative rises (sensitivity), not information; 3.7% is a maximum over five models, not a bound | Yes (p95 +0.6% by t = 0.1 while the spread rises 23%) | Section 9 and paper section 5.2 rewritten: exact information can differ only along a stress the p95 does not register (disjoint classes); with overlapping classes the question is efficiency; "two factors" dropped |
| B7 | Minor | The condition is `0.05 < pi < 0.10`, not `pi >= 0.05`; the closed form needs disjoint supports, and no test checked it | Yes | Condition fixed; closed form tested on disjoint uniform classes; strict rise of the p95 on the simulated path tested |
| B8 | Minor | "Only body-first degradation lets the spread lead" holds only for exact quantiles: at 50 and 200 requests, tail growth puts the spread first in 20% and 26% of ramps against 6% and 23% for body stretch | Yes | Claim restricted to exact quantiles; the small-window observation stated |

### C. Statistics

| # | Severity | Finding | Verified | Disposition |
|---|---|---|---|---|
| C9 | Major | The co-primary Clopper-Pearson bound treats 107 episodes from 22 stratum-days as independent; 3 of the 5 forecast-only episodes fall on one day (deepseek, 2026-08-17); the day bootstrap of the gain reaches +10.3; one more forecast-only episode gives a bound of 10.8% | Yes | Registered result kept and qualified as "if episodes are independent"; post-hoc cluster-robust bounds added (design effect and cluster bootstrap, by stratum-day and by calendar day) and reported beside it; headline wording changed in every document (`PROTOCOL_P` deviation P2) |
| C10 | Major | RQ1 asks about a fixed false-alarm rate, but per-run tracking realised 3.20% and 3.00%; under chained tracking (about 4.95%) SIT-level detects more than SIT-forecast in deepseek (23 against 20) | Yes | Chained-tracking comparison added to the results as a robustness check; "ahead in every run" restricted to per-run tracking |
| C11 | Minor | The per-stratum equivalence ignored the registered Holm correction across strata | Yes | `analyze.py` now applies it; the pooled co-primary is unaffected |
| C12 | Minor | Clustering by stratum-day rather than calendar day; GBT reported at seed 0 only; `guarantee.py` cited but missing; `baselines.py` changed after the TEST read without a deviation entry; analysis outputs older than the regenerated per-stratum files | Yes | Calendar-day clustering added; all ten GBT seeds reported; `guarantee.py` written and run; deviation P2 logged; analysis regenerated from the committed outputs |

### D. Spot checks

| # | Severity | Finding | Verified | Disposition |
|---|---|---|---|---|
| D13 | Minor | "Every detector at 5.0%" is wrong: CUSUM 4.35%, Page-Hinkley 4.79% | Yes | "4.4-5.0%" |
| D14 | Minor | z-score Holm p is 0.145, not 0.15 | Yes | 0.14 |
| D15 | Minor | HP1 was registered for each stratum and fails in 3 of 4; "0-36%" holds only at alpha = 0.05 (64% at alpha = 0.2) | Yes | "HP1 is not supported as registered"; ranges by alpha |

### F. Final manuscript review

The reviewer resolved every `\res` macro in sections 00-09 and traced the headline numbers of all
three production traces, the coding agent's 60 s and SLO runs, and the guarantee, theory,
diffusion, benchmark and spread-pairing macros to the committed files; all matched. Its findings
concerned what the numbers were said to mean.

| # | Severity | Finding | Verified | Disposition |
|---|---|---|---|---|
| F1 | Major | The text said no analysis reproduced Model A's 8-to-0 split, but the registered chained-tracking analysis gives 9 to 0 | Yes | Reported wherever the split is (introduction, results, RESULTS_V2, README, limitations); the claim narrowed to the SLO and window sensitivity analyses, with chained tracking named as equally uncalibrated on 49 normal windows |
| F2 | Major | "Tracking held ... while fixed thresholds reached 68%" set a chained-tracking result on one stream against a fixed-threshold maximum from another; the maximum also counted native default thresholds as "fixed on the preceding days" | Yes | "Chained tracking" named; fixed thresholds restricted to split-conformal and PAC in `make_tables_v2.py` (coding agent 99% becomes 98%); both directions of the failure given (0.1% to 98%) with each stratum's size |
| F3 | Major | "The spread alone" is SIT-spread as selected on CAL-A, an EWMA of the spread; FreeInference chose the heaviest smoothing, so its loss to the p95 threshold may come from smoothing | Yes | The method section states the grid and the selections; the post-hoc pairing was repeated with an unsmoothed current-window p90-p75 spread (`spread_raw.py`, table `tab:spread-raw`) |
| F4 | Major | Day-level dependence qualified FreeInference's headline but not the coding agent's, whose model-day bound is worse (12.0 bootstrap, 20.2 design effect) | Yes | Abstract, introduction, results, discussion and conclusion now give the model-day bound beside the registered hour-cluster bound |
| F5 | Minor | HP1's registered verdict was never stated, and HP/HB labels were undefined in the main text | Yes | HP1 stated as not supported as registered (held in 9 of 17 production strata: every one with 618 or more normal windows, none with 120 or fewer); hypotheses defined in section 6 |
| F6 | Minor | The model-day bootstrap was called protocol-reported, but PROTOCOL_P3 says "by day"; several post-hoc items were unlabelled | Partly (the protocol's "by day" is ambiguous) | Both day clusterings shown, with the ambiguity stated (calendar day 5.6, model-day 12.0); chained comparisons on FreeInference and BurstGPT and the day table labelled post hoc |
| F7 | Minor | "Sustained degradation" is interpretation: Model A's Friday had the week's fastest median call and longest prompts | Yes | "Mostly in breach" throughout; that the service or the mix of calls may explain it is stated |
| F8 | Minor | The episode-length support had no contrast (on the rehearsal every outcome's median is one window) | Yes | Dropped from the manuscript; RESULTS_V2 gives medians and calls the pattern weak |
| F9 | Minor | "Powered for the main test" contradicts PROTOCOL_B's own power table | Yes | "Sized for the equivalence bound" |
| F10 | Minor | Macro meanings: GHFixedFAMax from a native threshold; GHWeekendTraffic from calls, not archive sizes; FreeInference's day range omitted the stratum-day bootstrap (9.8) | Yes | Fixed in code and text; range now 9.8-12.1 |
| F11 | Minor | Section 6 omitted the ICC's truncation at zero, the non-integer effective counts and the bootstrap's behaviour with no events or few clusters | Yes | All three stated; "showed no correlation" became "estimated at zero" |
| F12 | Minor | Wording beyond the evidence: "explains why"; "the testbed's contention is closer to a scale slowdown" (v0.1's exploratory count had the spread first 17 times and the p95 10); "idle host" for a benchmark that overlapped another job (load average 1.19); "no conclusion about rates changed" for a decision-share measurement | Yes | "Suggests"; the scale-slowdown claim removed (HB4 tests it); benchmarks re-run alone on the host after Campaign B chunk 4; the rates claim removed |
| F13 | Minor | One GBT seed of ten beat SIT-forecast (26 against 12, p = 0.034), unreported in the main text | Yes | Reported |
| F14 | Nit | PROTOCOL_P3 was committed at 17:35:29, not 17:35:30 (GitHub received it at 17:35:30) | Yes | Fixed in the paper and the docs |
| F15 | Nit | At 50 requests the spread crosses first in 6% of body-stretch ramps against 20% under tail growth, not "about as often" | Yes | "More often under tail growth" |
| F16 | Nit | At K = 1,095 the bound equals 5 points | Yes | Fixed |
| F17 | Nit | Model A's 60 s windows hold 250-345 calls, not "about 150" | Yes | "From 20 to a few hundred" |
| F18 | Nit | Stale docs: six strata and 450 restores (now 8 and 924), 45.8 (45.6 with the sharpened constant), 68% (67%), "three" episodes on one day (four by calendar day) | Yes | Fixed |
| F19 | Nit | "SIT" is never introduced | Yes | Introduced in section 1 (a name, not an acronym) |
| F20 | Nit | The guarantee figures are SIT-forecast's tracker; Model B's mean length covers eligible episodes only | Yes | Wording fixed |
| F21 | Nit | A few numbers typed by hand | Partly | Per-run rates, cluster counts and the development fill rate are now macros; development facts quoted from protocols are marked as such; the reproducibility claim narrowed accordingly |
| Length | -- | The main text ran to 14 pages | -- | The guarantee paragraph and figure moved to appendix C, the systems subsection and the implementation paragraph shortened, the episode-length sentences dropped |

### G. Outside review of the 23:10 draft (shared by the owner, 2026-11-04 23:54)

| # | Severity | Finding | Verified | Disposition |
|---|---|---|---|---|
| G1 | Critical | Campaign B's numbers and two tables were still placeholders | Yes (the campaign was running) | Filled from the registered analysis after the last run; abstract, introduction, discussion and conclusion updated |
| G2 | Major | "Equivalence" reads as unconditional; the evidence excludes a 10-point gain only under stated dependence assumptions and never a smaller one | Yes | Section 6 defines "equivalence shown" as exactly that; the coding-agent headings now say "a 10-point gain excluded under the registered rule"; the discussion says no analysis excludes a gain below 10 points |
| G3 | Major | Section 5.2 said any spread alarm can be replicated by a threshold on the p95; that needs the spread to be monotone in the p95 along the path, otherwise only a threshold on a transformed p95 replicates it | Yes | Corrected in the paper and in `PROOFS_V2.md` section 9, with a proof; listed for human checking |
| G4 | Major | Statistical SLOs, end-to-end latency on two traces and no GPU run limit production relevance | Yes (already stated) | No change beyond the existing limitations |
| G5 | Submission | The TMLR PDF and any reviewer-facing code must be anonymous | Yes | The TMLR build replaces the repository link and hides the authors; `scripts/release/anonymous_supplement.sh` builds an anonymized code archive; release checklist item 11 |
| G6 | Submission | AI reviews do not replace human verification of the mathematics and the analyses | Yes | Release checklist item 13 and the questions below |
| G7 | Venue | *Performance Evaluation* is a natural specialist fit | Yes (its scope names monitoring, measurement, workload characterization and statistical analysis) | TMLR stays the first choice (no fee, journal, double-blind, judges claims against evidence); *Performance Evaluation* added as the first fallback (checklist item 14) |

### H. Final check of the Campaign B integration (2026-11-05, about 01:10)

An separate AI instance recomputed every Campaign B number from the result files, including
the sensitivity runs and the HB4 counts; all 41 uses in the main text matched, and the anonymous
PDF held no names, emails or repository link.

| # | Severity | Finding | Verified | Disposition |
|---|---|---|---|---|
| H1 | Major | HB3's Holm correction ran over nine comparisons; PROTOCOL_B registers the eight besides SIT-level | Yes | Recomputed over eight (deviation C3); static threshold Holm p = 0.047 (0.0625 over nine) |
| H2 | Major | "SIT-forecast detected more than the static threshold" stood beside Holm p = 0.06 | Yes | Resolved by H1, with both values reported |
| H3 | Major | The inconclusive gain was blamed on the episode shortfall; four forecast-only episodes would leave the bound above 10 even at the projected 56 | Yes | Abstract, introduction, discussion, README and summary now attribute it to the forecast-only episodes |
| H4 | Minor | The README's low-power limitation described Campaign A as if it were the whole testbed | Yes | Scoped to Campaign A, with Campaign B's numbers beside it |
| H5 | Minor | "The spread did not move first" overstates a non-rejection | Yes | "Was not first more often than the p95" |
| H6 | Minor | Two of three registered SLO sensitivity analyses exclude a 10-point gain on the testbed, but only the results said so | Yes | Added to the discussion and the summary |
| H7 | Nit | HB5 "fewer than 1%" against the protocol's "at most 1%"; a hard-coded episode count; the chained-tracking reversal stated generally | Yes | Fixed |

## Questions only a human expert can settle **[human]**

1. Whether the selective-feedback range lemma is already folklore in online learning or conformal
   prediction.
2. Whether post-hoc cluster-robust analyses may qualify a registered conclusion, and the right
   wording when they do.
3. Whether per-run tracking was a sound primary operating point for RQ1, given that it realises
   about 3% rather than 5% on the production stream.
4. The derivations of sections 2-6 and 9 of `docs/PROOFS_V2.md`, line by line.
5. Whether a per-model split that appears at the registered setting (and under the registered
   chained-tracking analysis) but in no SLO or window sensitivity analysis belongs in the
   abstract at all, or only in the results.
6. Which clustering PROTOCOL_P3's "bootstrap by day" should be read as (calendar day or model
   and day), given that the two give 5.6 and 12.0 points.
7. The corrected spread proposition (`PROOFS_V2.md` section 9, paper section 5.2): whether the
   monotonicity of the spread in the p95 holds along the body-stretch path of the overlapping
   mixture, so that a single p95 threshold replicates a spread alarm there too.

## Final pass (2026-11-06): three AI review passes of Study P4 and the revised manuscript

Three AI instances, briefed only with the files and the questions (not with the author's
conclusions), reviewed the work of the final pass from six perspectives: (H) statistics and
experimental design; (I) mathematics, code and systems; (J) a TMLR referee and a practitioner who
runs latency monitoring. **These are AI reviews, not independent human peer review.** They found
that the first write-up of Study P4 overstated it; every finding below was checked against the
data before it was acted on, and each is fixed in commits `4467962` and later unless marked.

| ID | Finding (verified) | Disposition |
|---|---|---|
| H1, J2 | 47% and 57% of the two DeepSeek streams' TEST requests carry no TTFT (21% in two more), against 3-18% on development days; unreported; correlated with the busiest stream's breach share (Spearman 0.62) | Disclosed in the paper, protocol (D3) and data docs; the comparison on stream-days with at most 10% missing: 7 to 4 of 290 |
| H2, J3 | The window sizes quoted for TEST were development figures; TEST medians are 33 to 1,584 | Macros now computed from TEST windows; claims about "the regime" restricted to the busiest stream |
| J1 | Both forecasters were at or below chance level on the three streams with 873 of 982 episodes | Assay table extended to P4; the abstract, introduction, discussion and conclusion now say the registered null is about these detectors |
| H4 | The spread-only detector beat SIT-forecast (HP3, Holm p 0.03, fragile) and, in the busiest stream, caught 42.8% vs SIT-level's 18.8% | Reported as exploratory; headline claims limited to "adding the spread to a level forecaster"; spread pairings extended to P4 |
| H5, I1 | The crossing-order analysis counted the onset window and looked into earlier episodes, so "p95 first" was an artefact | Rewritten with six categories; corrected: 87 vs 111 (p 0.10); 60 s version added with its caveat |
| H3, I2, I5 | The day-level bound needs identically distributed days; the final-time form covers only the observed days; the module's docstring overstated validity | Deviation D2 widened; counterexample added to `day_level_checks.py` (running bound fails, final-time form holds); docstrings corrected, computation unchanged; MATH_REPORT corrected |
| H9, I6 | The chained-tracking day bound has no guarantee | Shown as descriptive, without a bound |
| J4 | "In every production stratum the selection gave both the same configuration" was false on P4 | Corrected; matched-configuration check added (Qwen3: 4 to 14 becomes 6 to 13) |
| J7 | HP4-1 is implied by Theorem 1 in five of six strata | Stated |
| H7, J6 | Sensitivity text was written before the 60 s run finished; some macros were missing | Rewritten from the results (episode bound 2.3-4.8 in all; day bound 9.3, 10.6, 8.8) |
| H8, I8, I9, I11 | D2 absent from the paper; D1's printed counts not stated; the development read held TEST-day TTFTs of a straddling row group in memory; the guard checked only the commit; no lookback before day 282 | Disclosed as D3 and in the paper's protocol appendix |
| H10 | The push time was not evidenced | The local reflog records the push at 10:03:22, 8 s before the TEST read; stated as such |
| H11 | The strata rule could not be audited | Probe scripts and count tables archived; `chutes_strata_rule.py` reproduces the six strata |
| H12, H13 | The HP4-3 sign test is co-primary, not secondary; paired lead times unreported | Corrected; reported |
| H14 | "Independent deployment" asserted; the trace's publishers overlap FreeInference's | Qualified in the paper |
| I3, I4 | The benchmark would have crashed and measured its own instrumentation | Fixed before it ran: separate timing and memory passes |
| I7 | MATH_REPORT result B needs the SLO below the slow class's support | Condition and counterexample added |
| I10 | The matched-rate margin ignores the tracker's clipping | Stated as a limit |
| I12 | Digests hash Parquet bytes, which depend on library versions | Noted; not changed |
| J8, J9, J10 | P4 not propagated to several sections; revision-history phrases; table header, legends, empty appendix headings | Fixed |
| J11-J13 | The "static" detector is a tracked threshold; operator units missing; no burn-rate or load baselines | Explained; operator units reported; missing baselines stated as a limitation |
| J5 | AI provenance against TMLR's expectation that ideas, claims and results are human-sourced | Not fixable by the AI; `docs/TMLR_READINESS.md`, `docs/SIGNOFF.md` |
