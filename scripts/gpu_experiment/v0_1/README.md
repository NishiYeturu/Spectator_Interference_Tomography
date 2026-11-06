# GPU replication runbook (one rented GPU), v0.1

**Superseded (v0.1 record, not maintained or tested).** The v0.2 harness is `run_cell.py`,
`matrix.py` and `dry_run.py` in the parent folder; its runbook is `docs/GPU_EXPERIMENT.md`.

The paper's primary real data come from the CPU testbed (`scripts/cpu_testbed/`). This runbook
replicates the same experiment on one GPU with a production serving engine (vLLM) and a
co-located training job as the noisy neighbor, which is the evidence a systems journal will ask
for. Outputs use the CPU testbed's schema, so `experiments/run_eval.py` analyses them unchanged.

## Hardware and software

- **Superseded by `docs/GPU_EXPERIMENT.md` (v0.2).** This v0.1 runbook said a 24 GB card at 60%
  of memory was enough for a 7B model; it is not (14.2 GiB of bf16 weights in a 14.4 GiB share,
  audit A21). Use at least 40 GB for the 7B model. Ubuntu 22.04 or later, CUDA drivers.
- `python -m pip install vllm httpx numpy pandas` (record the vLLM version in
  `docs/DEVIATIONS.md`), then `python -m pip install -e ".[eval]"` in this repository.
- Model: `Qwen/Qwen2.5-7B-Instruct` (Apache-2.0). For a 16 GB card use
  `Qwen/Qwen2.5-1.5B-Instruct`.

## Steps

1. **Pilot (15 min).** Size the request rate so the GPU is about 75% utilised without
   interference:
   ```bash
   python scripts/gpu_experiment/v0_1/run_one_gpu.py --run-id pilot --seed 999 --rate 4 \
     --duration 300 --no-interference --out-dir data/testbed/gpu-pilot
   ```
   Repeat with other `--rate` values; read utilisation from `gpu.csv` and TTFT from
   `requests.csv`. Pick the conversation-trace rate and, separately, the code-trace rate.
   Check the code trace before committing to it: on the CPU testbed it had to be replaced by
   a second model (deviation D4) because, at CPU-scale rates, more than half of its 15 s
   windows held fewer than 20 requests while its bursts overloaded the server. On a GPU, use
   it only if at the chosen rate fewer than 10% of windows fall below 20 requests and the
   pilot shows no sustained queue; otherwise run the shift runs with a second model.
2. **Record the rates** as a dated entry in `docs/DEVIATIONS.md` and commit it **before** the
   campaign (this keeps the pre-registration honest).
3. **Minimum viable campaign** (6 runs, about 2.5 GPU-hours):
   ```bash
   python scripts/gpu_experiment/v0_1/run_gpu_campaign.py --rate-conv R1 --rate-code R2 --minimum
   ```
   **Full campaign** (20 runs, about 8 GPU-hours): drop `--minimum`.
   Keep the host otherwise idle while a run is active: no builds, tests or analyses on the same
   machine, not even at low priority (on the CPU testbed such commands disturbed two runs,
   deviation D7). Analyse after the campaign or on another machine.
4. **Analyse**: point `experiments/data.py:TESTBED_DIR` at `data/testbed/gpu-campaign` (or pass
   the directory through the environment variable `SIT_TESTBED_DIR`) and run
   `python -m experiments.run_eval testbed`.

## Cost estimate

GPU rental prices change often and differ by provider, so this estimate is parametric. Check
current listings and multiply.

| Plan | Runs | GPU-hours (incl. setup and pilots) | At an assumed $0.50/h | At an assumed $2.00/h |
|---|---|---|---|---|
| Minimum viable | 6 × 25 min | about 3.5 | about $2 | about $7 |
| Full campaign | 20 × 25 min | about 10 | about $5 | about $20 |
| Full campaign with two models | 40 × 25 min | about 19 | about $10 | about $38 |

Storage and network costs are negligible (results are a few hundred MB).

## Results schema

Identical to the CPU testbed (`scripts/cpu_testbed/README.md`), plus `gpu.csv` from
`nvidia-smi` (timestamp, GPU utilisation %, memory utilisation %, memory used). The manifest
records the GPU model, vLLM command and model name.
