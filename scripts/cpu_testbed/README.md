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

## One run

```bash
python scripts/cpu_testbed/run_one.py --run-id demo --seed 1 --trace conv --rate 2.5 \
  --duration 1200 --length-scale 32 --parallel 8 --threads 2 \
  --model smollm2-360m-instruct-q8_0.gguf --server-bin llama.cpp/build/bin/llama-server \
  --llama-dir llama.cpp --out-dir data/testbed/demo
```

## The pre-registered campaign

```bash
python scripts/cpu_testbed/run_campaign.py --model ... --server-bin ... --llama-dir ...
```

20 runs of 20 minutes, executed in order (about 7 hours on a 2-vCPU VM). Splits and parameters
are fixed in `run_campaign.py` and `docs/PROTOCOL.md`. Rates were sized for a 2-vCPU host
(about 60-70% CPU busy without interference; see `docs/DEVIATIONS.md`, D2); on a different machine, re-size `--rate` with a short
pilot so quiet utilization is similar, and record it as a deviation.

## Files per run

| File | Contents |
|---|---|
| `requests.csv` | per request: scheduled/send/first-token/done times, token counts, status, server timings |
| `schedule.json` | interference episodes drawn before the run |
| `interference.jsonl` | actual episode start/end wall-clock times |
| `sysmon.csv` | 1 Hz CPU busy, hypervisor steal, load, server queue gauges |
| `manifest.json` | seeds, commits, model hash, host, server command |
