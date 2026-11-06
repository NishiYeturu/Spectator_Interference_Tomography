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

## 6. Final pass (2026-11-06): estimands, multiplicity, power, matched rates and Study P4

Added after the external review that scored v0.2 at 8.5/10 and the final directive. Everything in
this section is post hoc except HP4-1 to HP4-3, which `docs/PROTOCOL_P4.md` registered.

### 6.1 Estimands

| Analysis | Unit | Estimand | Population it speaks to | Assumption | Status |
|---|---|---|---|---|---|
| HP2/HB2/HP4-2, exact McNemar | Eligible episode | P(only F detects early) - P(only L detects early), the gain in early recall | Episodes of the observed TEST period | Independent episodes (the test conditions on the discordant pairs) | Registered |
| Co-primary equivalence bound | Eligible episode | P(only F), which caps the gain | Same | Independent episodes | Registered |
| First episode per run | A run's first eligible episode | P(only F) among first episodes | Runs of the TEST period | Independent runs | Registered secondary |
| HP4-3 day-level bound | TEST day | theta = E[p_d], p_d a day's share of episodes detected only by F | A new day of the same platform | Independent days sharing the mean theta; nothing within a day | Registered (P4 only) |
| Kish, cluster bootstrap, cluster-robust, Hoeffding | Run, day or hour cluster | P(only F) | TEST period, allowing within-cluster dependence | As labelled in `experiments/dependence.py` | Post hoc |
| Matched false-alarm rates | Eligible episode | Gain at equal realized rates | TEST period | Oracle shift of thresholds on TEST labels | Post hoc |
| HP1/HP4-1 | Normal TEST window | Realized false-alarm rate minus target, per stratum | The stratum's TEST period | None for chained tracking beyond Theorem 1's | Registered |
| HB4 / crossing order | Disturbance (testbed) or eligible episode (P4) | Which of spread and p95 leaves its normal range first | The observed disturbances or episodes | Sign test treats them as independent | HB4 registered; P4 exploratory |

**Within-trace versus out-of-day claims.** Every registered episode-level bound is about an episode
drawn from the observed TEST period. Only HP4-3 speaks to a new day, and only on the one-year trace
(43 days, 9.6 points, just inside the 10-point margin), and only if days are exchangeable, which
the TEST period questions (episodes per day fall over the period; the share of requests without a
TTFT varies from 0 to 91% of a stream's day). The final-time form of the bound, valid for
independent days with different means, also gives 9.6 but speaks only for the average of the 43
observed days. In the registered sensitivity analyses the day-level bound is 9.3 (SLO rule 0.8),
10.6 (0.95, not below the margin) and 8.8 (60 s windows); the episode-level bound is 3.1, 4.8 and
2.3 points. For the three smaller traces no
coverage-keeping day-level bound excludes 10 points (section 2), so nothing is claimed about a new
day there. No result speaks to a new deployment.

### 6.2 Small and unequal clusters, alternative blocking

- P4's TEST days hold 11 to 33 eligible episodes (median 24). The day-level bound weights days
  equally whatever their size; its coverage simulation used the TEST days' own sizes.
- P4's episode-level bound is insensitive to the blocking: stratum-day clusters (173; ICC 0.02,
  design effect 1.18) give 3.8 (Kish) and 3.5 (bootstrap) points, calendar days (43; ICC 0.00)
  3.7 and 3.4, against 3.7 under independence.
- The day-level bound in reverse time order and in its final-time form, which is valid for
  independent days with different means (by the inequality of arithmetic and geometric means and
  Markov's inequality) but covers only the observed days' average, is 9.6 points both times;
  separately written code reproduces 9.6 (`experiments/production/day_level_checks.py`; it uses
  the same arithmetic, so it is a weak check).
- Coverage of the registered bound at a true share of exactly 10 points, 4,000 replications per
  setting with the TEST days' sizes: identical days with intra-day correlation 0.1 (0.0% false
  exclusions) and 0.3 (0.1%), all-or-nothing days (4.3%, the closest to the level), trends from 0
  to 20 points and back (0.0%), the share on five whole days (0.2%). The final-time form was at
  most 1.0%. With 70% quiet days followed by a block of high days the registered (running) bound
  wrongly excluded the 10-point average in 100% of replications and the final-time form in 0%: the
  registered bound needs identically distributed days. Not covered: dependence between days. The
  chained-tracking day bound has no guarantee at all, because chained tracking carries its
  threshold across days; it is reported as descriptive only.
- **The TEST period's data shift** (found by the final AI review pass). Requests without a TTFT,
  which the registered rule excludes from the windows, were 47% and 57% of TEST requests in the two
  DeepSeek streams and 21% in two others (1-14% and 3-37% in their development splits); in the
  busiest stream the daily missing share rose with the daily share of breached windows (Spearman
  0.62, p < 0.001). Restricted to stream-days with at most 10% missing, the primary comparison is 7
  to 4 of 290 episodes (bound 4.5); at most 20%, 16 to 15 of 539 (4.5). TEST windows held medians of
  33 to 1,584 requests by stream (the protocol's 290-2,971 were development figures); only the
  busiest stream is mostly above 1,000. In the three busiest streams 37-75% of determined TEST
  windows were in breach, against 10% of TRAIN windows by construction.
- **Assay** (`experiments/review_checks.py sensitivity`, now with the one-year trace): in the three
  streams holding 873 of the 982 episodes both forecasters' early recall was at or below the level
  that independent alarms at their realized rates would reach (busiest stream 20.2% and 18.8%
  against 23.1% and 22.8%). The registered comparison is between two detectors that did not
  anticipate those episodes.
- The earlier sources' small-cluster problems are unchanged (section 2): BurstGPT's 24 episodes,
  the coding agent's three TEST days.

### 6.3 Matched false-alarm rates (`experiments/matched_fa.py`)

Per-run tracking realized 0.0-32.7% false alarms across strata at a 5% target, and the two
forecasters' rates differ slightly within a stratum. Shifting each forecaster's tracked threshold
so that both have the same realized rate on each stratum's normal TEST windows (an oracle):

| Source | Registered (only F / only L) | Matched at the mean of the two rates | Matched at exactly 5% |
|---|---|---|---|
| Campaign B | 4 / 1 | 4 / 1 | 2 / 3 |
| FreeInference | 5 / 1 | 3 / 1 | 6 / 0 (p 0.03) |
| BurstGPT | 0 / 3 | 1 / 2 | 0 / 0 |
| Coding agent | 12 / 6 | 15 / 6 (p 0.08) | 4 / 6 |
| One-year trace | 26 / 28 | 23 / 24 | 18 / 22 |

One of the ten matched comparisons is nominally significant (FreeInference at exactly 5%, which
moves its streams far from their registered operating points), none after Holm correction over
the ten (adjusted p 0.3). No conclusion of the paper changes. Limits: the shifted margin ignores
windows where the registered tracker had a score above its threshold but raised no alarm (in one
sparse FreeInference stratum this turned its single episode from detected by neither to detected
by both, without changing any discordant count), and exactly 5% cannot be reached in strata with
very few normal windows.

### 6.4 Multiplicity audit

| Family | Tests | Correction | Significant |
|---|---|---|---|
| Primary comparison, one per source (5) | 5 | None across sources (each source is its own registered study; they are never pooled) | None (smallest p 0.22); Bonferroni over five would not change that |
| Coding agent per model | 2 | Holm (registered) | Model A, 8 to 0, Holm p 0.02 |
| One-year trace per stratum | 6 | Holm (registered secondary) | None (smallest Holm p 0.19, favouring SIT-level) |
| SIT-forecast against the other detectors (HP3/HB3), per source | 8-9 | Holm (registered) | One-year trace: worse than the static threshold, GBT and the spread-only detector (Holm p 0.03, but its bootstrap interval for the difference, -8.9 to 0.2 points, reaches zero: fragile), better than Page-Hinkley; earlier sources as reported |
| HP4-3 | 1 bound (part a) + 1 sign test (part b), both registered as co-primary parts | None between the two parts (moot: neither indicates a gain) | Bound concluded (9.6); sign test p 0.68 |
| Registered sensitivity analyses | 3-4 per source | Not decision tests | Reported as such |
| Post hoc: matched rates | 10 | Holm, applied here | None |
| Post hoc: crossing order on P4 | 1 | -- | Corrected definition: spread earlier 87, p95 earlier 111 of 198 where both crossed (p 0.10). A first version, which counted the onset window, reported p < 0.001 in favour of the p95; that was an artefact |

The only significant registered result in favour of the spread is the coding agent's Model A, 8
to 0, on a stream whose detectors barely anticipated breaches (section 4) and whose realized false
alarms were 26.5% and 32.7% under per-run tracking. The matched-rate check was run per source, not
per model: pooled over the coding agent's two models it gives 15 to 6 at matched mean rates
(p 0.08) and 4 to 6 at exactly 5%. No other registered comparison of SIT-forecast with SIT-level
is significant. In the HP3 families SIT-forecast beat some weaker detectors (Page-Hinkley among
them) and, on the one-year trace, lost to the static threshold, GBT and the spread-only detector.

### 6.5 How informative each comparison could be (`experiments/power_sources.py`)

Under each source's own assumption of independent episodes, with the observed only-L share:

| Source | Eligible | Only-F episodes that still exclude 10 points | P(exclude 10 points if the spread adds nothing) | Gain detectable with 80% power |
|---|---|---|---|---|
| Campaign B | 45 | 0 | 0.36 | 22 points |
| FreeInference | 107 | 5 | 1.00 | 9 points |
| BurstGPT | 24 | none | 0.00 | 50 points |
| Coding agent | 294 | 20 | 1.00 | 6 points |
| One-year trace | 982 | 82 | 1.00 | 3 points |

So Campaign B and BurstGPT could not have excluded a 10-point gain even with no effect, and could
detect only very large gains; the one-year trace could detect a 3-point gain with 80% power and
found none. For the day-level analysis, the design simulation gave probabilities of concluding of
1.00, 0.99, 0.88 and 0.03 at true shares of 0, 1, 2 and 5 points; the observed share was 2.7.

### 6.6 What remains for a human statistician (added)

- Whether HP4-3's estimand (days of one platform as exchangeable draws) is the right
  generalization target, and whether the result, 9.6 against a margin of 10, should be read as a
  conclusion or as borderline.
- Whether the crossing-order description and the matched-rate oracle add anything a reviewer
  would accept, or should be dropped.
- Whether the one-year trace's registered comparison is informative at all, given that both
  forecasters were at chance level where most episodes were, and how much weight the exploratory
  spread-only result in its busiest stream deserves.
