# GPU serving study: specified, implemented, dry-run tested, **not executed**

No GPU was available to this project, and no budget was authorized for rented GPUs. Everything
below is implemented and tested end to end on a CPU with a stand-in engine (`fake_server.py`), but
**no GPU measurement exists**. Nothing in the paper may be read as GPU evidence. The CPU testbed
(`scripts/cpu_testbed/`) remains the controlled baseline. The smallest study worth running, a
pilot plus a 12-run minimal viable study (about 7.5 GPU-hours), is drafted as a protocol for the
authors to freeze in `docs/PROTOCOL_GPU_PILOT.md`; it is not registered and has not run.

The external audit of 2026-11-05 (findings F01-F05, `docs/REMEDIATION.md`) found that the harness
as first written would have run the wrong treatments for two cells, could not run on two hosts,
gave the analysis no campaign index, contradicted its own engine lifecycle and could time the
first token from an empty event. All five are fixed, each with regression tests, and the whole
workflow below runs on the fake engine in CI (`make test-e2e`).

## What it would answer

| Question | What the GPU study adds |
|---|---|
| RQ1, spread vs. level | The registered comparison on a production engine (vLLM, SGLang), two model sizes |
| RQ2, calibration | Whether trackers calibrated on one engine or model hold on another (shift) |
| RQ3, regimes | Which contention widens the latency distribution first: CPU, memory bandwidth, GPU compute, GPU memory bandwidth, batch limits, KV-cache budget, overload |
| RQ4, telemetry | The engine's own queue and KV-cache gauges against latency-only detection |
| RQ5, overhead | Detector cost measured beside a real engine (the benchmark suite runs unchanged) |

## Hardware and software

- **GPU.** One NVIDIA GPU with at least 40 GB for the full matrix (A100 40/80 GB, L40S 48 GB,
  H100 80 GB). The engine gets 60% of memory. The 7B model's bf16 weights take 14.2 GiB, and
  `engines.fits` requires at least 4 GiB of KV cache on top. A 24 GB card runs only the 1.5B
  model, and the plan drops the 7B blocks automatically (82 runs instead of 164). The v0.1 runbook
  (`scripts/gpu_experiment/v0_1/README.md`) said a 24 GB card at 60% was enough for 7B; that was
  wrong (audit A21).
- **Load generator.** A separate host in the same region with at least 4 vCPUs (two-host mode,
  below). If the generator shares the GPU host, the manifest says so
  (`loadgen_on_serving_host`) and `sysmon.csv` shows its CPU use. It holds one connection per
  request in flight, so it raises its open-file soft limit to the hard limit and refuses to start
  (exit 4) when the plan could need more descriptors than that (the most requests sent within one
  client timeout, plus 192); a request that still finds no descriptor is recorded as
  `client_fd_limit` and fails the run instead of counting as a server error (`loadgen.json` holds
  the limits; review C, finding 2). If a cell is refused, raise the hard limit (`ulimit -Hn` as
  root, or `LimitNOFILE` for a service) and run it again.
- **Clocks.** Both hosts run NTP (chrony). Each role records its clock state at its start and end
  (`chronyc -c tracking`: offset, root delay and dispersion, leap status; else `timedatectl`'s
  `NTPSynchronized`) in the manifest. Latencies never cross hosts (every latency is a difference of
  two client times), but interference logs (serving host) and request times (client) are aligned
  by wall clock, so `--merge` fails a two-host run when either host's clock error bound
  (|offset| + root dispersion + root delay / 2) exceeds 1 s, when a host is not synchronized
  (leap status other than Normal), or when the bound cannot be read; `--allow-unverified-clock`
  accepts an unreadable bound and the manifest records it (the dry run uses it, since a container
  has no chrony). A wall-clock step of more than 0.5 s during a run (the wall clock against the
  monotonic clock, recorded by each role and by the load generator) fails a two-host run and is a
  warning on one host: after a step the interference and telemetry logs sit off the request
  times by its size (review C, findings 3 and 18).
- **Pinned software** (PyPI, checked 2026-11-04): vLLM 0.33.0, SGLang 0.5.23, AIPerf 0.13.0. The
  exact server flags in `scripts/gpu_experiment/engines.py`, and whether each engine accepts
  token-id prompts, `ignore_eos`, `min_tokens` and `stream_options.include_usage`, must be checked
  against the pinned versions in the pilot, because the dry run exercises only the fake engine.
- **Models** (Apache-2.0, ungated; Hugging Face revisions):
  `Qwen/Qwen2.5-1.5B-Instruct@989aa7980e4cf806f80c7fef2b1adb7bc71aa306` and
  `Qwen/Qwen2.5-7B-Instruct@a09a35458c702b33eeacc393d103063234e8bc28`.

## The matrix (`scripts/gpu_experiment/matrix.py`)

Two engines and two models give four blocks. A block is the set of consecutive runs of one engine
with one model; blocks are never mixed, and the analysis runs once per block (no pooling of engines
or models under one SLO). Block order on each machine follows a balanced Latin square, so each
block runs first equally often across four machines. Every block holds:

- **27 characterization runs**: 9 cells, 3 replicates each, in seeded random order. Each cell
  changes one factor from the baseline (Azure conversation arrivals at 70% of measured capacity):

  | Cell | Source | Profile |
  |---|---|---|
  | steady-u60, steady-u80 | Azure 2023 conversation | steady at 60%, 80% |
  | sinusoid | Azure 2023 conversation | 70% +/- 20%, period 300 s (four whole periods) |
  | replay-production | BurstGPT v2.0, file 3 | steady at 70% |
  | overload-recovery | Azure 2023 conversation | step: 60% for 400 s, 120% for 300 s, 60% for 500 s |
  | long-prompts, long-outputs | Azure 2023 conversation | steady at 70%, prompt or output lengths x4 (capped at 4,096 and 1,024 tokens; the plan records how many were capped) |
  | batch-limit-32, kv-budget-half | Azure 2023 conversation | steady at 70%, engine batch limit 32 or half the KV-cache budget |

- **14 detection runs**: the SIT protocol, as in Campaign B. A seeded schedule of interference
  episodes of four kinds: CPU contention, memory-bandwidth contention, a co-located training job
  on the GPU (`gpu-train`) and device-to-device copies (`gpu-copy`). The runs are split by time
  order into TRAIN 4, CAL-A 2, CAL-B 2 and TEST 6.

### Arrivals (`arrivals.py`)

A cell's arrivals combine a **source** (whose inter-arrival pattern and token counts are replayed)
and a **profile** (the planned mean rate over time). The source's arrivals are drawn at the run's
mean rate and then time-changed so that the expected number of arrivals by time t is the profile's
cumulative rate: the k-th arrival at operational time u_k in [0, 1) is sent at
Lambda^-1(u_k Lambda(D)). The source's burstiness is kept in operational time; a steady profile
leaves the arrivals unchanged. Plans depend only on the cell, the measured capacity and the seed,
never on anything measured during a run. Every cell is validated when the plan is made; an
unknown profile or source, mismatched step lengths, an amplitude that would make the rate
non-positive, a duration that is not a whole number of periods, or an unknown key raises an error.
Each run writes `requests_plan.jsonl`, `plan_record.json` (every transformation) and
`offered_load.csv` (target and planned requests per 15 s window). After the run, its manifest
records whether the treatment was delivered (`fidelity.py`): the sends per window against the
plan, the send delays, and the per-phase rates of step and sinusoid profiles. A run that sent
fewer requests than planned, or whose sends miss the plan by more than max(2, 5%) in more than 5%
of its windows, is marked `treatment_not_realized`; the campaign index shows it as "not
realized" and the loader excludes it, to be re-run with the same seed
(`docs/PROTOCOL_GPU_PILOT.md` section 6). An open-loop client can fall behind its schedule when
its host is busy; on a shared CI runner this happened once, at overload on the stand-in engine,
and the dry run (`dry_run.py`) re-runs such a run once with `--rerun`, as a campaign would.

### Engine lifecycle (`engines.LIFECYCLE = "per-run"`)

Every run starts a fresh engine: start, wait until `/health` answers, check `/v1/models`, send 16
unrecorded warm-up requests (128 prompt and 16 output tokens), settle for 10 s, run, stop the
engine (SIGTERM to its process group, SIGKILL after 60 s), and wait for the GPU memory to return
to its level before the start. Runs therefore share no cache, allocator or scheduler state, so a
run's position in the block cannot leak into the next one; the cost is the engine start-up per
run. The manifest records every step (`lifecycle`: start, ready, warm-up count and failures,
settle, teardown, memory released). Prefix caching stays at the engine default; prompts are
random token ids, so it rarely matches. The plan's GPU-hour figure assumes 5 minutes of start-up,
warm-up and teardown per run (`engines.OVERHEAD_S`) plus the serving host's drain after the load
(the 120 s client timeout); the pilot replaces the assumption with measurements.

Every run lasts 20 minutes, so the full matrix is 164 runs and about 74 GPU-hours on one 80 GB
GPU, plus pilots. Two single-block tiers (vLLM, small model) exist for a start on a 24 GB card:
`--minimum` (6 runs, one per detection split plus one steady and one replay run, about
2.7 GPU-hours; a pipeline pilot) and `--viable` (12 runs: the steady baseline three times, the
sinusoid and overload once each, and TRAIN 2, CAL-A 1, CAL-B 1, TEST 3; about 5.4 GPU-hours;
the minimal viable study of `docs/PROTOCOL_GPU_PILOT.md`).

## Measurement boundaries (`run_cell.py`, `openai_loadgen.py`)

| Quantity | Where it is measured | File |
|---|---|---|
| Planned send time, actual send time, scheduling delay | Client | `requests.csv` (`t_sched`, `t_send`, `sched_delay_ms`) |
| Response headers received | Client | `requests.csv` (`t_headers`) |
| First event, and first event with non-empty text (TTFT) | Client | `requests.csv` (`t_first_chunk`, `t_first`, `ttft_ms`) |
| Last token, end of stream, end to end | Client | `requests.csv` (`t_last`, `t_done`, `e2e_ms`) |
| Gaps between text events (not per-token latency: an event can carry several tokens) | Client | `requests.csv` (`chunk_gap_*`) |
| Tokens generated (the server's usage count; empty if the server sends none) | Server-reported, client-recorded | `requests.csv` (`n_out`, `n_out_source`) |
| Time per output token, `(t_last - t_first) / (n_out - 1)` | Client times, server count | `requests.csv` (`tpot_ms`) |
| Failures: HTTP status, timeout, truncated stream, malformed or wrongly typed event, cancelled, not sent, client out of file descriptors, any other exception of one request | Client | `requests.csv` (`status`) |
| Queue length, running requests, KV-cache use | Engine's Prometheus gauges, 1 Hz, scraped on the serving host | `engine_metrics.csv` |
| GPU utilization, memory, SM clock, temperature, power, throttle reasons | `nvidia-smi`, 1 Hz | `gpu.csv` |
| Host CPU | `/proc/stat`, 1 Hz, serving host | `sysmon.csv` |
| Interference episodes | The interferers' own wall-clock logs, merged with one episode numbering | `interference.jsonl` |

All client times are taken on the monotonic clock and reported on a wall-clock timeline anchored
once per process, so a clock step during a run cannot change a latency; it would move the
interference and telemetry logs, which stamp the wall clock per event, off the request times, so
steps are recorded and checked (see Clocks above). `--logprobs` makes the
load generator read each event's token count, which tells whether chunk gaps are token gaps; it is
off by default because it adds work to the engine. Client-observed and server-internal times are
never mixed in one statistic.

## Production-workload replay (BurstGPT Mode B)

`scripts/gpu_experiment/replay_plan.py` cuts a contiguous segment of real BurstGPT arrivals and
token counts from a TEST-period day of the observational study, and maps it onto the run's
duration. It records every transformation: the time factor (inter-arrival ratios are preserved
exactly; the absolute rate is not), the requests capped at 4,096 input or 1,024 output tokens,
and the failures kept as one-token requests. Replayed latencies are measurements of our engine,
never of the original service.

## Steps

```bash
# 0. Dry run of the whole workflow, any machine, no GPU: plan -> runs (one through the two-host
#    path) -> treatment check -> campaign index -> registered analysis (also `make test-e2e`)
python scripts/gpu_experiment/dry_run.py --out-dir /tmp/gpu-dry
# 1. Environment, on the GPU host
python -m pip install "vllm==0.33.0" "sglang[all]==0.5.23" "aiperf==0.13.0" httpx
# 2. Pilot per block (docs/PROTOCOL_GPU_PILOT.md, P1-P5): check the engine accepts the request
#    fields above; measure the capacity (the stop rule is in capacity.py's docstring):
python scripts/gpu_experiment/capacity.py --url http://GPU_HOST:8000/v1/completions \
    --model Qwen/Qwen2.5-1.5B-Instruct --out data/testbed/gpu-capacity/vllm-small
#    cross-check one steady cell against AIPerf at the same concurrency, run one cell with
#    --logprobs (tokens per streamed event), and time the per-run lifecycle from its manifest.
# 3. Register: commit gpu-capacity.json, the plan and the frozen protocol before any detection run
python scripts/gpu_experiment/matrix.py --machine 0 --gpu-gib 80 --out data/testbed/gpu-plan.json
# 4a. One host: run every planned cell in order (the campaign index is refreshed after each run)
python scripts/gpu_experiment/run_cell.py --plan data/testbed/gpu-plan.json --run-id RUN_ID \
    --capacity-file data/testbed/gpu-capacity/vllm-small/capacity.json --out-dir data/testbed/gpu-campaign
# 4b. Or two hosts, with a shared start time T0 a few minutes ahead (the engine must be warm by then)
#     GPU host:  run_cell.py --role server --plan PLAN --run-id RUN_ID --capacity-rps CAP --t0 T0 \
#                    --out-dir server-out
#     load host: run_cell.py --role client --url http://GPU_HOST:8000/v1/completions --plan PLAN \
#                    --run-id RUN_ID --capacity-rps CAP --t0 T0 --out-dir client-out
#     then copy server-out to the load host and merge (it fails the run if either clock cannot
#     be shown to agree within 1 s; see Clocks above):
#                run_cell.py --merge --plan PLAN --run-id RUN_ID --capacity-rps CAP \
#                    --server-dir server-out --client-dir client-out --out-dir data/testbed/gpu-campaign
# 4c. An excluded run is re-run with the same seed: the same command plus --rerun, which keeps the
#     earlier attempt under <out-dir>/attempts/RUN_ID-attemptN (on two hosts: both roles and the
#     merge). A run the index keeps cannot be re-run, and without --rerun an existing folder is
#     refused before anything starts.
# 5. Analyse the detection runs of each block with the registered pipeline (never pooled); --out is
#    required, so the committed CPU results cannot be overwritten
SIT_TESTBED_DIR=data/testbed/gpu-campaign/blocks/vllm-small \
    python -m experiments.run_eval testbed --out testbed-gpu-vllm-small
```

The client role never starts an engine or an interferer; the server role never sends load. A run
stopped by a signal records `interrupted` in its manifest, writes a row for every planned request
(`cancelled` or `not_sent` where needed), stops the engine and every side process, and is
excluded by the campaign index and the loader; the protocol then re-runs it with the same seed.
An exception the runner does not expect still ends in a full manifest marked failed, with its
traceback, and a stalled `nvidia-smi` is recorded rather than fatal (review C, finding 13). A run
that fails before its load starts has no `requests.csv`; the loader excludes it from its manifest
alone (finding 1). Every process group a run starts is listed in its folder's `processes.json`.
On Linux the children get SIGTERM if the runner itself is killed (`kill -9`), and a run first
stops any group that an earlier, killed runner left behind in the same output folder, recording it
in `stale_groups_stopped` (finding 17). Manifests and indexes are written atomically, and an
unreadable manifest makes its run incomplete (finding 15); the index lists each run's earlier
attempts and warnings. Keep the GPU host otherwise idle during runs (Campaign A's deviation D7).

## Cost

Parametric, because rental prices change: GPU-hours x hourly price. The full matrix (about
74 GPU-hours plus about 6 for pilots) costs about $160 at an assumed $2/h and about $320 at
$4/h. The minimum plan costs about $6-11; the minimal viable study with its pilot (about
7.5 GPU-hours on a 24 GB-class card) about $8-30 at $1-4/h. A second host for the load
generator adds a small CPU instance for the same hours.

## Threats specific to the GPU study

- Cloud GPUs can share hosts with other tenants; record the instance type and check `gpu.csv`
  for unexplained utilization.
- MPS or MIG settings change how the co-located training job contends. Record them; the plan
  assumes plain time-slicing.
- Engine versions change schedulers often. The pinned versions are part of the result.
- Thermal throttling over long runs: `gpu.csv` records SM clocks, temperature, power and throttle
  reasons; repeat the first cell at the end of each block.
- The fake engine's latencies, including those in the dry run's analysis, measure nothing.
