# GPU pilot and minimal viable study: draft protocol (NOT REGISTERED, NOT EXECUTED)

**Status.** Drafted on 2026-11-05 in the remediation of the external audit (finding F12). No GPU
was available to this project and no spending was authorized, so **nothing in this file has run on
a GPU and no GPU measurement exists**. This is a draft, not a registration. It becomes a
registered protocol only when the authors fill in every field marked **[freeze]**, commit this file
together with the pilot's outputs and the plan file, and push, all before the first detection run.
Until then no result may cite it. The harness it uses is implemented and tested end to end on a
CPU stand-in engine (`make test-e2e`; `docs/GPU_EXPERIMENT.md`).

**Re-checked 2026-11-06 (final pass).** Still pending. This session's container has no GPU; the
link to the first author's computer was present but its device was not connected, so not even its
hardware could be listed; no cloud spending was authorized, and the environment's cloud
credentials were not used. The harness was not changed. To run it: authorize a GPU (one 24 GB-class
GPU for about 7.5 GPU-hours), follow `docs/GPU_EXPERIMENT.md`, freeze and push this protocol
before the first detection run. Nothing in the paper may describe a dry run as GPU validation.

## 1. Purpose, and what this study cannot show

The full GPU study (`docs/GPU_EXPERIMENT.md`, 164 runs, about 74 GPU-hours) would test the paper's
question on a production engine. This file specifies the smallest study that is still an
experiment rather than a smoke test:

- a **pilot** (P0-P5), which checks the harness against a real engine and measures what the plan
  needs (capacity, lifecycle times, request-field support) before anything is frozen; and
- a **minimal viable study** (`matrix.py --viable`, 12 runs on one engine, one model, one GPU),
  with repeated runs, both time-varying load profiles, a documented interference schedule and the
  registered SIT analysis.

What it cannot show. Campaign B yielded 45 eligible episodes in 14 TEST runs on the CPU testbed,
about 3.2 per run. The viable study has 3 TEST runs, so expect on the order of 10 eligible
episodes if the GPU behaves similarly. With 10 episodes the one-sided 95% Clopper-Pearson upper
bound on P(only the spread-aware forecaster detects) is at least 25.9% (0 of 10), so a 10-point
gain can be neither detected nor excluded. **Every outcome below is descriptive**; any p-value is
reported as descriptive, never as a test of the paper's hypothesis. The study's value is that the
pipeline is shown to run on real hardware, the first controlled GPU latency measurements are
reported, and the per-run episode yield sizes the full study.

## 2. Hardware, software and model [freeze]

| Item | Draft | To record at freeze |
|---|---|---|
| GPU | One NVIDIA GPU with at least 24 GB (the small model fits at 60% of memory; `engines.fits`) | Instance type, GPU model, memory, driver, CUDA, ECC, MIG and MPS off, clocks (`nvidia-smi -q`) **[freeze]** |
| Engine | vLLM 0.33.0 (`engines.VERSIONS`), flags as in `engines.EngineConfig("vllm", "small").command()` | Installed version and the P1 compatibility results **[freeze]** |
| Model | `Qwen/Qwen2.5-1.5B-Instruct` at the revision pinned in `engines.MODELS` | SHA-256 of every weight file as downloaded **[freeze]** |
| Load generator | A separate host with at least 4 vCPUs in the same region (two-host mode), or the GPU host with `loadgen_on_serving_host` recorded | Host type, Python and httpx versions **[freeze]** |
| Clocks | chrony on both hosts | `chronyc tracking` output in each role's manifest (automatic) |

## 3. Pilot (before freezing; about 2 GPU-hours)

| Step | What | Command | Pass criterion |
|---|---|---|---|
| P0 | The whole workflow on the stand-in engine, on the load host | `python scripts/gpu_experiment/dry_run.py --out-dir /tmp/gpu-dry` | Exit 0; every run `complete` in the campaign index |
| P1 | Engine starts and accepts the request fields | Start the printed engine command; `curl -s HOST:8000/v1/models`; one streamed request with token-id prompt, `ignore_eos`, `min_tokens`, `stream_options.include_usage` | Each field accepted, recorded per field **[freeze]** |
| P2 | Capacity | `python scripts/gpu_experiment/capacity.py --url http://HOST:8000/v1/completions --model Qwen/Qwen2.5-1.5B-Instruct --out data/testbed/gpu-capacity/vllm-small` | `capacity.json` written (stop rule below) **[freeze]** |
| P3 | Tokens per streamed event | One steady run with `--logprobs` (a run of the plan, re-run later without it) | `max_tokens_per_event` recorded; decides whether chunk gaps may be read as token gaps |
| P4 | Lifecycle times | One run of the plan; read `lifecycle` in its manifest | Start, ready, warm-up, teardown and memory release times recorded; `engines.OVERHEAD_S` updated if they differ by more than 50% **[freeze]** |
| P5 | Each interference kind once | One detection run (not part of the study) | Every kind starts, stops and is logged in `interference.jsonl`; `gpu.csv` shows the GPU kinds |

Capacity stop rule (P2, implemented in `capacity.py`, tested on the stand-in engine): steady
arrivals from the Azure 2023 conversation trace at `r_k = 1.0 x 1.25^k` requests per second,
180 s per step with the first 30 s unscored; stop at the first step whose p95 TTFT exceeds 3 times
the first step's, whose throughput rises by less than 5% over the previous step, or whose error
share exceeds 1%; the capacity is the previous step's offered rate. A planned run refuses to start
without a measured capacity (`run_cell.py --capacity-file`).

## 4. The minimal viable study (`matrix.py --viable`)

One block (vLLM, small model), 12 runs of 20 minutes, each with a fresh engine (start, health,
warm-up of 16 requests, 10 s settle, run, stop, memory released):

- **5 characterization runs**, in seeded random order: the steady baseline at 60% of capacity
  three times (repeatability), the sinusoid (70% +/- 20%, period 300 s) once, and overload and
  recovery (60% for 400 s, 120% for 300 s, 60% for 500 s) once.
- **7 detection runs**, in time order: TRAIN 2, CAL-A 1, CAL-B 1, TEST 3, each with the seeded
  schedule of four interference kinds (CPU contention, memory-bandwidth contention, a co-located
  training job on the GPU, device-to-device copies), Azure conversation arrivals at 70%.

Commands (two-host form in `docs/GPU_EXPERIMENT.md`, step 4b):

```bash
python scripts/gpu_experiment/matrix.py --viable --gpu-gib 24 --out data/testbed/gpu-viable/plan.json
sha256sum data/testbed/gpu-viable/plan.json      # [freeze] record in this file, then commit and push
for RUN in $(python -c "import json; print(' '.join(r['run_id'] for r in json.load(open('data/testbed/gpu-viable/plan.json'))['runs']))"); do
  python scripts/gpu_experiment/run_cell.py --plan data/testbed/gpu-viable/plan.json --run-id "$RUN" \
      --capacity-file data/testbed/gpu-capacity/vllm-small/capacity.json --out-dir data/testbed/gpu-viable/runs
done
SIT_TESTBED_DIR=data/testbed/gpu-viable/runs/blocks/vllm-small \
    python -m experiments.run_eval testbed --out testbed-gpu-viable
```

Analysis: the registered testbed pipeline, unchanged (15 s windows, H = 4, n_min = 20, SLO = 90th
percentile of determined TRAIN-window p95, the ten detectors and grids of
`experiments/registry.py`, selection on CAL-A, calibration on CAL-B, per-run and chained tracking).

## 5. Outcomes, all descriptive, reported whatever they show

1. **Treatment fidelity** per run: requests sent against planned; the share of 15 s windows whose
   sent count is within the tolerance of the plan; realized phase rates of the sinusoid and the
   step against the profile (`dry_run.treatment_check`, applied to the real runs).
2. **Measurement validity**: status counts (`ok`, timeouts, HTTP errors, truncated, malformed);
   tokens per streamed event (P3); TTFT from the first non-empty text event.
3. **Repeatability**: the three steady baseline runs' window p95 distributions, side by side.
4. **Interference effect** per kind: median window p95 TTFT during episodes over the median
   outside them, per detection run.
5. **The SIT pipeline**: the SLO; episodes and eligible episodes per split; early recall per
   detector with Wilson intervals; chained false-alarm rates beside the Theorem 1 bound (expected
   to be vacuous at this size); the paired counts of SIT-forecast against SIT-level, without a
   claim of a test.
6. **Yield**: eligible episodes per TEST run, which sets the number of TEST runs a powered study
   needs (the method of `experiments/power_b.py`).

## 6. Exclusions, re-runs and deviations

A run whose manifest says `failed` or `interrupted` is excluded by the campaign index and re-run
with the same seed; so is a run whose treatment check fails (fewer requests sent than planned, or
offered load outside tolerance in more than 5% of windows). Every exclusion and re-run is listed in
the results. Anything that departs from this file after it is frozen goes in a deviation log at
the end of this file, dated, with the reason, before the TEST runs are analysed.

### 6a. Amendment, 2026-11-06 (draft, before any run): conditions the harness now marks as failed

The remediation's systems review hardened the harness (`docs/GPU_HARNESS_VERIFICATION.md`). No
sentence above becomes false, but the following now make a run's manifest say `failed` (or the
loader exclude it), so section 6's rule excludes them and they are re-run with the same seed
(`run_cell.py --rerun`, which keeps every earlier attempt):

- a two-host run whose clock error bound (chrony: |system time| + root dispersion + root delay/2)
  exceeds 1 s, whose leap status is not Normal, or whose bound is unknown, unless
  `--allow-unverified-clock` is given, which the manifest records; this enforces section 2's row
  "Clocks | chrony on both hosts" at merge;
- a two-host run whose wall clock stepped by more than 0.5 s during the run (on one host the step
  is recorded as a warning);
- a load generator that refused to start because its open-file limit could not cover the plan's
  requests in flight, or that ran out of file descriptors during the run;
- a run folder with no `requests.csv`, or whose manifest cannot be read.

The campaign index now counts an `ok` row with no first token as an error, as the loader always
did (section 3.1). The authors should keep or revise this amendment when they freeze the protocol.

## 7. Cost and resources

GPU-hours = runs x (20 min run + 5 min assumed lifecycle + 2 min drain) + pilot:
12 x 27 min = 5.4 GPU-hours, plus about 2 for the pilot, about **7.5 GPU-hours** in all. At an
assumed $1 to $4 per GPU-hour for a 24 GB-class GPU, about **$8 to $30**, plus a small CPU
instance for the load generator for the same hours. Prices change; the formula does not. Storage:
under 1 GB of run outputs. The minimum pipeline pilot alone (`--minimum`, 6 runs) is 2.7
GPU-hours; the full matrix is about 74.

## 8. Freeze checklist (authors)

- [ ] Section 2 filled in from the actual machine; driver, CUDA and engine versions recorded.
- [ ] P0-P5 passed; their outputs committed (`data/testbed/gpu-capacity/`, P1 results, P4 times).
- [ ] `engines.OVERHEAD_S` updated if P4 measured a different lifecycle time.
- [ ] The plan generated, its SHA-256 recorded here, plan and this file committed and pushed.
- [ ] Only then the first detection run; TEST runs analysed once, after the last run.
