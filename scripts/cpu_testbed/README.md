# CPU testbed: real LLM serving under scheduled noisy-neighbor interference

This testbed produces SIT's primary real dataset on any Linux machine without a GPU. It runs an
open-source inference server (llama.cpp `llama-server`), replays a public LLM request trace
against it open-loop, and injects CPU and memory-bandwidth contention from a seeded schedule
whose actual start and end times are logged. Breaches are defined from the measured latencies
alone; the interference log is used for attribution, not for labels.

## Setup (once)

```bash
git clone https://github.com/ggml-org/llama.cpp && cd llama.cpp
cmake -B build -DCMAKE_BUILD_TYPE=Release -DLLAMA_CURL=OFF -DGGML_NATIVE=ON
cmake --build build --target llama-server -j
curl -L -o smollm2-360m-instruct-q8_0.gguf \
  https://huggingface.co/HuggingFaceTB/SmolLM2-360M-Instruct-GGUF/resolve/main/smollm2-360m-instruct-q8_0.gguf
# expected SHA-256: 48ab3034d0dd401fbc721eb1df3217902fee7dab9078992d66431f09b7750201
python -m pip install -e ".[testbed]"
```

The load generator (`loadgen.py`) needs Python 3.11 or later, because it uses `asyncio.timeout`.
It is kept exactly as it ran for Campaigns A and B (Python 3.13); the rest of the package,
including the GPU harness, supports Python 3.10. It takes request times from the wall clock
(`time.time()`), so a clock step during a run would distort latencies. The committed logs show no
sign of one: in every run folder of both campaigns there is no negative TTFT or duration, no
backward step of the send times larger than 10 ms, and no send lag above 0.25 s (remediation
finding N9). New campaigns should use the GPU harness's load generator, which measures durations
on the monotonic clock.

## One run

```bash
python scripts/cpu_testbed/run_one.py --run-id demo --seed 1 --trace conv --rate 2.5 \
  --duration 1200 --length-scale 32 --parallel 8 --threads 2 \
  --model smollm2-360m-instruct-q8_0.gguf --server-bin llama.cpp/build/bin/llama-server \
  --llama-dir llama.cpp --out-dir data/testbed/demo
```

## The pre-registered campaign

```bash
curl -L -o qwen2.5-0.5b-instruct-q4_k_m.gguf \
  https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/main/qwen2.5-0.5b-instruct-q4_k_m.gguf
# expected SHA-256: 74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db
python scripts/cpu_testbed/run_campaign.py --model smollm2-360m-instruct-q8_0.gguf \
  --shift-model qwen2.5-0.5b-instruct-q4_k_m.gguf --server-bin ... --llama-dir ...
```

28 runs of 20 minutes, executed in order (about 10 hours on a 2-vCPU VM): 16 runs serving
SmolLM2-360M at 2.5 req/s, then 4 transfer runs serving Qwen2.5-0.5B at 1.8 req/s (deviation
D4), then 8 replication runs like the first 16 (deviation D5). Every run's mean arrival rate
equals its target exactly. Run nothing CPU-heavy on the same machine while a run is active,
even at low priority (deviation D7); `--only <run ids>` runs a subset, so long campaigns can be
split into chunks with the heavy work in between. Splits and parameters
are fixed in `run_campaign.py` and `docs/PROTOCOL.md`. Rates were sized for a 2-vCPU host
(about 60-70% CPU busy without interference; see `docs/DEVIATIONS.md`, D2); on a different machine, re-size `--rate` with a short
pilot so quiet utilization is similar, and record it as a deviation.

## Campaign B (v0.2)

```bash
python scripts/cpu_testbed/run_campaign_b.py --model smollm2-360m-instruct-q8_0.gguf \
  --server-bin llama.cpp/build/bin/llama-server --llama-dir llama.cpp
```

23 runs of 20 minutes serving SmolLM2-360M at 2.5 req/s with a denser interference schedule
(`docs/PROTOCOL_B.md`, registered before the first run): TRAIN `b-01` to `b-04`, CAL-A `b-05` to
`b-07`, CAL-B `b-08`, `b-09`, TEST `b-10` to `b-23`. The raw logs are committed in
`data/testbed/campaign-2026-11b/`, and the registered analysis can be re-run from them
(`python -m experiments.reverify.rerun campaign-b`, `docs/REMEDIATION.md`). The load generator
and the server share the 2-vCPU host, as in Campaign A.

## Files per run

| File | Contents |
|---|---|
| `requests.csv` | per request: scheduled/send/first-token/done times, token counts, status, server timings |
| `schedule.json` | interference episodes drawn before the run |
| `interference.jsonl` | actual episode start/end wall-clock times |
| `sysmon.csv` | 1 Hz CPU busy, hypervisor steal, load, server queue gauges |
| `manifest.json` | seeds, commits, model hash, host, server command |
