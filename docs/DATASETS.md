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
| CPU testbed, Campaign B | Controlled testbed with Azure 2023 arrivals replayed | TTFT | Client on the server host | HB1-HB5 (`PROTOCOL_B.md`) | Evaluated (registered analysis run once, 2026-11-05) |
| RCAEval RE2 OB/TT (v0.1) | Benchmark fault injection on microservice testbeds | End-to-end request latency | Entry spans | v0.1 addendum A (exploratory) | Done, unchanged |
| FreeInference Agentic Trace | **Production-measured** | TTFT | Inference gateway | `PROTOCOL_P.md` (registered) | Evaluated |
| BurstGPT v2.0 (file 3) | **Production-measured** | End-to-end, whole seconds; *not* TTFT | Service logs | `PROTOCOL_P2.md` (registered) | Evaluated |
| GitHub Copilot coding-agent trace | **Production-measured** | End-to-end LLM call duration; *not* TTFT | Agent service (timestamp read as the call's end; see below) | `PROTOCOL_P3.md` (registered) | Evaluated |
| One-year serving trace (Nixon et al. 2026) | **Production-measured**, 6.12 billion requests over a year | TTFT of streaming requests | Not documented (the platform's API layer is likely) | `PROTOCOL_P4.md` (registered) | Registered 2026-11-06; TEST evaluation follows registration |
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

## GitHub Copilot coding-agent trace (June 2026)

- **Source.** Release `ghcp-coding-agent-2026` of the Azure Public Dataset repository: a uniformly
  sampled slice of GitHub Copilot agentic sessions, 2026-06-01 to 06-07, about 301,000 sessions
  and 9.3 million LLM calls, metadata only (no prompts or code); Liu et al., "Agentic Coding in the
  Wild: Characterizing GitHub Copilot Traces at Production Scale",
  [arXiv:2608.00101](https://arxiv.org/abs/2608.00101); repository license CC BY. Seven
  archives, one per session date, 3.2 GB; downloaded to `data/external/ghcp/` (git-ignored), with
  SHA-256 digests in `data/production/ghcp/files.sha256`.
- **Verified schema and timing** (`scripts/data/ghcp_probe.py` on one development day; the field
  list is the publisher's `schema.json`). Each LLM call has `timestamp`, `duration_ms`
  ("end-to-end LLM call duration"), `model` (anonymized, 37 labels), `result`, `status_code`,
  `initiator_type` and token counts. **The timestamp is read as the call's end, an inference the
  publisher has not confirmed**: neither `schema.json` nor the trace's paper says whether it is a
  start, an end or a logging time. 99.95% of 154,841 consecutive call pairs in a turn are
  consistent with ends, 71% with starts. Read as starts (post hoc, audit F11,
  `results/production/ghcp/test-tsstart/`), 45% of calls change 15 s window and early recall
  roughly halves (18.0% to 8.1% for SIT-forecast), while the forecaster-only bound stays below
  10 points (3.8). The trace's absolute recall levels therefore depend on this reading; the
  no-gain conclusion does not. Tool batches name the call that consumes their results, not the
  one that requested them. 99.5% of an archive's calls fall on its date; the rest are placed by
  their own timestamp.
- **Development data** (four days, `results/production/ghcp/dev.json`). 7.04 million calls, 1.4%
  errors or cancellations; the two busiest models hold 87-98% determined 15 s windows on
  weekdays, so the original SIT window width is feasible there. Durations rise with output
  length (Spearman 0.69-0.89 against completion tokens).
- **Use.** `PROTOCOL_P3.md`: TRAIN Monday-Tuesday, CAL-A Wednesday, CAL-B Thursday, TEST
  Friday-Sunday; 15 s primary on two models, 60 s secondary on nine.

## One-year serving trace (2026)

- **Source.** "A Year in LLM Serving — Chutes Production Trace"
  ([dataset](https://huggingface.co/datasets/harvardMadsys/chutes_metadata), revision
  `85722e694bf7bb8a5a5ccdf70424fa5998372467`, CC BY 4.0), accompanying Nixon, Durbin,
  Standhartinger, Gunawi and Yang, "A Year in LLM Serving: Workload Evolution, Caching and
  Load-Balancing" ([arXiv:2608.13573](https://arxiv.org/abs/2608.13573)). One year of a
  serverless serving platform: 6,122,413,756 API invocations of 9,174 models in 45 Parquet shards
  (94.3 GB), ordered by start time. v0.2 (2026-11-04) called this trace announced but not
  released; it was public when checked on 2026-11-06, and that statement is corrected.
- **What is used.** Four columns (`function_name`, `chute_id`, `started_at`, `ttft`) of the row
  groups that cover trace days 282-366, read by HTTP range requests
  (`experiments/production/chutes.py`) into `data/external/chutes/` (git-ignored). Six
  (model, `chat_stream`) strata chosen by a traffic rule (`PROTOCOL_P4.md` section 4).
- **What the card does not say.** Timestamps are normalized (a "day" is a 24-hour block from the
  first timestamp; day of week unknown); where TTFT is measured; whether failed requests are
  included. TTFT exists only for the streaming endpoints; 8% of `chat_stream` requests on the
  development days have none (3-18% in the six strata).
- **Development data** (days 282-323, `results/production/chutes/dev.json`): 290 to 2,971
  requests per 300 s window (medians by stratum), so the windows are far larger than in any
  earlier study; SLOs of 2.5 s to 62 s.
- **Use.** `PROTOCOL_P4.md`: TRAIN days 282-309, CAL-A 310-316, CAL-B 317-323, TEST 324-366
  (43 days), with the earlier studies' detectors and rules plus a day-level analysis.

## Provenance and integrity (what each check can and cannot show; audit F13)

A digest computed here detects any later change to our copy but cannot show that our copy equals
what the publisher released; only a checksum published by the source, or an immutable revision
pin, can. No dataset was downloaded twice and compared.

| Dataset | Pin | Checksum published by the source | SHA-256 computed here (committed) | What is established |
|---|---|---|---|---|
| Azure LLM traces 2023 (testbed arrivals) | URL on the repository's `master` branch (moves) | None | `scripts/data/download_all.py` (`TRACES`) | Our copy is unchanged since first download |
| RCAEval RE2 (v0.1) | Hugging Face `main` (moves) | Not checked | `data/rcaeval_sha256.txt` | Our copy is unchanged |
| FreeInference | Hugging Face revision `bb26cf7` (immutable) | Hugging Face LFS SHA-256 per file: checked for the files downloaded whole (manifests, sessions, table descriptions); **not** for the request tables, whose fifteen columns were read by HTTP range requests and rewritten here, so the whole-file digest could not be compared | `data/production/freeinference/files.sha256` (the rewritten column subsets) | Whole files equal the publisher's at that revision; the request columns come from that immutable revision but were not checksum-verified |
| BurstGPT | Release tag `v2.0` (a maintainer can replace release assets) | None used | `data/production/burstgpt/files.sha256` | Our copy is unchanged; equality with the original release is not shown |
| GenTD26 | Repository commit `3858992` (git hashes pin content) | Git object hashes | Derived tables only | The analysed files are those of that commit |
| Coding agent | Release `ghcp-coding-agent-2026` | None published | `data/production/ghcp/files.sha256`, pushed 83 s before the TEST archives were first opened | The analysed TEST archives are the ones present before they were read; equality with the release is not shown |
| One-year serving trace | Hugging Face revision `85722e6` (immutable) | Hugging Face LFS SHA-256 per shard: **not** checked, because only four columns of selected row groups were read by HTTP range requests | `data/production/chutes/files.sha256` (the extracted subsets, written at extraction) | The analysed rows come from that immutable revision; they were not checksum-verified against the publisher's digests |

## Candidate datasets checked and not used

Each was checked for what SIT needs: request-level latency with timestamps, enough requests per
window, and enough time for TRAIN, CAL-A, CAL-B and TEST.

| Dataset | What it holds | Why it is not used |
|---|---|---|
| Azure LLM inference traces 2023 and 2024 ([repository](https://github.com/Azure/AzurePublicDataset)) | Arrival times and input/output token counts | No latency: usable only as arrivals for a replay (Campaign A uses the 2023 trace that way) |
| Azure multimodal (LMM) inference trace 2025 | Arrivals, image counts and token counts | No latency |
| Azure Functions traces 2019 and 2021 | Per-function execution-time distributions (2019) and per-invocation durations (2021) | Serverless function execution, not LLM serving; no SLO-relevant request latency |
| Alibaba `cluster-trace-v2026-maas` ([repository](https://github.com/alibaba/clusterdata)) | Six months of instance metrics; one week of hourly application metrics including mean TTFT and TPOT | Hourly means only: no distribution within a window, no tail quantiles |
| Alibaba `cluster-trace-microservices-v2021` | Twelve hours of microservice call graphs with per-call response times | Twelve hours cannot hold four chronological splits; microservices, not LLM serving; v0.1's RCAEval already covers microservice latency |
