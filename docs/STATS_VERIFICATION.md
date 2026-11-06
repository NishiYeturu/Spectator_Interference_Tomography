# Statistical verification report (v0.2 remediation)

Artifact D of the remediation. Every check below was run by an AI system: the one that did the
analyses, separate AI review instances briefed with the files, and code written separately from
the library. None of it is independent human verification; `docs/AUTHOR_CHECKLIST.md` section 3
lists what a statistician should read. Nothing here replaces a registered result; each post-hoc
analysis is labelled as such in the paper.

## 1. Levels of verification

| Level | What it shows | Status |
|---|---|---|
| Arithmetic | Every reported test statistic and bound follows from its counts | Recomputed: the Clopper-Pearson bounds 19.2, 9.6, 11.7, 6.5, 18.7, 4.1, 5.2 and the exact McNemar/sign p values 0.38, 0.22, 0.25, 0.24, 0.008, 0.75, 0.33 (review E); known-answer tests in `tests/test_dependence.py` (for example `cp_upper(4, 45) = 0.19197`) |
| Regeneration | Every table and macro follows from the committed per-episode results | `python -m experiments.make_tables_v2`; `tests/test_reproduce_analyses.py`; CI job `reproduce-authoring` (byte for byte in the authoring environment) |
| Reproduction from raw data | The registered pipeline, re-run from raw logs and traces, gives the committed files; separate code agrees | `experiments/reverify/rerun.py` (every file of Campaign B and the three production traces: identical in the authoring environment, every decision and all 1,183 macros and 28 tables identical with the newest libraries); `experiments/reverify/campaign_b.py` (SLO, all 980 TEST windows, episodes, paired counts, McNemar p and bound match exactly with separate windowing, labelling and metric code); `scripts/verify_all.py` also regenerates the registered sensitivity analyses of all four sources, the coding agent's call tables from the published archives, and every post-hoc analysis, byte for byte (`docs/REMEDIATION.md` N48, N49) |
| New experiment | An independent replication on new data | None. The GPU study has not run. |

## 2. Dependence (audit F06, F07; reviews B2, B5, B6, B7)

`experiments/dependence.py` reports, for every source and cluster unit (episode, run, UTC day,
UTC hour), six bounds on P(only SIT-forecast detects), each labelled with its assumption, and a
coverage simulation with each source's own cluster sizes under three kinds of within-cluster
dependence (beta-binomial ICC 0-0.4, Markov persistence, two strata of different rates). The
remediation re-ran the simulation at 10,000 replications per setting, each setting with its own
random stream (seeded by the setting's name), and prints the tolerance (5% plus two Monte Carlo
standard errors) to two decimals.

Results at 10,000 replications per setting (tolerance 5.44%; `results/dependence/`):

| Source, unit | Bounds that keep coverage in every setting | Worst false-exclusion rate of the registered-style bounds |
|---|---|---|
| Campaign B, run | Hoeffding only (40.4 points) | CP 16.7% |
| FreeInference, run / day | Hoeffding only (30.7) | CP 29.3% / 29.2%; Kish 7.7% / 9.6% |
| FreeInference, hour | CP (9.6), Kish (9.6), Hoeffding | CP 4.9%, Kish 2.9% (hour clusters are almost all single episodes) |
| BurstGPT, run / hour | CP, Kish, Hoeffding (and the beta-binomial bound at run level); none below 10 points | - |
| Coding agent 15 s, run / day | Hoeffding only (58.9 / 74.1) | CP 62.7% / 70.0% |
| Coding agent 15 s, hour (the registered rule) | Hoeffding only (24.1) | Kish 6.4%, above the tolerance: the registered rule is slightly anticonservative under within-hour correlation |
| Coding agent 60 s, run / day | Hoeffding only (29.4 / 73.5) | CP 41.5% / 59.6% |
| Coding agent 60 s, hour | Kish (5.2), Hoeffding | Kish 5.3% |

No keep-or-fail verdict changed between the earlier 1,000-replication run (tolerance 6.38%, one
seed per analysis) and this one. At the level of days or runs no bound that keeps its coverage
excludes a 10-point gain in any source. The run took 14 minutes with a tabulated beta-binomial
likelihood (`BBTable`), which `tests/test_dependence.py` checks gives the same bound as the direct
computation.

What the simulation does not cover: dependence between clusters (it never generates any), and
kinds of within-cluster dependence other than the three simulated.

## 3. Findings of the statistics review (review B) and their resolution

| ID | Finding | Resolution |
|---|---|---|
| B1 | The "0.1% to 98%" contrast spliced two traces and attributed it to the busiest stream; the 98% is Page-Hinkley alone | Fixed-threshold failures reported per stream (`make_tables_v2.py` macros `*FixedTop*`); Page-Hinkley's drifting score disclosed |
| B2 | FreeInference's exclusion rests on independence: two of three registered sensitivity analyses fail; forecast-only episodes concentrate on one day; hour clusters are nearly singletons | All three stated in the abstract, results and discussion; day concentration p = 0.004 (within-strata permutation, diagnostic; `review_checks.py day-concentration`) |
| B3 | "Did as well" claimed equivalence from non-significance | "Not significantly worse; a 10-point deficit is not excluded"; cluster-level sign-flip tests for the wins of current-window thresholds (`review_checks.py cluster-tests`: hour-level significant, not testable at day level) |
| B4 | The SLO sensitivity analyses flip the equivalence decision; q0.8 shows the largest spread advantage | Stated, with the q0.8 effect (8 to 2, p = 0.11, bound 22.4) and the one-run basis of the 3x-quiet exclusion |
| B5 | Coverage simulation too imprecise (1,000 replications, shared seeds, tolerance printed 6.4) | Re-run at 10,000 replications with a stream per setting; tolerance to two decimals (section 2) |
| B6 | The coding agent's model-day design effect is the fixed between-model difference; its "post hoc" label was wrong | ICC 0.078 pooled, -0.007 with model fixed (`review_checks.py gh-stratified`); the table shows a day bootstrap stratified by model (11.7 over 3 and 2 days); the label corrected (a registered output, not part of the decision rule) |
| B7 | The beta-binomial bound with one episode per cluster wrongly excludes up to 8.1% | Marked in the dependence table (`review_checks.py bb-episode`) |
| B8 | HB2-lead rests on 3 non-tied pairs | Reported as uninformative (exact p 0.75) |
| B9 | Unregistered per-stratum HP3 and uncorrected counts; unlabelled post-hoc columns | Per-stratum HP3 labelled exploratory; Holm over the twelve raw-spread pairings (none significant, smallest adjusted p 0.29); the chained column marked post hoc where unregistered |
| B10 | Wording stronger than the data ("rarely helps"; first episode per stratum-day; one Friday) | Removed or qualified |
| B11 | The sketch attribution went beyond the counts | "Consistent with"; the losses persist when trained and calibrated on the variant |

## 4. Further post-hoc checks from the review passes

All in `experiments/review_checks.py` (outputs in `results/remediation/review_*.json`) unless
stated.

| Check | Result |
|---|---|
| Assay sensitivity (review E, W1) | Pre-breach/normal alarm ratio 6.4/5.7 (Campaign B), 3.2/3.2 (FreeInference dense), 3.6/3.7 (BurstGPT GPT-4), 1.3/0.7 (coding agent A), 1.3/1.4 (coding agent B); AUROC 0.69, 0.73, 0.83, 0.59, 0.61 |
| Positive control (`experiments/positive_control.py`, semi-synthetic) | A spread widening planted before every Campaign B breach, with every p95 exact, raised early recall from 48.9% to 71.1% (10 to 0, p = 0.002) at the largest widening the windows allow; +4% and +7% widenings went undetected |
| Matched configuration (review D4) | Campaign B with SIT-forecast given SIT-level's configuration: 3 to 3 (7 to 4 chained) |
| Split order (review D8) | b-04 recorded after TEST runs b-10 to b-19; SLO 4.05 s without it, 3.50 s with it |
| Look-ahead (review D11) | 1.3% of FreeInference's busiest stratum's TEST requests complete after the window that counts their TTFT |
| Efficiency by direction (review A1; `experiments/theory_v2.py`) | Scale 0.0-3.7%, location 24-63% (30-79% at n = 50) |

## 5. What remains for a human statistician

- Whether the 10-point margin and the dependence analysis are the right framing for these data,
  and whether any of the post-hoc qualifications should instead be the primary reading.
- The coverage simulation's choice of dependence models.
- Whether the coding agent's TEST period (in effect one Friday) supports any between-day claim.
