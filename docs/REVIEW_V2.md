# Internal review of v0.2 (reviews A-E)

These are internal checks by AI systems, not peer review. Each finding was verified against the
repository before it was acted on; where a reviewer was wrong or overstated, the disposition says
so. Items marked **[human]** need a human expert and are repeated in the release checklist.

| Review | Scope | Reviewer | Status |
|---|---|---|---|
| A | Theory: Lemma 1, Theorem 1/1', Propositions 2-6, their tests | Independent AI subagent, briefed with the files only | Done (this file) |
| B | Spread theory: Propositions 7-8, mixture computations | Same | Done |
| C | Statistics of the production studies | Same | Done |
| D | Spot checks of every number in `docs/RESULTS_V2.md` against the result files | Same | Done |
| E | Provenance: registration times against data reads | Author's own audit (`docs/CHANGES_V2.md`) | Done |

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

## Questions only a human expert can settle **[human]**

1. Whether the selective-feedback range lemma is already folklore in online learning or conformal
   prediction.
2. Whether post-hoc cluster-robust analyses may qualify a registered conclusion, and the right
   wording when they do.
3. Whether per-run tracking was a sound primary operating point for RQ1, given that it realises
   about 3% rather than 5% on the production stream.
4. The derivations of sections 2-6 and 9 of `docs/PROOFS_V2.md`, line by line.
