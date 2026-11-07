# v0.3: what changed from v0.2 and why

v0.2 (`paper/v2/`) is kept unchanged. v0.3 revises it after the first wave of the internal AI
review board (`docs/reviews/07-probability-statistics.md`, `docs/reviews/08-systems-research.md`;
AI reviewers, not peer review). No registered result changes; what changes is how the abstract,
the introduction, the discussion and the conclusion summarize them, and which caveats travel
with the summaries. Every number below is from a committed, generated table.

| Where | v0.2 said | v0.3 says | Source |
|---|---|---|---|
| Abstract, introduction | "adding the spread never brought a detectable gain" | no detectable gain, with the gain each design could detect at 80% power (3 to 50 points) | `paper/generated/v2_power.tex` |
| Abstract | led with "a gain of 10 percentage points is excluded per episode" on the one-year trace | the exclusion assumes independent episodes and compares two forecasters at chance level on the main streams; it no longer leads | `v2_hp2.tex`, `v2_assay.tex` |
| Abstract, discussion | the forecasters were compared "at the same false-alarm target"; matching the realized rates "changed no conclusion" | compared at equal targets, not rates (realized 0 to 33% at a 5% target); matching at exactly 5% changes FreeInference to 6 against 0 ($p$ = 0.03, uncorrected; bound 10.8), so its 10-point exclusion does not survive matching | `v2_matched_fa.tex` |
| Discussion | per-run tracking's guarantee not discussed for the primary setting | the per-run bound is vacuous on Campaign B and allows up to 44 points on FreeInference's densest stream (daily restarts) | `results/production/guarantee/summary.json` |
| Abstract, introduction, conclusion | the busiest-stream spread result reported alone | reported with the pooled result (the spread-only detector caught fewer breaches early than the p95 threshold on every production trace but the coding agent's; one-year: 73 against 190) and named as the p90-p50 spread selected on development data | `v2_spread_static.tex`, `07_results.tex` |
| Introduction, conclusion | "tracking kept every detector near its target on dense streams" | and missed its target on sparse streams: the registered calibration hypothesis failed in 8 of 17 strata | `numbers_v2.tex` (HPOneAllHeld) |
| Conclusion | "What we can recommend is the calibration layer" | tracking is not recommended over periodic re-fitting, which was never compared | review 08, defect 4 |
| Figure 1 caption, discussion | 95% cluster-bootstrap intervals | flagged: the paper's own coverage simulation finds this method falsely excluding the true value in 23-48% of replications (worst simulated dependence per source) | `results/dependence/coverage.csv` |
| Evidence section | dependence analyses "for every source" | for every source but the one-year trace, with the reasons its clustered values and day-level bound are weaker | review 08, defect 5 |

Done since: an appendix on the monitoring platform reported only as a descriptive engineering
pilot (appendix F; review 08, R8), whose benchmark figures come from the third harness and whose
E1 paragraph says that the gateway's own delay is inside the measured TTFT (review 04); and a claims
trace for v0.3 (`python -m experiments.claims_v3 --check` writes `paper/v3/CLAIMS.md` and fails on
any result macro, `\res` or `\resp`, without a generated definition; numbers written in the text as
literals are not traced by it, and CLAIMS.md says which kinds there are; corrected 2026-11-07 after
final review 07, which found this sentence claiming more).

Done on 2026-11-07: the missing-TTFT sensitivity analysis of the one-year trace (review 07, item
3; review 08, R3), post hoc, in section 7, in two readings. First
(`results/production/chutes/test-missing-deadline/`, macros `CUMD*`): requests without a TTFT
enter every window as 120 s TTFTs, which raises the breached TEST windows from 27.3% to 47.6%, and
SIT-forecast detects fewer episodes early than SIT-level (23 against 46 of 1,129; McNemar
p = 0.008); final review 07 showed that this reading also changes the forecasters' features (a
window's p90-p75 spread is zero once about a quarter of its requests lack a TTFT). Second, after
that review (`results/production/chutes/test-missing-labels/`, macros `CUML*`): the detectors as
registered, on measured TTFTs, scored against the first reading's truth; its decisions equal the
registered run's on every TEST window compared and its episodes equal the first reading's
(`consistency.json`); 12 against 15 of the same 1,129 (McNemar p = 0.70; bound 1.7 points per
episode, 8.0 with days as the units). No gain from the spread under either reading; the first
reading's deficit came from the imputed data the detectors saw. Counting a missing TTFT as
infinitely slow was not run.

Also after final review 07: Table `tab:perrun` in section 7 gives, for every stratum of every
source, the bound of Theorem 1' for the chained tracker and for per-run tracking (a fresh tracker
each TEST day, the registered primary setting) beside the realized rates; the one-year trace's
rows come from a post hoc run of the guarantee study (`results/production/guarantee-chutes/`).

Still open (listed in `docs/reviews/REVIEW_BOARD.md`): adding the one-year trace to the coverage
simulation, and tracking against a re-fitting baseline (review 08, R4).
