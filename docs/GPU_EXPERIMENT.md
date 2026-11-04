# GPU serving study: specified, implemented, **not executed**

No GPU was available to this project, and no budget was authorized for rented GPUs. Everything
below is implemented and tested on a CPU with a fake engine, but **no GPU measurement exists**.
Nothing in the paper may be read as GPU evidence. The CPU testbed (`scripts/cpu_testbed/`)
remains the controlled baseline.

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
  model, and the plan drops the 7B blocks automatically (82 runs instead of 164). An older
  version of this runbook (`scripts/gpu_experiment/README.md`, v0.1) said a 24 GB card at 60% was
  enough for 7B; that was wrong (audit A21).
- **Load generator.** A separate host in the same region with at least 4 vCPUs (`--url`). If the
  generator shares the GPU host, the manifest says so and `sysmon.csv` shows its CPU use.
- **Pinned software** (PyPI, checked 2026-11-04): vLLM 0.33.0, SGLang 0.5.23, AIPerf 0.13.0. The
  exact server flags in `scripts/gpu_experiment/engines.py` must be checked against
  `--help` of the pinned versions before the pilot, because the dry run exercises only the fake
  engine.
- **Models** (Apache-2.0, ungated; Hugging Face revisions):
  `Qwen/Qwen2.5-1.5B-Instruct@989aa7980e4cf806f80c7fef2b1adb7bc71aa306` and
  `Qwen/Qwen2.5-7B-Instruct@a09a35458c702b33eeacc393d103063234e8bc28`.

## The matrix (`scripts/gpu_experiment/matrix.py`)

Two engines and two models give four blocks. A block is one engine process with one model; blocks
are never mixed. Block order on each machine follows a balanced Latin square, so each block runs
first equally often across four machines. Every block holds:

- **27 characterization runs**: 9 cells, 3 replicates each, in seeded random order. Each cell
  changes one factor from the baseline (70% of measured capacity, Azure conversation arrivals):
  steady load at 60% and 80%, a sinusoidal rate (300 s period), production-arrival replay
  (BurstGPT, below), overload at 120% for 300 s and recovery, four-times longer prompts,
  four-times longer outputs, a batch limit of 32, and half the KV-cache budget (GPU memory
  pressure through the engine's own allocation).
- **14 detection runs**: the SIT protocol, as in Campaign B. A seeded schedule of interference
  episodes of four kinds: CPU contention, memory-bandwidth contention, a co-located training job
  on the GPU (`gpu-train`) and device-to-device copies (`gpu-copy`). The runs are split by time
  order into TRAIN 4, CAL-A 2, CAL-B 2 and TEST 6.

Every run lasts 20 minutes. With 5 minutes of start-up and cool-down per run, the full matrix is
164 runs and about 68 GPU-hours on one 80 GB GPU, plus pilots. The minimum plan
(`--minimum`: vLLM, small model, 6 runs) takes about 2.5 GPU-hours.

## Measurement boundaries (`run_cell.py`, `openai_loadgen.py`)

| Quantity | Where it is measured | File |
|---|---|---|
| TTFT, inter-token latency (per streamed chunk), TPOT, end-to-end | Client clock, load-generator process | `requests.csv` |
| Failures and timeouts | Client (HTTP status, 120 s timeout) | `requests.csv` |
| Queue length, running requests, KV-cache use | Engine's Prometheus gauges, 1 Hz (server-internal) | `engine_metrics.csv` |
| GPU utilization and memory | `nvidia-smi`, 1 Hz, whole device | `gpu.csv` |
| Host CPU | `/proc/stat`, 1 Hz | `sysmon.csv` |
| Interference episodes | The interferers' own wall-clock log | `interference*.jsonl` |
| Throughput and goodput | Derived from `requests.csv` (requests per second; requests per second meeting the SLO) | analysis |

Client-observed and server-internal times are never mixed in one statistic.

## Production-workload replay (BurstGPT Mode B)

`scripts/gpu_experiment/replay_plan.py` cuts a contiguous segment of real BurstGPT arrivals and
token counts from a TEST-period day of the observational study, and maps it onto the run's
duration. It records every transformation: the time factor (inter-arrival ratios are preserved
exactly; the absolute rate is not), the requests capped at 4,096 input or 1,024 output tokens,
and the failures kept as one-token requests. Replayed latencies are measurements of our engine,
never of the original service. The same plans can drive the CPU testbed.

## Steps

```bash
# 0. Dry run, any machine, no GPU (also in the test suite: tests/test_gpu_harness.py)
python scripts/gpu_experiment/run_cell.py --dry-run --out-dir /tmp/gpu-dry
# 1. Environment, on the GPU host
python -m pip install "vllm==0.33.0" "sglang[all]==0.5.23" "aiperf==0.13.0" httpx
# 2. Pilot per block: raise the rate until p95 TTFT exceeds 3x its unloaded value or throughput
#    stops rising; record capacity_rps per (engine, model) in data/testbed/gpu-capacity.json,
#    and cross-check one steady cell against AIPerf at the same concurrency.
# 3. Register: commit gpu-capacity.json and the plan before any detection run
python scripts/gpu_experiment/matrix.py --machine 0 --gpu-gib 80 --out data/testbed/gpu-plan.json
# 4. Run every planned cell in order
python scripts/gpu_experiment/run_cell.py --plan data/testbed/gpu-plan.json --run-id RUN_ID \
    --capacity-rps CAP --out-dir data/testbed/gpu-campaign
# 5. Analyse the detection runs with the registered pipeline
SIT_TESTBED_DIR=data/testbed/gpu-campaign python -m experiments.run_eval testbed
```

Keep the GPU host otherwise idle during runs (Campaign A's deviation D7).

## Cost

Parametric, because rental prices change: GPU-hours × hourly price. For example, the full matrix
(about 68 GPU-hours plus about 6 for pilots) costs about $150 at an assumed $2/h and about
$300 at $4/h. The minimum plan costs about $5-10.

## Threats specific to the GPU study

- Cloud GPUs can share hosts with other tenants; record the instance type and check `gpu.csv`
  for unexplained utilization.
- MPS or MIG settings change how the co-located training job contends. Record them; the plan
  assumes plain time-slicing.
- Engine versions change schedulers often. The pinned versions are part of the result.
- Thermal throttling over long runs: watch clocks in `nvidia-smi` and repeat the first cell at
  the end of each block.
