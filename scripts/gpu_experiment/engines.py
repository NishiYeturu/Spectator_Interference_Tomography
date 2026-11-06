"""Serving engines, models and the exact server commands of the GPU study (docs/GPU_EXPERIMENT.md).

Every identifier here was checked on 2026-11-04 against the publisher's index: model revisions
are Hugging Face commit hashes, package versions are the current PyPI releases. The study has
**not** been run; these are the commands it will run.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

#: Two meaningfully different open-weight instruction models (Apache-2.0, ungated).
MODELS = {
    "small": {
        "id": "Qwen/Qwen2.5-1.5B-Instruct",
        "revision": "989aa7980e4cf806f80c7fef2b1adb7bc71aa306",
        "params": 1_543_714_304,
        "weights_gib_bf16": 2.9,
    },
    "large": {
        "id": "Qwen/Qwen2.5-7B-Instruct",
        "revision": "a09a35458c702b33eeacc393d103063234e8bc28",
        "params": 7_615_616_512,
        "weights_gib_bf16": 14.2,
    },
}
#: Pinned engine and benchmark versions (PyPI, 2026-11-04).
VERSIONS = {"vllm": "0.33.0", "sglang": "0.5.23", "aiperf": "0.13.0"}


#: Engine start-up, warm-up and teardown per run, assumed until the pilot measures them (seconds).
#: The study starts a fresh engine for every run (``LIFECYCLE``), so this is paid once per run.
OVERHEAD_S = {"vllm": 300.0, "sglang": 300.0, "fake": 5.0}
#: One engine process per run: start, wait until healthy, send ``WARMUP_REQUESTS`` unrecorded
#: requests, settle for ``SETTLE_S``, run, stop the engine and wait for GPU memory to be released.
#: Runs are thereby independent of one another's cache, allocator and scheduler state.
LIFECYCLE = "per-run"
WARMUP_REQUESTS = 16
SETTLE_S = 10.0


def base_url(completions_url: str) -> str:
    """``http://host:port`` of a ``.../v1/completions`` URL (health, models and metrics live there)."""
    suffix = "/v1/completions"
    if not completions_url.endswith(suffix):
        raise ValueError(f"expected a URL ending in {suffix}, got {completions_url!r}")
    return completions_url[: -len(suffix)]


@dataclass(frozen=True)
class EngineConfig:
    engine: str  #: "vllm", "sglang" or "fake" (CPU stand-in for dry runs)
    model: str  #: key of MODELS
    port: int = 8000
    mem_fraction: float = 0.6  #: GPU memory share for weights + KV cache
    max_num_seqs: int = 256  #: batch (scheduler) limit
    chunked_prefill: bool = True
    fake_args: tuple[str, ...] = ()  #: extra fake_server.py options (dry runs only)

    def served_model(self) -> str:
        """The model name clients must send (and ``/v1/models`` must list)."""
        return "fake" if self.engine == "fake" else str(MODELS[self.model]["id"])

    def command(self) -> list[str]:
        m = MODELS[self.model]
        if self.engine == "vllm":
            cmd = [
                sys.executable, "-m", "vllm.entrypoints.openai.api_server",
                "--model", m["id"], "--revision", m["revision"], "--port", str(self.port),
                "--gpu-memory-utilization", str(self.mem_fraction),
                "--max-num-seqs", str(self.max_num_seqs), "--disable-log-requests",
                "--seed", "0",
            ]  # fmt: skip
            if self.chunked_prefill:
                cmd.append("--enable-chunked-prefill")
            return cmd
        if self.engine == "sglang":
            return [
                sys.executable, "-m", "sglang.launch_server",
                "--model-path", m["id"], "--revision", m["revision"], "--port", str(self.port),
                "--mem-fraction-static", str(self.mem_fraction),
                "--max-running-requests", str(self.max_num_seqs),
                "--enable-metrics", "--random-seed", "0",
            ]  # fmt: skip
        if self.engine == "fake":
            return [
                sys.executable, str(Path(__file__).resolve().parent / "fake_server.py"),
                "--port", str(self.port), "--max-concurrency", str(self.max_num_seqs),
                *self.fake_args,
            ]  # fmt: skip
        raise ValueError(f"unknown engine {self.engine!r}")

    def health_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/health"

    def metrics_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/metrics"

    def queue_gauges(self) -> tuple[str, ...]:
        """Prometheus gauges that give the engine-side queue (server-internal, not client time)."""
        return {
            "vllm": ("vllm:num_requests_running", "vllm:num_requests_waiting",
                     "vllm:gpu_cache_usage_perc"),
            "sglang": ("sglang:num_running_reqs", "sglang:num_queue_reqs",
                       "sglang:token_usage"),
            "fake": ("fake:num_requests_running", "fake:num_requests_waiting"),
        }[self.engine]  # fmt: skip


def fits(model: str, gpu_gib: float, mem_fraction: float, kv_min_gib: float = 4.0) -> bool:
    """Whether weights plus a minimum KV cache fit in the engine's share of GPU memory.

    The study refuses configurations that would only "barely fit": swapping, preemption storms or
    out-of-memory errors would make the latency measurements uninterpretable.
    """
    return MODELS[model]["weights_gib_bf16"] + kv_min_gib <= gpu_gib * mem_fraction  # type: ignore[operator]
