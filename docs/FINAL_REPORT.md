# Final report (v0.1)

This is v0.1's report, kept as it was. v0.2 is described in `docs/CHANGES_V2.md` and
`docs/RESULTS_V2.md`, and its remediation after an external audit in `docs/REMEDIATION.md`.

<!-- Every number in this file is generated (results/summary/numbers.csv) or quoted from a
     generated table; the evidence sections are completed after the evaluation. -->

## What was built

- **The `sit` package** (`src/sit/`, NumPy and SciPy only): a streaming early-warning detector
  that separates a score (what looks alarming) from a threshold (when to alarm) and derives its
  own delayed labels; 15 s window summaries from a bounded quantile sketch; three calibration
  rules with precisely stated guarantees (`docs/GUARANTEE.md`): split conformal (G1), PAC (G2)
  and delayed-feedback quantile tracking (G3, a bound that holds for every data sequence); the
  SIT-forecast score, its level-only ablation and the original pre-tail spread score; seven
  classical baselines under the same interface; a Prometheus histogram adapter.
- **An open LLM-serving testbed** (`scripts/cpu_testbed/`): llama.cpp serving a small model on a
  2-vCPU VM, an open-loop replay of the public Azure LLM inference trace at an exact per-run
  rate, a seeded noisy neighbor (compute or memory-bandwidth contention) that logs what it did,
  and a 1 Hz system monitor. The 28-run campaign and its two documented failed attempts are in
  `data/testbed/`.
- **A pre-registered evaluation** (`docs/PROTOCOL.md`, committed before the main experiment;
  every departure in `docs/DEVIATIONS.md`, D1-D7): time-ordered splits, an equal tuning budget
  of at most eight configurations per detector, matched calibration, exact McNemar and Wilcoxon
  tests with Holm correction, run-level bootstrap intervals, a threshold-free AUROC view, a
  descriptive event study, a public second benchmark (RCAEval RE2) and synthetic checks of the
  guarantees.
- **A reproduction pipeline** (`experiments/reproduce_all.py`): every number, table and figure
  from raw data, with a SHA-256 manifest of deterministic outputs and a `--check` mode.
- **The paper** (`paper/`): the TMLR manuscript (anonymous and preprint builds), a 4-page
  non-archival workshop version, the arXiv source bundle, and `paper/CLAIMS.md`, which traces
  every number in the text to the file it came from.
- **Reviews and release material**: two adversarial reviews (`docs/REVIEW_1.md` before results,
  `docs/REVIEW_2.md` after), an independent code review (`docs/CODE_REVIEW.md`), the venue
  analysis (`docs/VENUE.md`), the release checklist, the arXiv endorsement template and the
  career notes (`docs/CAREER.md`).

## What the evidence shows

<!-- BEGIN:report-evidence -->
Numbers are generated (`python -m experiments.fill_docs`); the paper's results section has the
full statements with intervals, and `paper/CLAIMS.md` traces each to its file.

- **The campaign ran as planned after two restarts.** 28 runs, 80,640 requests,
  79 client timeouts, 3 errors, 98 injected episodes. SLO from
  the pre-registered rule: 13.49 s (main runs); without every TRAIN window that overlaps
  logged build activity it would have been 5.70 s, without only those outside
  injected episodes 12.68 s (deviation D7).
- **H1 is supported**, as it must be: the bound of Theorem 1 holds by construction and held in
  every tracking cell. The informative part is how close the realized rates came: with the
  tracker carried across test runs, all ten detectors stayed between 5.1% and
  7.6% at a 5% target on the testbed (within 2.9 points at every level),
  and within 0.2 and 0.4 points on the two RCAEval applications.
  Thresholds fixed after calibration realized 3.0-40.1% (split conformal) on
  the testbed, and tracking restarted at every run 3.2-29.0%.
- **H2 is not supported, and the testbed could not have supported it.** At the pre-registered SLO
  the testbed's TEST runs hold 6 eligible episodes, and SIT-forecast and SIT-level
  both warned for all of them (exact McNemar p = 1.000; a discordant share up to
  45.9% remains possible); the CAL-A runs held no eligible episode, so
  hyperparameter selection fell back to grid order (deviation D3, item 13). They differed on
  0+1 of 20
  episodes at the 80th-percentile SLO and 1+0
  of 14 at the harness-free SLO, and on none of the 56
  RCAEval episodes (per-case tracking).
- **H3.** Under per-run tracking the static p95 threshold was never more than
  1 episode behind the best testbed detector at any SLO threshold
  (2 behind chained at the 80th percentile); on RCAEval Train Ticket it
  warned early for 57.1% against 37.1% for SIT-forecast
  (Holm-corrected p = 0.109 per case, 0.016 chained, the
  secondary rule).
- **H4 could not be evaluated for recall.** The transfer runs set the SLO at 71.09 s and their
  three test runs hold 1 breach episode and no eligible one; the chained tracker
  realized 0.0-14.7% false alarms on their 116 normal windows.
- **The replication set** (eight held-out runs, evaluated once with the TEST analysis's
  detectors and calibration) held 1 eligible breach episode; the chained tracker
  realized 4.2-6.2% false alarms at a 5% target (within
  2.6 points at every level). Pooled with TEST, none of the 7
  eligible episodes was discordant, and SIT-forecast warned later than SIT-level on
  3 of them and earlier on 0.
- **H5.** 36 µs per window update and 1,282 bytes of state per stream.
<!-- END:report-evidence -->

## What it does not show

The paper's section "What this does not show" is the authoritative list. In short: no GPU
serving, no real co-tenants, one host and serving stack, small models, one window length and
horizon, no deep sequence models, and no guarantee on recall or lead time. Most important: the
testbed's pre-registered test could not have come out positive. The SLO rule set the threshold
high enough (the build machine's activity in two TRAIN runs may have raised it, D7) that the
TEST runs hold only a handful of eligible breach episodes, the CAL-A runs none (so every detector
ran with the first configuration of its grid) and the transfer runs, whose threshold came from
SHIFT-CAL, none; and the no-spread forecaster already warned for every TEST episode. No testbed
setting rules out a large effect of the spread; only the exploratory public benchmark bounds it
more tightly. On the public benchmark, faults stay on until a case ends, so most episodes there
are repeated breaches during an active fault.

## Quality gates

Checked on 2026-11-04 after the last campaign run:

- **Fresh clone** of the release branch in a new environment bound to the clone's own source:
  `make lint` (ruff check and format), `make typecheck` (mypy, no issues), `make test` (132
  passed, 1 skipped; 98.27% coverage of `src/sit` against a 90% gate) and `make reproduce-smoke`
  all pass.
- **Reproduction:** `python -m experiments.reproduce_all --overhead` regenerated every result,
  table and figure from the committed raw data; a second full run with `--check` reproduced all 84
  entries of `results/MANIFEST.sha256` exactly (timings excluded).
- **Claims:** `python -m experiments.claims --check` finds 277 uses of generated numbers in the
  paper and none without a value (`paper/CLAIMS.md`); `python -m experiments.fill_docs --check`
  confirms that README, career notes and this report match `results/summary/numbers.csv`.
- **Paper:** the TMLR submission's main text ends on page 12 (limit 12) and the workshop version's
  on page 3 (limit 4); no undefined references or citations; the arXiv bundle compiles on its
  own (`make -C paper arxiv`).
- **Guarantee and reviews:** `docs/GUARANTEE.md` states Theorem 1 and Propositions 1-2 as the
  paper does (checked in both passes of review 2); every finding of both reviews has a
  disposition (`docs/REVIEW_1.md`, `docs/REVIEW_2.md`).
- **CI:** green on all three phase branches (lint, type check, tests and smoke on Python
  3.10-3.13; paper builds with the blocking length check).

## Deviations from the plan

All are dated and explained in `docs/DEVIATIONS.md`; none was made after a testbed TEST result
was computed. Five exploratory RCAEval analyses (D3 items 8-12) were added or extended after
the RCAEval results were known and are labeled exploratory in the paper. Two later D3 items,
recorded after the testbed results, change no analysis: the grid-order tie-break the selection
code always used (13) and cells added to the report after the second review (14).

| | What changed | Why |
|---|---|---|
| D1 | Added a chained variant of the tracker (threshold carried across TEST runs) | Per-run evaluation of H1 could not fail with 39-66 normal windows per TEST run |
| D2 | Testbed configuration corrected; campaign restarted | First run killed by the out-of-memory killer |
| D3 | Clarified analysis details the protocol left open; exploratory analyses | Pooling, GBT seeds in paired tests, SLO sensitivity at the primary alpha; exploratory AUROC, event studies (breach- and injection-aligned), forecaster weights, first-episode recall, discordance bound |
| D4 | Exact per-run arrival rate; transfer runs serve a second model on the same trace | A load-generator bug let rates drift up to 30%; the code trace was too bursty for this host |
| D5 | Eight held-out replication runs, analyzed alone and pooled with TEST | More episodes for the paired tests |
| D6 | Fixes from an independent code review | SLO cap guard, exclusion rule enforcement, transfer native thresholds, tie-robust Wilcoxon, Holm on lead times, time-ordered chains |
| D7 | No CPU-heavy build command during runs; drain-aware harness sensitivity; TEST analysis repeated at the harness-free SLO (post hoc) | Low-priority build commands disturbed two TRAIN runs and inflated the SLO |

## Owner actions before anything becomes public

In order; the full list with reasons is `docs/RELEASE_CHECKLIST.md`. First, three repository
steps the build session could not do (it may not change settings or create tags and releases):
set `main` as the default branch (Settings, Branches); create tag `v0.1.0` on `main`; and publish
the GitHub release with the four files in `paper/pdf/` attached. Then:

1. **Legal first.** Establish the first public disclosure date of SIT and decide on a provisional
   patent application with a patent attorney or the ASU law school's IP clinic, before the
   repository or the preprint becomes public (the Apache-2.0 license includes a patent grant).
2. **Authorship.** Emails and affiliations are now in the v0.2 manuscript (Ayaan Khan, ASU,
   askhan21@asu.edu; Sreenishanth Yeturu, UIUC Grainger, nyeturu2@illinois.edu). Confirm his
   contribution statement and get both authors' written approval; fill the acknowledgments
   placeholder in `paper/sections/acknowledgments.tex`. TMLR fixes the author list at submission.
3. **Repository settings.** Default branch to `main`, delete the auto-generated `claude/...`
   branch, optionally rename the repository, and turn on "Include private contributions" on your
   GitHub profile.
4. **arXiv endorsement.** Send `docs/ENDORSER_NOTE.md` to an ASU faculty member who publishes in
   cs.DC or cs.LG (after step 1).
5. **Submit.** Preprint (`make -C paper arxiv`), then TMLR with an anonymized mirror of the
   repository (`make -C paper tmlr`).
6. **Stronger evidence.** Run the GPU replication (`scripts/gpu_experiment/README.md`) before
   aiming at a systems venue.

## Where everything is

| Path | Contents |
|---|---|
| `src/sit/` | the library |
| `experiments/` | evaluation harness, statistics, tables, figures, reproduction pipeline |
| `scripts/cpu_testbed/`, `scripts/gpu_experiment/` | the testbed and the GPU runbook |
| `data/testbed/campaign-2026-11/` | raw campaign data (requests, schedules, monitor, server logs) |
| `results/` | every evaluation output; `results/summary/` holds the pooled tables as CSV |
| `paper/` | manuscript sources, generated tables and figures, `CLAIMS.md` |
| `docs/` | protocol, deviations, decisions, guarantee, reviews, venue, release checklist, career |
