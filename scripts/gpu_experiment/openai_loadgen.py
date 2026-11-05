"""Open-loop load generator for OpenAI-compatible completion servers (vLLM, SGLang, llama.cpp).

Same request plan and output schema as ``scripts/cpu_testbed/loadgen.py``, so the analysis code
runs unchanged on GPU results. Prompts are token-id lists (``/v1/completions`` accepts them),
generation ignores end-of-sequence and is capped at the planned number of tokens, and the first
streamed token gives TTFT.

Measurement boundary: every time is taken in this client process (``time.time()`` when the
request is sent, when the first text chunk arrives, when each later chunk arrives, and when the
stream ends), so TTFT, inter-token latency (ITL), time per output token (TPOT) and end-to-end
latency all include the network path and the client's own scheduling. They are client-observed,
not server-internal, times. Per request the file stores the TTFT, the last-token time and ITL
percentiles over the gaps between consecutive text chunks. TPOT is
``(t_last - t_first) / (n_chunks - 1)``. Engines may pack several tokens into one chunk, so ITL is
per chunk.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import time
from pathlib import Path

import httpx
import numpy as np

FIELDS = [
    "rid",
    "t_sched",
    "t_send",
    "t_first",
    "t_done",
    "n_in",
    "n_out_req",
    "n_out",
    "status",
    "prompt_ms",
    "predicted_ms",
    "t_last",
    "n_chunks",
    "itl_p50_ms",
    "itl_p95_ms",
    "itl_max_ms",
]


async def _one(
    client: httpx.AsyncClient,
    url: str,
    model: str,
    req: dict,
    ids: list[int],
    t0: float,
    timeout_s: float,
    writer: csv.DictWriter,
    fh,
) -> None:
    body = {
        "model": model,
        "prompt": ids,
        "max_tokens": req["n_out"],
        "min_tokens": req["n_out"],
        "ignore_eos": True,
        "temperature": 0.0,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    t_send = time.time()
    state: dict[str, object] = {"t_first": float("nan"), "n_out": 0, "status": "ok"}
    chunk_times: list[float] = []

    async def stream() -> None:
        async with client.stream("POST", url, json=body) as resp:
            if resp.status_code != 200:
                state["status"] = f"http_{resp.status_code}"
                return
            async for line in resp.aiter_lines():
                if not line.startswith("data:"):
                    continue
                payload = line[5:].strip()
                if payload == "[DONE]":
                    break
                chunk = json.loads(payload)
                usage = chunk.get("usage")
                if usage:
                    state["n_out"] = int(usage.get("completion_tokens", state["n_out"]))
                choices = chunk.get("choices") or []
                if choices and choices[0].get("text") is not None:
                    now = time.time()
                    chunk_times.append(now)
                    if not chunk_times[:-1]:
                        state["t_first"] = now

    try:
        # asyncio.wait_for rather than asyncio.timeout, which needs Python 3.11; the package
        # supports 3.10, where asyncio.TimeoutError is not yet the builtin TimeoutError.
        await asyncio.wait_for(stream(), timeout_s)
    except (asyncio.TimeoutError, TimeoutError):
        state["status"] = "timeout"
    except httpx.HTTPError as exc:
        state["status"] = f"error_{type(exc).__name__}"
    t_first = float(state["t_first"])  # type: ignore[arg-type]
    n_out = int(state["n_out"])  # type: ignore[call-overload]
    status = str(state["status"])
    gaps = np.diff(chunk_times) * 1000.0 if len(chunk_times) > 1 else np.zeros(0)
    writer.writerow(
        {
            "rid": req["rid"],
            "t_sched": t0 + req["t_offset"],
            "t_send": t_send,
            "t_first": t_first,
            "t_done": time.time(),
            "n_in": len(ids),
            "n_out_req": req["n_out"],
            "n_out": n_out,
            "status": status,
            "prompt_ms": "",
            "predicted_ms": "",
            "t_last": chunk_times[-1] if chunk_times else float("nan"),
            "n_chunks": len(chunk_times),
            "itl_p50_ms": float(np.percentile(gaps, 50)) if gaps.size else float("nan"),
            "itl_p95_ms": float(np.percentile(gaps, 95)) if gaps.size else float("nan"),
            "itl_max_ms": float(gaps.max()) if gaps.size else float("nan"),
        }
    )
    fh.flush()


async def drive(
    requests: list[dict],
    url: str,
    model: str,
    t0: float,
    out: Path,
    seed: int,
    timeout_s: float,
    vocab_lo: int,
    vocab_hi: int,
) -> None:
    rng = np.random.default_rng(seed)
    prompts = [rng.integers(vocab_lo, vocab_hi, size=r["n_in"]).tolist() for r in requests]
    limits = httpx.Limits(max_connections=2048, max_keepalive_connections=128)
    async with httpx.AsyncClient(timeout=None, limits=limits) as client:
        with open(out, "w", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=FIELDS)
            writer.writeheader()
            tasks = []
            for req, ids in zip(requests, prompts, strict=True):
                delay = t0 + req["t_offset"] - time.time()
                if delay > 0:
                    await asyncio.sleep(delay)
                tasks.append(
                    asyncio.create_task(
                        _one(client, url, model, req, ids, t0, timeout_s, writer, fh)
                    )
                )
            await asyncio.gather(*tasks)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--requests", required=True)
    ap.add_argument("--url", default="http://127.0.0.1:8000/v1/completions")
    ap.add_argument("--model", required=True, help="model name as served")
    ap.add_argument("--t0", type=float, required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--timeout", type=float, default=120.0)
    ap.add_argument("--vocab-lo", type=int, default=1000)
    ap.add_argument("--vocab-hi", type=int, default=20000)
    a = ap.parse_args()
    reqs = [json.loads(x) for x in Path(a.requests).read_text().splitlines() if x.strip()]
    asyncio.run(
        drive(reqs, a.url, a.model, a.t0, Path(a.out), a.seed, a.timeout, a.vocab_lo, a.vocab_hi)
    )


if __name__ == "__main__":
    main()
