# Datasets of SIT v0.2: what each one is, and what it can show

Every result in v0.2 names its dataset and that dataset's **evidence class**:

- **Production-measured**: latencies recorded by a production system for real users. Shows how
  SIT behaves on real latency streams; cannot attribute a slowdown to a cause.
- **Production-derived replay**: arrivals and request sizes from a production trace, replayed
  through a server we ran. The latencies are our server's, not the production system's.
- **Controlled testbed**: our server, our load, our injected interference. The cause of each
  disturbance is known; the setting is small and artificial.
- **Synthetic**: simulated latencies; used only to check correctness and theory.

| Dataset | Evidence class | Latency measured | Measurement point | Used in | Status |
|---|---|---|---|---|---|
| CPU testbed, Campaign A (v0.1) | Controlled testbed with Azure 2023 arrivals replayed | TTFT | Client on the server host | v0.1 H1-H5 (pre-registered) | Done, unchanged |
| CPU testbed, Campaign B | Controlled testbed with Azure 2023 arrivals replayed | TTFT | Client on the server host | HB1-HB5 (`PROTOCOL_B.md`) | Registered, running |
| RCAEval RE2 OB/TT (v0.1) | Benchmark fault injection on microservice testbeds | End-to-end request latency | Entry spans | v0.1 addendum A (exploratory) | Done, unchanged |
| FreeInference Agentic Trace | **Production-measured** | TTFT | Inference gateway | `PROTOCOL_P.md` (registered) | Evaluated |
| BurstGPT v2.0 (file 3) | **Production-measured** | End-to-end, whole seconds; *not* TTFT | Service logs | `PROTOCOL_P2.md` (registered) | Evaluated |
| GenTD26 (diffusion serving) | **Production-measured**, anonymized; image generation, not LLM | End-to-end, inference, queue, loading (separate) | Containers, gateway, user side | `experiments/production/gentd26.py` (exploratory) | Evaluated (exploratory) |
| Synthetic scenarios | Synthetic | -- | -- | Theory checks, property tests | Done (v0.1), extended |

Azure 2023 is the arrival trace of both CPU campaigns; v0.2 does not count it as new evidence.

## FreeInference Agentic Trace

- **Source.** Hugging Face `harvardMadsys/freeinference_agentic_trace`, revision
  `bb26cf72c9c20f2b05f765d88548156a74d3c253`; Nixon, Tian, Zheng, Gunawi and Yang, "From Requests
  to Sessions: A Large-Scale Characterization of Human-Driven Agentic Workloads", Zenodo
  [10.5281/zenodo.23903440](https://doi.org/10.5281/zenodo.23903440), 2026. License CC BY 4.0.
- **Fetched.** Fifteen request columns of each weekly `processed/requests.parquet` by HTTP range
  reads (the prefix-block ids, 8.3 GB in total, are not needed), plus sessions, manifests and table
  descriptions; `python -m scripts.data.download_production freeinference --tables requests`.
- **Verified schema** (`processed/requests.parquet`): `session_id`, `step`, `link_reason`,
  `start_ms`, `end_ms`, `ttft_ms` (float, 347 missing), `model`, `provider` (anonymized letter),
  `stream`, `step_trigger`, `waited_for`, `prompt_tokens`, `completion_tokens`,
  `cache_read_tokens`, `role_tokens`, `n_messages`, `tool_definition_names`, `finish_reason`,
  `transition`, `cause`, `block_ids`.
- **Counts reconciled with the card.** 1,222,199 requests and 14,036 sessions = 12,002 top-level
  sessions with 1,186,582 requests (the card's figures) + 2,034 subagent sessions with 35,617.
- **Caveats.** Only completed requests are released (no failures or timeouts); sessions whose
  harness could not be identified (1,729) are excluded by the publisher; anonymized provider
  letters are consistent within the release but not identified; timing is gateway-side.
- **Deviation from the original SIT definitions.** 300 s windows instead of 15 s (15 s windows
  are infeasible: section 4 of `PROTOCOL_P.md`); runs are UTC days; strata are (model, provider).

## BurstGPT v2.0

- **Source.** GitHub release `v2.0` of `HPMLL/BurstGPT`; Wang et al., "BurstGPT: A Real-World
  Workload Dataset to Optimize LLM Serving Systems", KDD 2025,
  [10.1145/3711896.3737413](https://doi.org/10.1145/3711896.3737413). License CC BY 4.0.
- **Verified schema.** `BurstGPT_1.csv` and `_2.csv`: `Timestamp`, `Model`, `Request tokens`,
  `Response tokens`, `Total tokens`, `Log Type` (no latency). `BurstGPT_3.csv` adds `Session ID`
  and `Elapsed time` (whole seconds, submission to final token).
- **Use.** Mode A (observational, end-to-end latency) on file 3 only (`PROTOCOL_P2.md`). Mode B
  (replay of its arrivals and sizes through a server) is implemented in
  `scripts/gpu_experiment/replay_plan.py` and specified in `docs/GPU_EXPERIMENT.md`, and has not
  been run; replayed latencies would be our server's.

## GenTD26 (diffusion-model serving, 2026)

- **Source.** `cluster-trace-v2026-GenAI` of the public cluster-data repository at commit
  `3858992ca41bf92082e6d6522ddf0bebd14e838b`; Lin et al., "Understanding Diffusion Model Serving in
  Production: A Top-Down Analysis of Workload, Scheduling, and Resource Efficiency", SoCC 2025.
  Terms: the repository README permits use "for research or study purpose"; there is no license
  file. Raw files are not redistributed here (git-ignored); only derived window tables are committed.
- **Alignment, as verified.** The container-level files share `timestamp_anon` (a 57 s scrape
  grid, about 23 hours) and `container_ip`; the user-side `lora_request_trace.csv` (26,823
  requests, 23 days) has neither and is not joinable; `data_trace_processed.csv` has no time.
- **Use.** Exploratory cross-workload study only (`experiments/production/gentd26.py`); results
  that use queue or GPU telemetry are an extension of SIT, not a replication.
