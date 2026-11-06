# GPU serving study harness (v0.2; implemented and dry-run tested, not executed on a GPU)

The runbook, design and measurement boundaries are in [`docs/GPU_EXPERIMENT.md`](../../docs/GPU_EXPERIMENT.md).

| File | Role |
|---|---|
| `matrix.py` | The experimental matrix: blocks, cells, splits, run order, GPU-hours; `--viable` (the 12-run minimal viable study of `docs/PROTOCOL_GPU_PILOT.md`), `--minimum` (6-run pipeline pilot), `--dry-run` (the fake-engine plan) |
| `capacity.py` | Measures an engine's capacity (pilot step P2); planned runs refuse to start without it |
| `arrivals.py` | Arrival sources and rate profiles (steady, sinusoid, step), the request plan and offered load |
| `run_cell.py` | One run: server role (engine lifecycle, telemetry, interference), client role (load), or both; `--merge` for two hosts (it checks both clocks); `--rerun` for an excluded run |
| `openai_loadgen.py` | Open-loop load generator with explicit measurement boundaries |
| `campaign_index.py` | `campaign.json` for the loader, one per block for the analysis, with each run's earlier attempts |
| `exclusion.py` | The protocol's exclusion rule, shared by the index and the loader (`experiments/data.py`) |
| `fidelity.py` | Whether a run delivered its planned treatment (sends per window against the plan) |
| `engines.py` | Engines, models, pinned versions, the per-run lifecycle |
| `gpu_interferer.py` | GPU noisy neighbour (training job, device-to-device copies) |
| `replay_plan.py` | BurstGPT production-arrival segments |
| `fake_server.py` | CPU stand-in engine for dry runs; its latencies measure nothing |
| `dry_run.py` | The whole workflow on the fake engine, through the registered analysis (`make test-e2e`) |
| `v0_1/` | The superseded v0.1 replication scripts, kept for the record |
