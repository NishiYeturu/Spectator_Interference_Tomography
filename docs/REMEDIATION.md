# Remediation record (v0.2, 2026-11-05 to 2026-11-06)

This is the record of the remediation that followed an external technical audit of PR #11 at
`da4daee`. It was carried out by an AI system (Claude) under the authors' direction, in one
working session, with further review passes by separate AI instances. **None of the checks below
is independent human review.** The authors' own verification is still pending
(`docs/AUTHOR_CHECKLIST.md`).

Related reports: `docs/STATS_VERIFICATION.md` (statistics), `docs/MATH_VERIFICATION.md`
(mathematics), `docs/GPU_HARNESS_VERIFICATION.md` (GPU harness), `docs/TEST_REPORT.md` (tests and
CI), `docs/logs/verify_all.{json,txt}` (the automated verification matrix), `docs/CHANGES_V2.md`
section 6 (timeline) and `docs/RESULTS_V2.md` (corrections C1-C10).

Nothing here merged PR #11, submitted the paper, published a release, changed authorship or spent
money on cloud resources. No registered result was deleted or replaced; every qualification is
labelled post hoc. The raw measurements and the v0.1 manuscript are unchanged.

## 1. Audit resolution matrix (F01-F16)

Status: **resolved** (fixed, with a regression test or an independent check that demonstrates the
fix), **qualified** (the defect was in a claim; the claim now says what the evidence supports),
**partial** (what can be done without the missing resource is done; the rest is listed in
section 6).

| ID | Original defect | Root cause | Files | Commits | Regression test or verification | Verification command | Result | Status |
|---|---|---|---|---|---|---|---|---|
| F01 | GPU cells were recorded under planned time-varying loads that the planner never applied | One planner for every cell; profile fields ignored; a constant utilization override | `scripts/gpu_experiment/arrivals.py`, `run_cell.py`, `matrix.py` | 03e8e45, cf9a8ea | `test_sinusoid_has_the_planned_mean_period_and_amplitude`, `test_step_profile_applies_each_phase_and_recovers_on_time`, `test_time_change_reproduces_*`; treatment fidelity `test_a_run_whose_sends_missed_the_plan_is_not_realized_and_excluded` | `pytest tests/test_gpu_harness.py; pytest -m e2e` | pass | resolved |
| F02 | With a remote engine URL, a local engine was still started and telemetry targeted it | No separation of host roles | `run_cell.py` | 03e8e45; review C3, C13 fixes | `test_client_role_never_starts_an_engine`, `test_client_fails_cleanly_when_the_server_is_down`, `test_client_refuses_a_server_with_the_wrong_model` | `pytest tests/test_gpu_harness.py` | pass | resolved |
| F03 | The documented analysis needed a campaign index nothing wrote | The new matrix lacked the index writer of the older runner | `campaign_index.py`, `experiments/data.py`, `docs/GPU_EXPERIMENT.md` | 03e8e45 | `test_fake_engine_campaign_through_the_registered_analysis` (e2e) | `pytest -m e2e` | pass | resolved |
| F04 | Runs shared engine state | No per-run lifecycle | `run_cell.py`, `engines.py` | 03e8e45 | `test_single_host_dry_run`, `test_interrupted_run_is_recorded_cleaned_up_and_excluded` | `pytest tests/test_gpu_harness.py` | pass | resolved |
| F05 | TTFT and request statuses were loosely defined in the load generator | First event of any kind counted as the first token; statuses incomplete | `openai_loadgen.py` | 524665a; review C2, C12 fixes | `tests/test_gpu_loadgen.py` (empty and usage-only events, fragmented lines, truncated streams, resets) | `pytest tests/test_gpu_loadgen.py` | pass | resolved |
| F06 | Equivalence bounds assumed independent episodes without saying so | Registered Clopper-Pearson bound reported without its assumption | `experiments/dependence.py`, paper sections 6-7 | 6c9247b, 4860b75 | Known-answer tests `tests/test_dependence.py`; every bound labelled with its assumption | `pytest tests/test_dependence.py` | pass | resolved (claims qualified) |
| F07 | No evidence that any bound kept coverage under clustering | No simulation | `experiments/dependence.py` | 6c9247b, 4860b75, c2443bd (10,000 replications, a stream per setting) | Coverage simulation with each source's cluster sizes; `tests/test_dependence.py` (coverage under independence, regeneration of the observed bounds) | `python -m experiments.dependence` | see `docs/STATS_VERIFICATION.md` | resolved |
| F08 | Sketch-backed monitoring validated only against sketch decisions | HB5 measured agreement, not SLO truth | `experiments/sketch_validation.py`, `src/sit/detector.py` | d924d60 | `tests/test_telemetry_edges.py`; exact-truth table | `python -m experiments.sketch_validation` | the sketch loses 3 of 25 early warnings | resolved (finding reported) |
| F09 | Theory errors: run bounds one window too large; spread proposition too general; prior work incomplete | Floor/ceiling slip; untested generality | `paper/v2/sections/05_theory.tex`, `A_proofs.tex`, `docs/PROOFS_V2.md` | 8cc3d60; review A fixes | `tests/test_theory_exhaustive.py`, `tests/test_tracker_adversarial.py`, `tests/test_spread_theory.py` | `pytest tests/test_theory_exhaustive.py tests/test_tracker_adversarial.py tests/test_spread_theory.py` | pass | resolved |
| F10 | Data access before registration not fully disclosed | No reconstruction of pre-registration reads | `docs/DATA_ACCESS.md`, protocols' deviation logs | 74251b4 | Reconstruction from logs and commits; `experiments/production/bg_q2_check.py` recomputes Q2's statistics | `python -m experiments.production.bg_q2_check` | P1 and Q2 disclosed; no outcome statistic read | resolved (disclosed) |
| F11 | The coding agent's timestamp meaning was assumed | Publisher's schema silent | `experiments/production/ghcp.py` and analysis | 43afa55, 4860b75 | `tests/test_production_semantics.py`; analysis with timestamps as call starts | `pytest tests/test_production_semantics.py` | recall halves, conclusion unchanged | resolved (sensitivity reported) |
| F12 | The GPU study was not executed | No GPU in the session; no authorization for spend | `scripts/gpu_experiment/*`, `docs/PROTOCOL_GPU_PILOT.md` | 8272af2, cf9a8ea, review C fixes | e2e campaign on the stand-in engine; capacity probe; draft pilot protocol | `pytest -m e2e` | harness verified on CPU only | **partial: requires hardware and authorization** |
| F13 | Dataset provenance overstated what local checksums show | Local digests read as publisher checksums | `docs/DATASETS.md`, `data/production/*/files.sha256` | 74251b4 | Provenance table separating local digests from publisher pins | `pytest tests/test_downloads.py` | FreeInference request columns not checksum-verified against the publisher (stated) | resolved (claim corrected) |
| F14 | Checkpoints had no threat model or authentication | SHA-256 only | `src/sit/checkpoint.py` | 65f78e7, 0e3b70a; review C7, C19 fixes; c829448, ea8a375 (N47: scikit-learn 1.4) | `tests/test_checkpoint_config.py`, `tests/test_detector_integrity.py` | `pytest tests/test_checkpoint_config.py tests/test_detector_integrity.py` | pass | resolved |
| F15 | Documentation had stale statuses | Docs not versioned with the results | `README.md`, `docs/*` | 47e2645 | verification-matrix check `stale-status` | `python scripts/verify_all.py --only stale-status` | pass | resolved |
| F16 | Governance: TMLR's AI-use and anonymity rules, authorship statements | Not checked against the venue's rules | `docs/AUTHOR_CHECKLIST.md`, `scripts/release/anonymity_scan.py`, `paper/v2/sections/ai_use.tex` | 1394cff, 616a660, 2e02305, 345ae78, b03839f | Anonymity scan of the PDF and supplement; verification-matrix checks | `python scripts/verify_all.py --only anonymity-scan` | no identifying string | **partial: the authors' decisions are pending** (TMLR's human-sourced claims expectation, authorship, data terms) |

## 2. Findings of the remediation itself (N1-N52)

The remediation numbered the defects and qualifications it found itself as it went; each is
described in the commit that fixed it. Main groups:

| Findings | Commits | What |
|---|---|---|
| N1-N15 | the F-fix commits of section 1, and 42a3240 | Found while fixing F01-F16; the individual descriptions are in those commits' bodies. They include, for example, a planned GPU run that ran at a default 10 rps without a measured capacity, a crashed load generator recorded as "interrupted" instead of "failed", and a minimal plan without a CAL-A run (8272af2), and the check of the testbed's wall clock against its logs (N9, 42a3240) |
| N16-N21 | 619ddcc, 5ac9dc8, 42a3240 | The registered z-score baseline is degenerate (N16); BurstGPT's whole-second placement (N17); registered intervals never computed (N18); HB1 at 1% vacuous (N19); bootstrap units (N20); a metadata field (N21) |
| N22-N29 | c12764e | Library hardening from the remediation's reliability audit |
| N30-N39 | 449672e | Harness, load-generator and download hardening (signals, process groups, truncated transfers, NTP, stale engines) |
| N40 | 619ddcc | A missing episode in a paired table became a detection through `astype(bool)` (latent) |
| N42 | c62214f, 5ac1c62, 1394cff | pandas 3.0 and 3.1 parse some testbed epoch times one unit in the last place apart; reproduction levels (bytes, close, decisions) |
| N44 | cf9a8ea | GPU runs whose sends missed the plan were not detected; treatment fidelity recorded, such runs excluded and re-run |
| N45 | 4bcf8f9, a71f614, 3d721fb | CI on GitHub's runners after the review fixes: the clock-state test read the host's `chronyc` instead of its stubs; the coding-agent adapter used `datetime.UTC`, which needs Python 3.11; a checkpoint test assumed a thread would write 20 checkpoints in 20,000 windows (7 on Python 3.13). Fixed without weakening an assertion |
| N46 | 3d721fb | The verification matrix regenerated `results/sketch_validation/summary.json` and found two wall-clock fields that differ on every run; they moved to `timing.json`, which the matrix restores like the other timing files; every other field is unchanged |
| N47 | c829448, ea8a375 | The declared dependency floors had never been tested. With scikit-learn 1.4.0, the oldest declared, every GBT checkpoint was refused: its loss object pickles through Cython's generated `__pyx_unpickle_CyHalfSquaredError`, a function. The allowlist now resolves Cython's unpickler of a compiled class only when that class is allowed (it can build nothing else); tests `test_cythons_unpickler_of_an_allowed_compiled_class_loads` and `test_a_function_named_like_cythons_unpickler_needs_its_class_allowed` fail on the unfixed code. The floors are pinned in `requirements-floors.txt` (kept in step with `pyproject.toml` by `test_the_floors_file_pins_exactly_the_declared_floors`) and tested by CI job `dependency-floors` (Python 3.10) and check `tests-dependency-floors` |
| N48 | ea5d22d | The committed re-run records (`results/reverify/rerun_*.json` and `env-newest/`) said they compared 905 macros and 25 tables; the review passes had since added 278 macros and 3 tables, so the records understated what the re-runs check. The verification matrix's first complete run (at ea8a375, every re-run byte-identical) failed on exactly this difference. All eight records were re-run, in the authoring environment and with the newest libraries: every file result as before, all 1,183 macros and 28 tables reproduced. Campaign B's re-run is now a check of the matrix too (`rerun-campaign-b-from-raw-data`), and `test_every_committed_rerun_record_covers_the_current_manuscript` fails whenever a record lags the manuscript. The failed run is kept in `docs/logs/history/verify_all-ea8a375.txt` |
| N49 | ea5d22d, 9138338 | Which committed results did no check regenerate? Before this pass: Campaign B's three registered SLO sensitivity analyses, the ten production sensitivity and secondary analyses (SLO quantiles 0.8 and 0.95, other widths, the coding agent's timestamp analysis), the production traces' development explorations and post-hoc analyses, the review passes' post-hoc analyses, the positive control, the theory, mixture, reliability and planning outputs, and the coding-agent conversion from the published archives (the re-run starts from the converted call tables). The matrix now regenerates all of them (checks `campaign-b-registered-analyses`, `review-analyses`, `positive-control`, `theory-efficiency`, `mixture-simulation`, `reliability-scenarios`, `campaign-b-planning`, `ghcp-conversion-from-archives`, `production-sensitivity-from-raw-data`, `production-secondary-analyses`). Every file regenerated byte-identically except one: in `results/production/freeinference/test-q0.8`, the recorded reason why one stratum is not evaluable now reads "need at least one finite calibration score", the wording of 0733d6f (review A3); the stratum and its SLO are unchanged, and the file is updated. Not regenerated, by design: measurements of a host's speed (benchmarks, overhead, the interferer timing), and the pre-TEST rehearsal runs, which are records of the registration, not results (FreeInference's regenerates the same numbers but predates two metadata fields, so it stays as recorded). The subject of ea5d22d, "the matrix regenerates every deterministic result", was premature; this finding completes it |
| N50 | b03839f | The anonymous supplement packed `docs/logs/`, and the failed run's log kept there (N48) names the working directory, which carries the repository's name: the anonymity scan of the run at 9138338 failed on it (log in `docs/logs/history/verify_all-9138338.txt`; every other check passed). The supplement now leaves out `docs/logs/`, whose logs record the authors' machine and paths; `docs/TEST_REPORT.md` summarizes them |
| N51 | 66585c8 | The matrix's production checks at b03839f failed: the coding agent's 60 s analysis was killed by the kernel's out-of-memory handler (exit -9; `docs/logs/history/production-sensitivity-b03839f.log`), while the other nine sensitivity analyses reproduced. The conversion check had run inside the matrix's own process and left it holding about 1 GB, and the 60 s analysis needs about 5 GB on this 7 GB host. The conversion check is now a module run in a process of its own (`experiments/reverify/ghcp_conversion.py`) |
| N52 | 5a2813b, 027e632 | The paper workflow's TeX Live installation hung on CI runners for over 30 minutes (at 9138338 and 66585c8), holding the check open under the default six-hour job limit; the same step took about two minutes in other runs that day. The first fix (5a2813b: each apt call stopped after 5 minutes, three attempts) failed all three attempts silently, since apt ran with `-qq`. The step now gives up on a stalled connection after 30 s and retries it, stops `apt-get update` after 5 minutes and the installation after 10, tries three times, keeps apt's output, and the job stops after 55 minutes; at 027e632 the whole job passed in under 3 minutes. The papers themselves build in the local verification matrix (`paper-v2`, `paper-v2-preprint`, `paper-v2-arxiv`, `committed-pdfs`) |

## 3. Review passes A-E (internal AI reviews; not independent human review)

| Pass | Findings | Where resolved |
|---|---|---|
| A, mathematics | A1-A10 | `docs/MATH_VERIFICATION.md` section 2; commits 0733d6f, 3b4cba0, 2e02305, a524a77 |
| B, statistics | B1-B11 | `docs/STATS_VERIFICATION.md` section 3; commits 3b4cba0, e4d8356, 2e02305 and the 10,000-replication coverage run |
| C, systems | C1-C22 | `docs/GPU_HARNESS_VERIFICATION.md` section 3 (harness, C1-C3, C12-C18) and section 4 below (library, C4-C11, C19-C22) |
| D, experimental design | D1-D12 | Paper sections 3, 4, 6-8 and appendix B; `review_checks.py` (split order, look-ahead, interferer timing, matched configuration, breach shares); rehearsal logs committed (910c7b8) |
| E, skeptical TMLR referee | W1-W11, requested changes 1-12 | Section 5 below |

## 4. Systems review, library findings (C4-C11, C19-C22)

Commits 9e34a9f, 270d60b, 0bd2515. Each finding was reproduced on the unfixed code, and each
regression test fails on the unfixed code and passes on the fix.

| ID | Defect | Fix | Regression test |
|---|---|---|---|
| C4 | Summed Prometheus series: one pod's restart dumped the others' lifetime counts into one window; another process's start time read as a restart | Per-series differencing, as `sum(rate())`; start times matched to series by labels | `test_a_restart_of_one_summed_series_does_not_dump_the_others_lifetime`, `test_start_times_belong_to_the_series_whose_labels_they_carry`, `test_a_series_seen_for_the_first_time_is_a_baseline` |
| C5 | `scrape()` changed state before refusing a missed interval | Plan, then commit | `test_a_missed_scrape_through_scrape_changes_nothing_and_the_detector_continues` |
| C6 | A forward clock step exhausted memory | `max_missed`, checked before any change; `rebaseline()` | `test_a_huge_forward_jump_is_refused_quickly_with_the_state_unchanged` |
| C7 | A malformed window poisoned the detector and `save()` persisted it | Validation before any change; `save()` and `load()` refuse a broken detector | `tests/test_detector_integrity.py` (3 tests) |
| C8 | NaN or negative buckets passed validation | Finite, non-negative values required | `test_non_finite_or_negative_values_are_refused_and_cost_one_window`, `test_an_increase_that_is_not_a_histogram_is_refused` |
| C9 | A backward clock step refused every scrape, then one huge window | Re-baseline on a non-increasing time | `test_a_backward_clock_step_costs_one_interval_not_a_huge_window` |
| C10 | Scrape jitter moved the window index ahead | Slots anchored to the first scrape | `test_scrape_jitter_does_not_move_the_index_ahead_of_time` |
| C11 | A restart with a new bucket layout was refused for ever | A detected restart adopts the new layout | `test_a_restart_with_a_new_bucket_layout_is_adopted` |
| C19 | A checkpoint saved from another thread during `update()` was torn | Lock held by `update()` and `snapshot()` | `test_checkpoints_saved_from_another_thread_continue_bit_for_bit` |
| C20 | The streaming windower lost requests across threads | Lock; summarize before removing | `test_adders_and_a_flusher_on_different_threads_lose_no_request`, `test_a_flush_that_raises_leaves_every_window_in_place` |
| C21 | No bound on offline window counts; `width=inf` accepted | Finite width; `max_windows` | `test_windows_from_requests_refuses_a_width_that_is_not_positive_and_finite`, `test_one_wrong_timestamp_is_refused_before_allocating_windows`, `test_filling_the_gaps_of_a_window_file_is_bounded` |
| C22 | Booleans accepted as numbers in configurations | `finite()` excludes bool | `test_booleans_are_not_numbers_in_a_configuration` |

Two existing tests changed because they encoded the behaviour C9 and C11 identify as defects; the
reasons are in commit 9e34a9f. With the authoring library versions, all slow reproduction tests
still pass byte for byte, so no committed result changed.

## 5. The skeptical referee (review E)

| Item | Response |
|---|---|
| W1 / change 1: assay sensitivity, a positive control | Assay table (pre-breach/normal alarm ratios, AUROC, early recall against independent-alarm chance) and a semi-synthetic positive control on Campaign B (`experiments/positive_control.py`): a planted spread widening was detected at the largest size the windows allow (10 to 0, p = 0.002); the coding agent's exclusion is stated as between near-chance detectors. A slow-subpopulation testbed arm was not run (section 6). |
| W2 / change 2: contribution 1, the 0.1%-98% splice | Rewritten per stream; HP1 on the densest streams stated as implied by Theorem 1 (from 1,832 normal windows) |
| W3 / change 4: dominated model class, unequal false-alarm rates | Realized false-alarm rates added to the primary table; the raw spread against the p95 called unresolved; selection ties disclosed. A current-window p95-plus-spread detector at matched rates was not added (section 6). |
| W4 / change 5: testbed underpowered, mechanism absent | Mechanism reframed (proportional slowdown, then queue overload); in-run activity disclosed. A larger campaign was not run (section 6). |
| W5: coding-agent exclusion weaker than claimed | Coverage, near-chance detectors and single-day TEST stated in the abstract, results and discussion |
| W6 / change 6: production breaches measure response mix | Stated in the discussion; per-token latency not analysed (section 6) |
| W7 / change 7: lost labels, slight theory | Lost-label qualifier; efficiency by direction; decaying step sizes cited |
| W8 / change 10: registration unverifiable | Stated as a limitation; options in `docs/AUTHOR_CHECKLIST.md` section 6a; this document added |
| W9 / change 8: related work | Early-warning signals, joint location-scale charts, e-detectors, KPI anomaly detection, incident prediction, decaying step sizes, online selective conformal, QLM added (each verified); "four releases" qualified |
| W10 / change 9: length, self-containment | Abstract 248 words; main text from 18 to 14 pages; G1/G2 arguments inline; the GPU appendix folded into the reproducibility appendix; Table 1 without RCAEval and the GPU row |
| W11 / change 11: reproducibility gaps | Counts reconciled; arXiv identifiers rendered; tolerance to two decimals; this document |
| Anonymity / change 12 | Times in UTC; hashes only in the named preprint; remaining items in `docs/AUTHOR_CHECKLIST.md` section 6 |
| Note to the action editor (TMLR's human-sourced claims) | For the authors to resolve (`docs/AUTHOR_CHECKLIST.md` section 2) |

Wording. Where the protocols' deviation logs (`docs/PROTOCOL_P.md` P2, `docs/PROTOCOL_P3.md`) say
"the independent review", they mean a review by a separate AI instance, an internal check and not
independent human review. The protocol files are left unchanged; `docs/CHANGES_V2.md`,
`docs/DEVIATIONS.md` and `docs/REVIEW_V2.md` now say so where they used the same words.

## 6. Remaining external requirements (artifact I)

These cannot be done in this session, or must not be without the authors' decision:

1. **Independent human verification** of the proofs, the statistics and the code
   (`docs/AUTHOR_CHECKLIST.md` section 3), and the authors' own reproduction (section 4).
2. **TMLR's AI policy.** TMLR expects the ideas, claims and results to be human-sourced; the
   authors must decide whether and how this submission meets that (section 2).
3. **Authorship and contributions** (CRediT), acknowledgments and funding (section 1, 8).
4. **The GPU study** (F12): authorization for the spend, freezing the pilot protocol, and running
   it on a 24 GB-class GPU (about 7.5 GPU-hours). Nothing in the paper depends on it.
5. **Experiments the referee asked for that were not run**: a larger testbed campaign with a
   slow-subpopulation arm and minute-scale ramps, powered for a 5-point gain (CPU only; needs the
   authors' decision because it would be a new registered study); a current-window
   p95-plus-spread detector at matched false-alarm rates under chained tracking (post hoc); per
   output-token latency for the end-to-end traces.
6. **Verifiable registration records** (section 6a of the checklist).
7. **Publication steps**: merging PR #11, the release, the public repository, the DOI and the
   submission are the owner's (`docs/RELEASE_CHECKLIST.md`).

## 7. Gates G1-G10

The directive's gate definitions are not stored in the repository; the ten gates below are this
remediation's reading of its requirements, evaluated against the verification matrix at 66585c8
(`docs/logs/verify_all.json`, and `docs/logs/verify_production.json` for the three long
production checks, run apart at the same commit) and the reports above. The second log's header
says "uncommitted changes" because the first part's logs were then untracked files in `docs/logs/`;
nothing else had changed, and `git-clean`, which ignores that folder only, passed in both parts.

| Gate | Requirement | Evidence | Verdict |
|---|---|---|---|
| G1 | Every audit finding fixed with a regression test or an independent check, or its claim corrected | Section 1 | Met for 14 of 16; F12 and F16 partial (hardware; the authors' decisions) |
| G2 | Fast, slow, end-to-end and dependency-floor test suites pass, with no skipped or suppressed failure except a missing external dependency | `verify_all` checks `tests-fast`, `tests-slow`, `tests-e2e`, `tests-dependency-floors`; CI `test` (Python 3.10-3.13), `dependency-floors` | Met at 66585c8: fast tests (454 passed), slow (53), end to end (2) and at the dependency floors (454, Python 3.10); no test skipped; CI's `test` (3.10-3.13) and `dependency-floors` passed |
| G3 | Lint, formatting and type checks clean; line coverage of the library at least 90% | `lint`, `format`, `mypy`, `tests-fast` (coverage gate) | Met: lint, format and mypy clean; library line coverage 97% (gate 90%) |
| G4 | Primary results reproduced, with the verification levels kept apart | `tests-slow` (level), `independent-campaign-b`, `independent-production`, `reruns`; CI `reproduce-authoring` | Met at the levels the repository can reach: arithmetic, regeneration, reproduction from raw data (all four sources, their sensitivity analyses, the coding agent's conversion and every post-hoc analysis byte-identical in the authoring environment; every decision and all 1,183 macros and 28 tables identical with the newest libraries), independent recomputations agree. No new experiment |
| G5 | Statistical claims checked: arithmetic, dependence, coverage, assay sensitivity | `docs/STATS_VERIFICATION.md`; `dependence`, `remediation-checks` | Met as AI checks; human statistician pending |
| G6 | Mathematical claims checked: proofs corrected, exhaustive and adversarial tests | `docs/MATH_VERIFICATION.md`; `tests-fast` | Met as AI checks; human specialist pending |
| G7 | Manuscript builds without undefined references or placeholders; every number generated; claims calibrated; abstract at most 250 words; AI use disclosed | `paper-v2`, `paper-v2-preprint`, `paper-v2-arxiv`, `latex-references`, `placeholders`, `v0.2-macros` | Met: three builds without undefined references or placeholders, every macro and table regenerates unchanged, abstract 248 words, AI use disclosed; main text 14 pages (over TMLR's 12-page norm, allowed with a four-week review). `citations-resolve` unavailable here (the shell has no network access); the 22 entries added since the last registry check were checked by web lookup (`docs/REFCHECK.md`) |
| G8 | GPU harness verified end to end on the stand-in engine; no hardware result claimed | `tests-e2e`; `docs/GPU_HARNESS_VERIFICATION.md` | Met on CPU; hardware verification not done (section 6) |
| G9 | Reproducibility package: anonymous supplement within 100 MB, anonymity scan clean, committed PDFs match their sources | `anonymous-supplement`, `supplement-size`, `anonymity-scan`, `committed-pdfs` | Met: anonymous supplement 73.5 MiB (limit 100 MB), anonymity scan clean, committed PDFs equal fresh builds |
| G10 | Governance: no merge, submission, release, authorship change or cloud spend; human sign-offs listed | This document; `docs/AUTHOR_CHECKLIST.md` | Met; sign-offs pending |

## 8. Candid assessment (artifact J)

Scores out of 10, for the work as it stands after the remediation; written by the AI system that
did the work, so read them as a self-assessment, not a review.

| Dimension | Score | Why |
|---|---|---|
| Originality | 5 | A practical question asked carefully (does distribution shape warn earlier, at a fixed false-alarm rate, with late labels?), but the method adapts known online conformal tools and the main result is a null; the intuition has a long history in early-warning-signal research. |
| Mathematical rigor | 6 | The guarantees are correct as stated, exhaustively and adversarially machine-checked, and now credit the closest prior bound; they are modest extensions, and no human specialist has checked them. |
| Statistical methodology | 6 | Pre-registration, exact paired tests, an explicit equivalence margin, dependence-aware bounds with a coverage simulation, and a positive control; weakened by layers of post-hoc analysis, few effective units (one test day on the coding agent, one dominant stream on FreeInference) and conclusions that hinge on dependence assumptions. |
| Experimental strength | 4 | A small CPU testbed whose contention never produced the mechanism in question, observational production traces with statistical SLOs and end-to-end latencies, no GPU measurement, and power only for large effects. |
| Systems engineering | 7 | A streaming library with constant memory, checkpointing, thread safety, a Prometheus adapter and fault handling, and a GPU harness with fidelity checks and two-host roles, all heavily tested; none of it exercised on a real GPU engine. |
| Reproducibility | 8 | Byte-identical regeneration in a pinned environment, locally and in CI, raw testbed logs, a verification matrix with logs; limited by data that cannot be redistributed, some files not checksum-verified against their publishers, and registration times verifiable only from the project's own repository. |
| Scientific communication | 6 | Claims now match the evidence and the main text is shorter, but the paper remains dense, carries many qualifications, and is 14 pages. |
| Publication readiness (TMLR) | 4 | Not ready to submit: human verification, TMLR's human-sourced-claims question and authorship are open, and a referee would likely still ask for a stronger experiment. |
| SRE relevance | 6 | Actionable: fixed thresholds fail under drift in both directions, delayed-feedback tracking fixes that where the stream is dense, and a calibrated p95 threshold is a strong baseline. |
| Infrastructure SWE relevance | 6 | The library and the harness are reusable engineering with careful failure handling; their value depends on adoption and on a real-hardware run. |
| Quant systems relevance | 4 | Calibrated alarms under drift and dependence-aware inference transfer to other monitoring problems; there is no direct financial application. |

The paper is not perfect and should not be described as such: its central question remains open
in exactly the regimes where the intuition could hold.
