# GPU harness verification (v0.2 remediation)

Artifact F of the remediation. **No GPU experiment has been run.** Everything below was verified
on CPU hosts with a stand-in engine (`scripts/gpu_experiment/fake_server.py`) whose latencies
measure nothing. The harness is ready to be exercised on real engines; the checks that only real
hardware can do are listed at the end. All checks were done by an AI system; none is independent
human review.

## 1. What the harness does

`docs/GPU_EXPERIMENT.md` is the operator's guide; `docs/PROTOCOL_GPU_PILOT.md` is a draft pilot
protocol (NOT REGISTERED, NOT EXECUTED) for the authors to freeze before any run.

- **Plans.** `matrix.py` builds a counterbalanced plan of cells; `arrivals.py` builds each cell's
  arrivals from an explicit source (a public conversation trace or BurstGPT) and rate profile
  (steady, sinusoid, step), time-changed so the expected count by time t follows the profile.
  A planned run refuses to start without a measured capacity (`capacity.py`).
- **Roles.** `run_cell.py` has a server role (engine lifecycle, host monitor, GPU telemetry, gauge
  scraper, interferers), a client role (health and model checks, load from a shared T0; it never
  starts an engine or an interferer), and a single-host mode; `--merge` joins the two hosts' run
  folders.
- **Lifecycle.** Every run starts a fresh engine (start, health and model checks, warm-up,
  settle, run, stop, memory released), so runs share no cache or scheduler state.
- **Records.** Every planned request has a row with its status; TTFT is the first event with
  non-empty text; every run has a manifest (also when it fails or is interrupted), its
  treatment fidelity (sends per window against the plan), and an entry in the campaign index,
  which the registered loader reads.

## 2. Audit findings F01-F05 and the three review threads on PR #11

| Finding | Fix | Regression tests |
|---|---|---|
| F01 / Codex P1 (run_cell.py:115): the planned time-varying profiles were not applied | `arrivals.py` and the planner apply every profile (03e8e45); every run checks that its sends followed the plan and is excluded and re-run if not (cf9a8ea, finding N44) | `test_sinusoid_has_the_planned_mean_period_and_amplitude`, `test_step_profile_applies_each_phase_and_recovers_on_time`, `test_time_change_reproduces_each_step_phase`, `test_time_change_reproduces_the_sinusoid`, `test_planned_cells_name_their_treatments` (`tests/test_gpu_harness.py`); `test_a_run_whose_sends_missed_the_plan_is_not_realized_and_excluded` |
| F02 / Codex P2 (run_cell.py:167): with `--url` a local engine was still started | Server and client roles; the client never starts an engine or an interferer (03e8e45) | `test_client_role_never_starts_an_engine`, `test_client_fails_cleanly_when_the_server_is_down`, `test_client_refuses_a_server_with_the_wrong_model`, `test_interference_logs_merge_with_one_episode_numbering` |
| F03 / Codex P2 (GPU_EXPERIMENT.md:96): no campaign index for the analysis step | `campaign_index.py` writes `campaign.json` and one index per block (03e8e45) | `test_fake_engine_campaign_through_the_registered_analysis` (e2e: the documented runbook through `load_campaign` and the registered analysis), `test_dry_run_plan_covers_every_profile_and_the_detection_splits` |
| F04: engines shared state across runs | Per-run engine lifecycle (03e8e45) | `test_single_host_dry_run`, `test_interrupted_run_is_recorded_cleaned_up_and_excluded`, `test_malformed_cell_fails_before_anything_starts` |
| F05: TTFT and statuses were loosely defined | Explicit measurement boundaries (524665a) | `tests/test_gpu_loadgen.py` (empty first events, usage-only events, fragmented lines, several tokens per event, truncated streams, connection resets) |

## 3. Findings of the systems review (review C) on the harness

Commits 0a7a04f, ce9c154, de8adc7, 0acf7b4. Each finding was reproduced on the unfixed code (logs
of the before and after runs were kept with the review material), and each regression test fails
on the unfixed code and passes on the fix. A fingerprint of `load_campaign` over the four committed
testbed campaigns (kept runs, counts, window-series hashes, exclusion messages) is identical before
and after, so no committed result changed.

| ID | Defect (as reproduced) | Fix | Regression tests |
|---|---|---|---|
| C1 | The loader read `requests.csv` before the manifest's verdict, so one failed or interrupted run stopped the whole analysis | Manifest verdict first; a missing `requests.csv` is an exclusion | `test_a_run_excluded_by_its_manifest_is_never_read` (4 cases), `test_a_run_without_requests_csv_is_excluded_by_the_loader_and_the_index`, `test_a_run_that_failed_at_start_does_not_stop_the_analysis` |
| C2 | Past the soft open-file limit, connect failures (EMFILE) were booked as server errors (93 of 150 requests at a limit of 64) | The generator raises its soft limit to the hard limit and records both; refuses to start if the plan's requests in flight could exceed it; EMFILE is a client fault that fails the run | `test_the_generator_raises_its_open_file_limit_and_records_it`, `test_the_generator_refuses_a_plan_that_could_exhaust_its_open_files`, `test_running_out_of_file_descriptors_is_a_client_fault_that_fails_the_run`, `test_the_in_flight_bound_counts_the_sends_within_one_timeout` |
| C3 | Two-host merges accepted unknown or unsynchronized clocks | chrony error bound and leap status (timedatectl as fallback) recorded at the start and end of each role; the merge fails a bound above 1 s, a leap status other than Normal, or an unknown bound unless `--allow-unverified-clock` (recorded) | `test_chrony_tracking_gives_an_error_bound_and_a_leap_status`, `test_clock_state_reads_chrony_then_timedatectl` (4 cases), `test_merge_fails_two_host_runs_whose_clocks_are_not_known_to_agree` (6 cases) |
| C12 | One wrongly typed event killed the load generator and lost every in-flight row | Type-checked events are `malformed`; any other exception becomes the request's status; every task gets a row | `test_a_wrongly_typed_event_is_malformed_and_every_planned_row_is_written` (6 cases), `test_an_unexpected_exception_in_one_request_becomes_its_status`, `test_a_task_that_fails_outside_its_measurement_still_gets_a_row` |
| C13 | A stalled `nvidia-smi` at teardown discarded a complete run's manifest; merging a fallback manifest crashed | Stalls recorded; every role ends with a full manifest; tolerant, atomic merges | `test_a_stalled_nvidia_smi_at_teardown_is_recorded_and_the_run_completes`, `test_an_unexpected_error_still_ends_in_a_full_manifest`, `test_a_merge_of_a_crashed_role_is_a_failed_run_not_a_crash`, `test_a_failed_merge_leaves_no_folder_behind` |
| C14 | The index and the loader disagreed on what counts as an error | One rule (`exclusion.py`) used by both | `test_what_counts_as_an_error`, `test_the_index_and_the_loader_apply_the_same_error_rule` |
| C15 | One truncated manifest broke every later index refresh | Atomic writes (temporary file, fsync, rename); an unreadable manifest is an incomplete run | `test_one_unreadable_manifest_does_not_stop_the_index_or_the_loader`, `test_an_atomic_write_that_fails_leaves_the_old_file`, `test_the_runner_writes_its_manifests_atomically` |
| C16 | An excluded run could not be re-run as the protocol requires | `--rerun` keeps the earlier attempt under `attempts/` and lists every attempt; a kept run cannot be re-run | `test_an_excluded_run_is_re_run_and_its_earlier_attempt_kept`, `test_a_kept_run_cannot_be_re_run` |
| C17 | A killed runner left the engine, telemetry and load generator running | Process groups recorded in `processes.json`; a parent-death signal on Linux; leftover groups stopped at the next start | `test_groups_left_by_a_killed_runner_are_stopped_at_the_next_start`, `test_children_stop_when_the_runner_is_killed` |
| C18 | A wall-clock step misaligned the logs and nothing recorded it | Wall/monotonic pairs recorded by every role and the generator; a step above 0.5 s fails a two-host run (a warning on one host); the generator's docstring corrected | `test_the_generator_records_a_wall_clock_step`, `test_merge_fails_a_two_host_run_whose_clock_stepped` |

Three of the reviewer's own reproduction tests now fail by design, because they asserted the old
behaviour (a run kept by the loader, a re-run without `--rerun`, logs that line up after a clock
step). The draft pilot protocol records the new failure conditions as a dated amendment
(`docs/PROTOCOL_GPU_PILOT.md` section 6a).

## 4. Verification commands

```
python -m pytest tests/test_gpu_harness.py tests/test_gpu_loadgen.py tests/test_gpu_harness_faults.py -q
python -m pytest -m e2e -q          # the fake-engine campaign end to end, about four minutes
python scripts/gpu_experiment/dry_run.py --help
```

Continuous integration runs the e2e suite on every pull request (`.github/workflows/ci.yml`).

## 5. What only real hardware can verify

- That vLLM 0.33.0 and SGLang 0.5.23 accept the request fields and flags the harness sends
  (pilot step P0-P1 in `docs/PROTOCOL_GPU_PILOT.md`); the stand-in exercises only the protocol.
- GPU telemetry (`nvidia-smi`) values, the engines' own queue and KV-cache gauges, and the
  GPU-interference workers.
- Capacity measurement on a real engine, and treatment fidelity at real request rates.
- Clock synchronization between two real hosts.
- The cost estimate (about 7.5 GPU-hours for the 12-run pilot, about 74 GPU-hours for the full
  matrix on one 80 GB GPU). Running anything needs the authors' authorization for the spend.
