# v0.2: change log and provenance report

v0.1.0 is commit `b7eefe3` on `main`. Everything below is on branch `v2/audit`. The v0.1
manuscript (`paper/sections/`, `paper/tmlr/`, `paper/pdf/`), its results and their manifest
(`results/MANIFEST.sha256`) and the Campaign A data are kept as they were; v0.2 adds files beside
them.

## 1. What changed

**Library (`src/sit/`)**
- `records.py` (new): one request-record format for every dataset, with fatal and counted
  integrity checks, split checks and causal windowing by observation time.
- `checkpoint.py` (new): save and restore a whole detector with an integrity hash and an
  unpickling allowlist; a restored detector continues bit for bit.
- `config.py` (new): a validated monitor configuration that reports every problem at once.
- `detector.py`: monitoring counters (`Detector.stats`) and alert logging. Decisions unchanged.
- `baselines.py`: a batch `score_series` for the GBT forecaster, equal to streaming prediction
  (tested); added after the FreeInference TEST run, for speed only (`PROTOCOL_P` deviation P2).

**Experiments**
- Production adapters and runners: `experiments/production/{freeinference,burstgpt,run,analyze,
  gentd26,guarantee,fi_counts,fi_dev,bg_dev}.py`; for the coding-agent trace
  `experiments/production/{ghcp,ghcp_dev}.py` and `scripts/data/ghcp_probe.py` (registered with
  `PROTOCOL_P3.md`); written after its TEST read, `ghcp_days.py` (descriptive) and
  `episode_lengths.py` (post hoc, every trace); written after its sensitivity runs,
  `spread_vs_static.py` (post hoc: the spread threshold paired with the p95 threshold on every
  production analysis).
- `experiments/evaluate.py`: lead times use each stream's window width (identical at 15 s);
  window-level output can be limited to some methods.
- New studies: `campaign_b.py` (HB1-HB5), `mixture.py` (spread theory), `bench.py`
  (benchmarks), `reliability.py` (fault injection), `make_tables_v2.py` (every v0.2 number) and
  `make_figures_v2.py` (the guarantee figure).
- `analyze.py` after the review: Holm across strata for per-stratum equivalence, as registered;
  post-hoc robustness outputs (`robustness.json`, `gbt_seeds.csv`).

**Testbed and GPU harness**
- `scripts/cpu_testbed/run_campaign_b.py`: Campaign B with a denser, pre-drawn interference
  schedule.
- `scripts/gpu_experiment/`: the GPU study (engines, matrix, runner, replay plan, metric
  scrapers, a CPU stand-in engine). Implemented and dry-run tested; **not executed**.
- After Campaign B, when CI's Python 3.10 job failed on the pull request:
  `scripts/gpu_experiment/openai_loadgen.py` uses `asyncio.wait_for` instead of
  `asyncio.timeout`, which needs Python 3.11 (`a54f7e4`). No result changes. The CPU testbed's
  `loadgen.py`, which produced Campaigns A and B, is kept as it ran; its README says it needs
  Python 3.11 or later.

**Documents**
- Audit (`AUDIT.md`), protocols (`PROTOCOL_B.md`, `PROTOCOL_P.md`, `PROTOCOL_P2.md`,
  `PROTOCOL_P3.md`, the last with deviations R1 before and R2 after its TEST read), limitations
  (`LIMITATIONS_V2.md`), datasets
  (`DATASETS.md`), proofs (`PROOFS_V2.md`), results (`RESULTS_V2.md`), GPU study
  (`GPU_EXPERIMENT.md`), novelty and venue re-checks (`NOVELTY.md`, `VENUE.md`), internal reviews
  (`REVIEW_V2.md`), portfolio package (`PORTFOLIO.md`, separate from the paper), this file.
- Manuscript v0.2: `paper/v2/` (TMLR format; numbers only through generated macros), with its
  own acknowledgments naming every dataset used and an arXiv source bundle
  (`make -C paper v2-arxiv`); the paper workflow builds the anonymous submission, the named
  preprint and the bundle on every pull request that touches `paper/`.

## 2. Registration timeline

Local times are MST (UTC-7) from commit timestamps and the run logs
(`/home/claude/campaign-logs/`, summarized in `data/testbed/campaign-2026-11b/` once committed).
Server times are when GitHub received each push (repository activity API). The two clocks agreed
to within the push latency (for example, commit 15:07:25 local, received 15:07:27).

| Event | Local time | Received by GitHub | Evidence |
|---|---|---|---|
| Campaign B runner committed (`49665c7`) | 14:15:58 | 14:16:00 (branch created) | commit |
| Campaign B pilot run (excluded from analysis) | 14:16:19-14:37:27 | -- | `campaign-b.log` |
| Audit and draft Campaign B protocol (`bb7d872`) | 14:30:08 | 14:46:34 | commit |
| Pilot decision rule (`0c8fd84`) | 14:36:49 | 14:46:34 | commit; see A23 |
| Campaign B registration (`548f77d`) | 14:46:33 | 14:46:34 | commit |
| FreeInference download, counts (all weeks) and development analysis (weeks 1-12) | 14:47-14:54 | -- | harness log; A22 |
| FreeInference rehearsal (CAL-B as TEST, development weeks only) | 14:56:09 | -- | harness log |
| Campaign B correction C1 (band boundaries; its entry first misstated the time as 15:20) | by 15:07:25 | 15:07:27 | `PROTOCOL_B.md`, commit `5241b58` |
| **PROTOCOL_P registration** (`5241b58`) | 15:07:25 | **15:07:27** | commit |
| FreeInference TEST run (the registered read) | 15:07:32 | -- | harness log |
| FreeInference analysis | 15:18:39 | -- | harness log |
| BurstGPT download and development analysis (days 0-76) | 15:20-15:23 | -- | harness log |
| FreeInference TEST run repeated after the GBT speed change | 15:39:48 | -- | `prod_jobs.log`; P2 |
| **PROTOCOL_P2 registration** (`29902ec`) | 15:49:28 | **15:49:31** | commit |
| BurstGPT TEST run (the registered read) | 15:49:45 | -- | `prod_jobs2.log` |
| BurstGPT analysis and sensitivity runs | 15:51-15:57 | -- | `prod_jobs2.log` |
| GenTD26 exploratory study | 16:00:26 | 16:01:32 | harness log; commit `a4a5b5b` |
| Campaign B runs b-01 onward | from 16:00:37 | -- | `campaign-b.log` |
| Review by a separate AI instance received (an internal check, not independent human review); deviations P1, P2, Q1 logged | 16:40-16:55 | 17:03:31 | `REVIEW_V2.md` |
| Container restart during Campaign B run b-04; b-04 excluded, to be repeated at the end | about 17:04 | -- | `campaign-b.log` (PROTOCOL_B section 7) |
| FreeInference TEST evaluation repeated a third time (determinism check: identical outputs) | 17:06:32 | -- | `gapb1.out` |
| Coding-agent trace: probe of one development day, download of all seven archives, development conversion and analysis (four development days, TEST-period calls removed) | 17:05-17:29 | 17:31:51 (code, `0fe031b`) | harness log; `ghcp_convert_dev.out` |
| Campaign B chunk 2 (b-05 onward) | from 17:31:07 | -- | `campaign-b.log` |
| **PROTOCOL_P3 registration** (`df494d9`) | 17:35:29 | **17:35:30** | commit |
| Campaign B chunk 2 ends (b-05 to b-09 complete) | 19:14:00 | -- | `campaign-b.log` |
| Coding-agent archive digests, P3 step 1 (`5465816`) | 19:14:50 | 19:14:52 | commit; `data/production/ghcp/files.sha256` |
| Coding-agent rehearsal, P3 step 2 (CAL-B as TEST, development days only) | 19:14:53-19:16:15 | -- | `gapb2.out` |
| **Coding-agent TEST archives first opened**, P3 step 3 | **19:16:15** | -- | `results/production/ghcp/TEST_READ.txt` |
| Coding-agent TEST run (15 s) and analysis, P3 step 4 | 19:20:10-19:22:45 | 19:28:47 (results, `b9e9002`) | harness log |
| Campaign B chunk 3 (b-10 to b-14) | 19:23:27-21:05:43 | -- | `campaign-b.log` |
| Day and episode-length scripts; the Model A hypothesis written into the manuscript | 19:43-19:59 | 19:43:37-19:59:32 (`cc41a8d` to `267ec05`) | commits |
| Coding-agent registered secondary (60 s) and SLO sensitivity runs | 21:06:03-21:13:21 | 21:11:18 (`acffbc7`), 21:18:27 (`8ca0023`) | `gapb3.out` |
| Spread-against-p95 comparison (post hoc, every trace) | 21:16:01 | 21:18:27 (`8ca0023`) | harness log |
| Campaign B chunk 4 (b-15 to b-19) | 21:18:35-23:00:52 | -- | `campaign-b.log` |
| Independent manuscript review F (read-only during chunk 4); findings fixed in text and code | 21:25-21:54 | 21:54 (`df9f69d`) | `REVIEW_V2.md` section F |
| Gap after chunk 4: benchmarks re-run alone on the host; Campaign B analysis rehearsed on development runs (scratch worktree, b-08 and b-09 as TEST, not committed); unsmoothed spread pairing; v0.1 reproduction check (84 of 84 exact); tables and PDFs | 23:01:13-23:09:39 | 23:10 (`5b938d4`) | `gapb4.out`, `rehearse_b.out` |
| Campaign B deviation C2 logged (the b-04 repeat runs first in the final chunk) | 23:12:32 | 23:12:34 (`7eb6632`) | `PROTOCOL_B.md` |
| Campaign B chunk 5: the repeat of b-04 (first, by plan order), then b-20 to b-23 | 23:10:07-00:52:26 | -- | `campaign-b.log` |
| Outside review G (shared by the owner) acted on | 23:54-23:57 | 23:57:43 (`8dc9b0c`) | `REVIEW_V2.md` section G |
| **Campaign B TEST latencies first read**: data copied into the repository and the registered analysis run once (an exclusion check at about 23:15 had counted only server exits and non-timeout error statuses of b-10 to b-19: none) | **00:52:44** | 00:57:36 (results, `3d13c20`) | `finalb.out`; `data/testbed/campaign-2026-11b/harness_activity.log` |
| Final verification (section 5), including the Campaign B analysis repeated on the committed data as a determinism check (identical outputs apart from elapsed times) | 01:15:39-01:23:42 | with this section | `docs/logs/final_verify_v0.2.txt` |

What the timeline shows and does not show:
- All three production registrations reached GitHub before the TEST data they govern were read:
  5 s before for FreeInference, 14 s for BurstGPT and 1 h 41 min for the coding-agent trace, by
  the local clock. The coding-agent archive digests were received 83 s before the first read.
- The Campaign B registration reached GitHub 74 minutes before run b-01 began, and its analysis
  ran once, after the last run (00:52:44), with analysis code (`campaign_b.py`, `analyze.py`)
  last changed before any TEST latency was read. The table code that reports it gained the
  sensitivity table before the read (23:12, `289bd29`) and macros for more of its numbers after
  it, without changing any computation.
- The coding agent's Model A hypothesis was written and pushed (by 19:59:32) before the
  registered secondary and sensitivity runs (from 21:06:03), which did not reproduce the split.
- The pilot decision rule was committed 38 s before the pilot ended but pushed only together with
  the pilot's result; its order rests on local commit times (audit A23).
- Before registration, `fi_counts.py` read the TTFT column of the TEST weeks as a time offset and
  for invalid-value counts, without outputting any latency statistic (audit A22, deviation P1).


### Study P4, 2026-11-06 (MST)

| Event | Local time | Pushed | Record |
|---|---|---|---|
| Discovery: dataset card, file list, Parquet footers of all 45 shards (no row read) | 09:05-09:16 | -- | `docs/PROTOCOL_P4.md` section 0 |
| Development counts (days 282-323) and TEST-period request counts (start times only, no TTFT) | 09:16-09:31 | -- | same |
| Development latency extraction (a first attempt ran out of memory) | 09:33-09:42 | with the registration | `data/production/chutes/files_dev.sha256` |
| Development exploration; choice of the day-level bound by simulation | 09:46-09:48 | same | `results/production/chutes/dev.json`, `day_level_design.csv` |
| Rehearsal (CAL-B as TEST), first output after the bound was chosen | 09:46:44-09:50:36 | same | `results/production/chutes/rehearsal/` |
| **PROTOCOL_P4 registration** (`e4c28b0`) | 10:03:19 | before 10:03:30 | commit |
| **TEST days first read** (extraction, behind a guard that refuses an uncommitted protocol) | **10:03:30**-10:07:50 | -- | `results/production/chutes/TEST_READ.txt`, `files_test.sha256` |
| Registered TEST run | 10:07:57-10:15:58 | -- | run log |
| Deviation D1: a post-hoc script read three finished strata during the run | 10:12:46 | 10:19:16 | `docs/PROTOCOL_P4.md` |
| Registered analyses (`analyze`, `day_level`), once | 10:15:58-10:17:40 | 10:19:16 (`f46e1e6`) | commit |
| Registered sensitivity analyses (SLO 0.8 and 0.95, 60 s windows) | from 10:17:48 | with their results | run logs |
| Post-hoc checks (matched rates, power, crossing order, day-level checks) and manuscript | 10:12-10:35 | 10:29:41 (`4e904b1`) and later | commits |

## 3. Data provenance

| Dataset | Source and version | Integrity | Redistributed here |
|---|---|---|---|
| Campaign A (v0.1) | This project, `data/testbed/campaign-2026-11/` | `results/MANIFEST.sha256` | Yes |
| Campaign B | This project, `data/testbed/campaign-2026-11b/` | Committed with the runs | Yes |
| FreeInference Agentic Trace | Hugging Face `harvardMadsys/freeinference_agentic_trace`, revision `bb26cf7`, CC BY 4.0 | Host's LFS SHA-256 for the files downloaded whole; the request tables were read by column (HTTP range requests) and are **not** checksum-verified against the source; local digests of the column subsets in `data/production/freeinference/files.sha256` (corrected 2026-11-05, audit F13; `docs/DATASETS.md`) | No (fetched on demand) |
| BurstGPT | GitHub `HPMLL/BurstGPT` release v2.0, CC BY 4.0 | Local digest only, `data/production/burstgpt/files.sha256` (no source checksum used) | No |
| GenTD26 | Alibaba cluster-data repository, commit `3858992`, research or study use | Repository commit | No; derived tables only |
| Coding-agent trace (June 2026) | Azure Public Dataset release `ghcp-coding-agent-2026`, repository license CC BY | SHA-256 computed here and pushed before the TEST archives were opened, `data/production/ghcp/files.sha256` (the publisher gives none) | No |
| RCAEval RE2 (v0.1) | RCAEval benchmark | `data/rcaeval_sha256.txt` | No |

## 4. How the work was produced

An AI system (Claude) wrote the code, ran the experiments and drafted the documents under the
author's direction; the manuscript's AI-use statement (`paper/v2/sections/ai_use.tex`) says so.
Internal reviews were run by separate AI instances (`REVIEW_V2.md`). None of this replaces review
by people: the items marked **[human]** in `REVIEW_V2.md`, `PROOFS_V2.md`, `NOVELTY.md` and
`TODO_VERIFY.md` need a person before submission.

## 5. Verification status

Checked on 2026-11-05 from 01:15 local time, at `a54f7e4` (the last code change; later commits
change documents, the build files and the preprint's acknowledgments only), with Python 3.13 on
the build machine. Output: `docs/logs/final_verify_v0.2.txt`.

| Check | How | Result |
|---|---|---|
| Lint and format | `make lint` | Clean, 110 files |
| Types | `make typecheck` | No issues in 18 source files |
| Tests, slow ones included | `python -m pytest` | 201 passed; 1 skipped (a parametrized PAC case whose threshold is infinite by design) |
| CI | GitHub Actions on `a54f7e4` | Lint, type check, tests with the coverage gate and the smoke reproduction passed on Python 3.10, 3.11, 3.12 and 3.13; the paper workflow passed |
| v0.1 under the v0.2 code | `python -m experiments.reproduce_all --check` | All 84 manifest entries reproduced exactly (timing files differ and were restored) |
| v0.2 numbers | `python -m experiments.make_tables_v2` | 702 macros and every v0.2 table regenerated from the committed results with no change |
| Campaign B determinism | `python -m experiments.campaign_b`, run again on the committed data at 01:23 | Identical outputs except the elapsed-time files (restored) |
| PDFs | Fresh `make -C paper v2 v2-preprint`, text compared with `pdftotext` | Text identical to the committed PDFs; `SHA256SUMS` matches; a build from `git archive` of `paper/` alone succeeds with no undefined reference and no overfull box |
| Anonymity | Text and metadata of `sit-v2-tmlr.pdf` | No author name, email, affiliation, handle or repository link (the only match for "github.com" is a dataset's URL in the references); no author in the metadata |
| arXiv bundle | `make -C paper v2-arxiv` | Compiles on its own to the preprint's text |
| Anonymized supplement | `scripts/release/anonymous_supplement.sh` on the final tree (`1a3b136`) | 70 MB; no name, email, handle or affiliation left in any text file; the anonymous paper builds from the archive alone, and its PDF names no author |

Then the preprint was rebuilt with v0.2's own acknowledgments (only that paragraph changed) and
the arXiv bundle added; v0.1's bundle builds as before, with the v0.2 additions to the shared
folders.

Not verified, and not claimed: the GPU study was never run; no person has yet checked the proofs,
the code or the text (`RELEASE_CHECKLIST.md` item 13); the production results are replays of
public traces, not a deployment.

This section describes the state at `a54f7e4` and is kept as it was. The verification after the
remediation is in section 6.

## 6. Remediation after an external audit (2026-11-05 to 2026-11-06)

An external technical audit of PR #11 at `da4daee` reported sixteen findings (F01-F16). The
remediation, done by the same AI system under the author's direction, fixed or qualified each
one, and found further defects or qualifications of its own (N1-N52). Every change is in
`docs/REMEDIATION.md` (resolution matrix with commits, regression tests and verification
commands); the statistical and mathematical re-verification is in `docs/STATS_VERIFICATION.md` and
`docs/MATH_VERIFICATION.md`, and the external requirements left are in `docs/AUTHOR_CHECKLIST.md`.

| Commit | What |
|---|---|
| `ea25d24` | Baseline verification log at `da4daee`, before any change (`docs/logs/baseline_da4daee.txt`) |
| `524665a`, `03e8e45` | GPU harness: measurement boundaries, load profiles, host roles, per-run lifecycle, campaign index (F01-F05) |
| `d924d60` | Sketch-backed monitoring against exact SLO truth; out-of-order windows refused (F08) |
| `65f78e7` | Checkpoint threat model, optional HMAC, durable writes (F14) |
| `6c9247b` | Inference under dependence: labelled bounds and a coverage simulation (F06, F07) |
| `43afa55` | Coding-agent timestamp sensitivity (F11) |
| `74251b4` | Data access before registration; provenance (F10, F13) |
| `8cc3d60` | Theory: exact run bounds, the spread proposition's scope, prior work, exhaustive checks (F09) |
| `8272af2` | GPU capacity probe, minimal viable plan, draft pilot protocol (F12) |
| `4c23fac`, `ddda9ca` | Independent recomputation from raw data; pipeline re-runs |
| `616a660`, `5ac9dc8` | Manuscript revisions (F06-F13, F16; N16-N20) |
| `c12764e`, `449672e`, `619ddcc`, `0e3b70a` | Library, harness and statistics defects found by the remediation (N16-N40) |
| `c62214f` and later | Reproduction levels and the pandas parsing finding (N42) |
| `cf9a8ea` | GPU runs record whether their planned load was delivered; unrealized runs excluded and re-run (N44) |
| `0733d6f`, `3b4cba0`, `e4d8356`, `910c7b8`, `edfa740` | Fixes and post-hoc checks from the five internal review passes (mathematics, statistics, design, referee): calibration edge cases, assay sensitivity, the positive control, cluster-level tests, split order, look-ahead, the rehearsal logs |
| `9e34a9f`, `270d60b`, `0bd2515` | Library fixes from the systems review (C4-C11, C19-C22) |
| `0a7a04f`, `ce9c154`, `de8adc7`, `0acf7b4` | GPU harness and loader fixes from the systems review (C1-C3, C12-C18) |
| `2e02305`, `a524a77`, `6467256` | Manuscript and proof notes revised for the review passes; bibliography |
| `345ae78`, `26fafcf` and later | Verification reports, the remediation record, the coverage simulation at 10,000 replications |
| `4bcf8f9`, `a71f614`, `3d721fb` | CI portability and a flaky thread test (N45); sketch timings moved to `timing.json` (N46) |
| `c829448`, `ea8a375` | GBT checkpoints at scikit-learn 1.4, the declared floor; the floors pinned and tested in CI (N47) |
| `a1e57ad` | Appendix E says which regenerations were byte-identical where; papers rebuilt |
| `ea5d22d`, `9138338`, `66585c8` | Re-run records cover the whole manuscript (N48); the verification matrix regenerates every deterministic result (N49); the conversion check in its own process (N51) |
| `b03839f` | The anonymous supplement leaves out the verification logs (N50) |
| `b7045ad` | The verification record at `66585c8`: logs, `docs/TEST_REPORT.md`, gate verdicts, reference checks |
| `5a2813b`, `027e632` | The paper workflow stops and retries a hung TeX Live installation (N52) |

Scientific conclusions that changed: no source excludes a 10-point gain across days or
deployments (only under the registered independence or hour-cluster rules, which the review passes'
checks call into question: FreeInference's day concentration and failed sensitivity analyses, the
coding agent's near-chance detectors); a threshold on the window p95 is "not significantly worse"
than the forecasters, not "as good"; the testbed's contention was not the mechanism under test, and a
planted spread lead was detected; the spread's finite-window value depends on the direction of the
change, so the theory no longer explains the null; SIT-forecast's
significant wins over the z-score baseline were artifacts of a defective baseline; HB1 at 1% held
vacuously in Campaign B; the sketch-backed detector loses early warnings against exact truth;
Proposition 6's run bounds were one window too large at integer ratios. No registered result was
deleted or replaced; every qualification is labelled post hoc.

