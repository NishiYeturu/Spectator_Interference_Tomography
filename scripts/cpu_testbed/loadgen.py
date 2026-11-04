"""Open-loop load generator for llama.cpp's server (``/completion`` streaming API).

Requests are sent at their scheduled times whether or not earlier ones have finished (open
loop), so queueing under interference shows up in the latencies instead of being hidden by a
closed-loop client. For each request we record, client-side: send time, time of the first
streamed token, completion time, token counts, status, and the server's own timing breakdown.

Prompts are fixed-length lists of token ids drawn from a seeded generator (prefix caching is
disabled), and generation ignores end-of-sequence so each request produces exactly ``n_out``
tokens. Output text quality is irrelevant to latency measurements.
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
]


async def _one(
    client: httpx.AsyncClient,
    url: str,
    req: dict,
    ids: list[int],
    t0: float,
    timeout_s: float,
    writer: csv.DictWriter,
    fh,
) -> None:
    body = {
        "prompt": ids,
        "n_predict": req["n_out"],
        "ignore_eos": True,
        "cache_prompt": False,
        "stream": True,
        "temperature": 0.0,
        "top_k": 1,
        "samplers": ["top_k"],
    }
    t_send = time.time()
    t_first = float("nan")
    n_out = 0
    status = "ok"
    timings: dict = {}
    try:
        async with asyncio.timeout(timeout_s):
            async with client.stream("POST", url, json=body) as resp:
                if resp.status_code != 200:
                    status = f"http_{resp.status_code}"
                else:
                    async for line in resp.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        chunk = json.loads(line[5:].strip())
                        toks = chunk.get("tokens") or []
                        if toks:
                            n_out += len(toks)
                            if t_first != t_first:  # NaN check: first token
                                t_first = time.time()
                        if chunk.get("stop"):
                            timings = chunk.get("timings", {}) or {}
                            break
    except TimeoutError:
        status = "timeout"
    except httpx.HTTPError as exc:
        status = f"error_{type(exc).__name__}"
    t_done = time.time()
    writer.writerow(
        {
            "rid": req["rid"],
            "t_sched": t0 + req["t_offset"],
            "t_send": t_send,
            "t_first": t_first,
            "t_done": t_done,
            "n_in": len(ids),
            "n_out_req": req["n_out"],
            "n_out": n_out,
            "status": status,
            "prompt_ms": timings.get("prompt_ms", ""),
            "predicted_ms": timings.get("predicted_ms", ""),
        }
    )
    fh.flush()


async def drive(
    requests: list[dict],
    url: str,
    t0: float,
    out: Path,
    seed: int,
    timeout_s: float,
    vocab_lo: int,
    vocab_hi: int,
) -> None:
    rng = np.random.default_rng(seed)
    prompts = [rng.integers(vocab_lo, vocab_hi, size=r["n_in"]).tolist() for r in requests]
    limits = httpx.Limits(max_connections=1024, max_keepalive_connections=64)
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
                    asyncio.create_task(_one(client, url, req, ids, t0, timeout_s, writer, fh))
                )
            await asyncio.gather(*tasks)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--requests", required=True, help="JSONL from workload.py")
    ap.add_argument("--url", default="http://127.0.0.1:8080/completion")
    ap.add_argument("--t0", type=float, required=True, help="wall-clock load start")
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--timeout", type=float, default=120.0)
    ap.add_argument("--vocab-lo", type=int, default=1000)
    ap.add_argument("--vocab-hi", type=int, default=20000)
    a = ap.parse_args()
    reqs = [json.loads(x) for x in Path(a.requests).read_text().splitlines() if x.strip()]
    asyncio.run(drive(reqs, a.url, a.t0, Path(a.out), a.seed, a.timeout, a.vocab_lo, a.vocab_hi))


if __name__ == "__main__":
    main()
