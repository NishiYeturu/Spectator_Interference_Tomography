# Data

Every dataset the analysis reads, where it comes from, its license, and how to verify it.

## 1. CPU testbed campaign (primary; produced for this project)

**Location:** `data/testbed/campaign-2026-11/` (committed). **License:** CC-BY-4.0 (the
measurements); the code that produced them is Apache-2.0. The logs contain no personal data:
prompts are random token ids and outputs are discarded.

**What it is.** 28 runs of 20 minutes executed in order on one 2-vCPU cloud VM (Intel Xeon
@ 2.10 GHz, Linux 6.18, no GPU). Each run starts a fresh llama.cpp `llama-server`
(commit `bee23322f1baa3d2dd16b8339bed6aff4a8eb663`, 2 threads, 8 slots, continuous batching,
host prompt cache off), replays its own segment of the Azure conversation trace open-loop at an
exact mean rate, and runs a seeded noisy-neighbor schedule (CPU or memory-bandwidth contention).
Runs `conv-01`-`conv-16` and the replication runs `conv-17`-`conv-24` (deviation D5) serve
SmolLM2-360M-Instruct (Q8_0) at 2.5 req/s; `shift-01`-`shift-04` serve Qwen2.5-0.5B-Instruct
(Q4_K_M) at 1.8 req/s (deviation D4). Splits are in `docs/PROTOCOL.md` section 3.1 and
`campaign.json`. The runs were executed in chunks of at most five, with CPU-heavy build work only
in the gaps between chunks from `conv-03` on (deviation D7).

**Files per run** (`<run_id>/`):

| File | Contents |
|---|---|
| `manifest.json` | run id, seed, trace, rate, duration, load start (Unix time), server command, model file and SHA-256, llama.cpp and repository commits, Python and platform |
| `requests_plan.jsonl` | the replay plan: request id, offset from load start (s), prompt and output token counts |
| `requests.csv` | per request: `rid`, `t_sched`, `t_send`, `t_first` (first streamed token), `t_done`, `n_in`, `n_out_req`, `n_out`, `status` (`ok`, `timeout` after 120 s, or `error_*`), server-reported `prompt_ms` and `predicted_ms` |
| `schedule.json` | interference episodes drawn before the run (start, ramp, plateau, intensity, kind) |
| `interference.jsonl` | actual episode start and end times (Unix and relative), as executed |
| `sysmon.csv` | 1 Hz: CPU busy and hypervisor steal fractions, load average, the server's processing and deferred request gauges, server resident memory (MB) |
| `server.log.gz` | the inference server's own log |

All times are Unix seconds from the VM's clock. The latency metric (TTFT) is
`t_first - t_send`, measured by the client on the same host.

**Build-harness activity.** The analysis code was written on the same VM while the campaign
ran. CPU-heavy commands were run at the lowest scheduling priority and their start and end times
are logged in `harness_activity.log` (one `start <unix> <command>` / `end <unix> rc=<code>` pair
per command; `--- gap ...` lines mark the gaps between chunks). Light commands (editing, git,
linting; each well under a second of CPU) were not logged. Low priority did not prevent long
commands from disturbing two TRAIN runs (deviation D7), so from `conv-03` on heavy commands ran
only between chunks. `experiments/harness_sensitivity.py` repeats the primary analysis without
the windows that overlap a logged interval and recomputes the SLO without the affected TRAIN
windows, and `python -m experiments.run_eval testbed --slo-harness-free --primary-alpha-only`
repeats the TEST analysis at that SLO (both post hoc; results in the paper's appendix).
`campaign.log` is the runner's own log of every chunk and run.

**Earlier attempts (kept, never analyzed).** `campaign-2026-11-aborted/` (deviation D2: the
first run was killed by the out-of-memory killer) and `campaign-2026-11-attempt2/` (deviation
D4: per-run arrival rates deviated from the target; stopped during the third run). No detector
was run on either.

<!-- INVENTORY -->

## 2. Azure LLM inference traces (2023)

**Files:** `data/traces/AzureLLMInferenceTrace_conv.csv` (SHA-256
`2f1e5b666d4e3055fdbba98598ce2ec307767b9064e03e2fa46676dbcc7d0bf8`) and
`AzureLLMInferenceTrace_code.csv` (`54e9a6d2a4bd06ba1e060304b900abbc74cbea53de96506e60fe5bb4f2277fb6`),
committed. **Source:** <https://github.com/Azure/AzurePublicDataset> (`data/`), released with
Patel et al., *Splitwise*, ISCA 2024. **License:** CC-BY-4.0. Columns: `TIMESTAMP`,
`ContextTokens`, `GeneratedTokens`; one hour of production requests each. Only the conversation
trace drives the campaign; the code trace is kept because the pre-registered protocol named it
(see D4 for why it was not usable on this host). `make data` verifies both checksums.

## 3. RCAEval RE2 (secondary; public benchmark)

**Location:** `data/external/rcaeval/` (git-ignored; about 2.5 GB). Fetch with
`python -m scripts.data.download_all`, which downloads the 180 RE2 Online Boutique and Train
Ticket cases (`inject_time.txt`, `traces.parquet`, `metrics.parquet` per case, plus the
`cases.parquet` index) from the authors' Hugging Face mirror
<https://huggingface.co/datasets/phamquiluan/RCAEval> and checks them against
`data/rcaeval_sha256.txt`. **Original release:** Zenodo record 14590730
(DOI 10.5281/zenodo.14590730), from Pham et al., *RCAEval: A Benchmark for Root Cause Analysis
of Microservice Systems with Telemetry Data*, WWW 2025 companion. **License:** MIT (GitHub and
Hugging Face) and CC-BY-4.0 (Zenodo); either permits this use with attribution.

Each case is one run of about 24 minutes with a single fault (CPU, memory, disk or socket stress,
network delay or loss) injected into one service at a logged time and left on. The analysis uses
the end-to-end latency of user-facing requests (root spans of `frontend` for Online Boutique;
root spans whose operation starts with an HTTP method for Train Ticket), as fixed in protocol
addendum A before any detector was run on these data.

## 4. Models

| Model | File | SHA-256 | Source | License |
|---|---|---|---|---|
| SmolLM2-360M-Instruct, Q8_0 | `smollm2-360m-instruct-q8_0.gguf` | `48ab3034d0dd401fbc721eb1df3217902fee7dab9078992d66431f09b7750201` | `HuggingFaceTB/SmolLM2-360M-Instruct-GGUF` | Apache-2.0 |
| Qwen2.5-0.5B-Instruct, Q4_K_M | `qwen2.5-0.5b-instruct-q4_k_m.gguf` | `74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db` | `Qwen/Qwen2.5-0.5B-Instruct-GGUF` | Apache-2.0 |

Weights are not committed; `scripts/cpu_testbed/README.md` has the download commands.

## 5. Synthetic data

Generated on the fly by `src/sit/synthetic.py` (a k-server FIFO queue with scheduled slowdown
episodes and optional drift) from fixed seeds; never used as headline evidence and labeled
"synthetic" wherever reported.
