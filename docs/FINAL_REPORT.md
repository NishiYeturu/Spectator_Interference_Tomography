# Final report (v0.1)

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

<!-- GATES -->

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

In order; the full list with reasons is `docs/RELEASE_CHECKLIST.md`.

1. **Legal first.** Establish the first public disclosure date of SIT and decide on a provisional
   patent application with a patent attorney or the ASU law school's IP clinic, before the
   repository or the preprint becomes public (the Apache-2.0 license includes a patent grant).
2. **Authorship.** Confirm Sreenishanth Yeturu's affiliation, email and contribution statement,
   and get both authors' written approval; fill the placeholders in `paper/tmlr/main.tex` and
   `paper/sections/acknowledgments.tex`. TMLR fixes the author list at submission.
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
