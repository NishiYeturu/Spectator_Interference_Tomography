"""Benchmarks of the operations platform (``sit.ops``): engine, durability, HTTP ingest, gateway.

    python -m experiments.bench_ops [--quick] [--only engine,checkpoint,service,gateway]

Run on an otherwise idle machine; the local cluster is paused (``docker pause``) while this runs.
Every number is reported with the hardware it came from (``results/bench-ops/meta.json``).

1. **Engine scaling** (1 to 10,000 streams). Synthetic requests, five lifecycle events each,
   20 requests per stream per 60 s window, delivered in batches of 500 events as the service
   delivers them; three SLOs (the reference ``deploy/config/slo.yaml``). Measured: ingest time
   per event, the time of the ``advance`` that closes one window for every stream (SLO
   classification, sketches, exact burn rates, alert evaluation), the engine's pickled size and
   the process's resident memory per stream.
2. **Checkpoint and recovery** at the same scales: ``save_state`` time and size, ``load_state``
   time.
3. **Service over HTTP**: ``sit serve`` in a subprocess and four concurrent clients posting
   batches of 500 request summaries (arrival, first token, completion: three lifecycle events
   each) for 20 s, for each journal ``fsync`` mode (always, interval, never): sustained requests
   and events per second, and acknowledgement latency percentiles (``ack: durable``).
4. **Gateway overhead**: 400 streaming requests to the fake engine directly and through the
   gateway (which also emits telemetry to a running monitor): the difference in time to first
   token and end-to-end latency.

5. **Profile** (``--only profile``): cProfile of the engine's ingest and window close at 1,000
   streams; the 25 functions with the most cumulative and own time.

Output: ``results/bench-ops/*.json`` (``--out`` for another directory, e.g. to measure an older
version of the library with the same harness: ``PYTHONPATH=<old checkout>/src``).
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import gc
import json
import os
import pickle
import platform
import random
import socket
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import numpy as np

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "results" / "bench-ops"
T0 = 1_800_000_000.0


def _rss_mib() -> float:
    with open("/proc/self/statm") as f:
        pages = int(f.read().split()[1])
    return pages * os.sysconf("SC_PAGE_SIZE") / 2**20


def _pcts(xs: list[float], scale: float = 1e3) -> dict[str, float]:
    a = np.asarray(xs) * scale
    return {"p50": float(np.percentile(a, 50)), "p95": float(np.percentile(a, 95)),
            "p99": float(np.percentile(a, 99)), "max": float(a.max()), "n": len(xs)}  # fmt: skip


# ----------------------------------------------------------------------------- 1, 2: the engine


def _engine(streams: int):  # type: ignore[no-untyped-def]
    from sit.ops.engine import Engine, EngineConfig
    from sit.ops.slo import load_slo_config

    cfg = EngineConfig(width_s=60.0, allowed_lateness_s=30.0, request_timeout_s=180.0,
                       dedup_retention_s=600.0, max_streams=max(streams, 1) * 2,
                       max_close_per_advance=10_000, t0=T0)  # fmt: skip
    return Engine(cfg, load_slo_config(REPO / "deploy/config/slo.yaml"))


def _window_events(streams: int, k: int, per_window: int, rng: random.Random) -> list[Any]:
    from sit.ops.events import Event, Phase

    out = []
    w0 = T0 + k * 60.0
    for s in range(streams):
        name = f"chat/s{s}"
        for i in range(per_window):
            t = w0 + rng.uniform(0.0, 50.0)
            ttft = rng.lognormvariate(-1.0, 0.5)
            rid = f"{k}-{i}"
            out += [Event(name, rid, Phase.ARRIVED, t, streaming=True),
                    Event(name, rid, Phase.ADMITTED, t + 0.001),
                    Event(name, rid, Phase.STARTED, t + 0.002),
                    Event(name, rid, Phase.FIRST_TOKEN, t + ttft),
                    Event(name, rid, Phase.COMPLETED, t + ttft + rng.uniform(0.2, 3.0),
                          output_tokens=24)]  # fmt: skip
    return out


def engine_scaling(scales: list[int], windows: int, per_window: int) -> list[dict[str, Any]]:
    rows = []
    for n in scales:
        gc.collect()
        rss0 = _rss_mib()
        eng = _engine(n)
        rng = random.Random(n)
        ingest_s, events, advance = 0.0, 0, []
        for k in range(windows):
            evs = _window_events(n, k, per_window, rng)
            t = time.perf_counter()
            for i in range(0, len(evs), 500):
                eng.ingest(evs[i : i + 500])
            ingest_s += time.perf_counter() - t
            events += len(evs)
            t = time.perf_counter()
            eng.advance(T0 + (k + 1) * 60.0 + 30.0 + 0.5)  # closes window k for every stream
            advance.append(time.perf_counter() - t)
        state = pickle.dumps(eng, protocol=5)
        rows.append({
            "streams": n, "windows": windows, "events": events,
            "ingest_us_per_event": ingest_s / events * 1e6,
            "ingest_events_per_s": events / ingest_s,
            "advance_s_median": statistics.median(advance),
            "advance_us_per_stream": statistics.median(advance) / n * 1e6,
            "state_bytes": len(state), "state_bytes_per_stream": len(state) / n,
            "rss_added_mib": _rss_mib() - rss0, "rss_kib_per_stream": (_rss_mib() - rss0) * 1024 / n,
        })  # fmt: skip
        print(json.dumps(rows[-1]), flush=True)
        del eng, state
    return rows


def checkpoints(scales: list[int], per_window: int) -> list[dict[str, Any]]:
    from sit.ops.state import load_state, save_state

    rows = []
    key = b"k" * 32
    for n in scales:
        eng = _engine(n)
        rng = random.Random(n)
        for k in range(2):
            evs = _window_events(n, k, per_window, rng)
            for i in range(0, len(evs), 500):
                eng.ingest(evs[i : i + 500])
            eng.advance(T0 + (k + 1) * 60.0 + 30.5)
        with tempfile.TemporaryDirectory() as d:
            saves, loads = [], []
            for _ in range(3):
                t = time.perf_counter()
                p = save_state(eng, d, seq=1, key=key, keep=1)
                saves.append(time.perf_counter() - t)
                t = time.perf_counter()
                load_state(p, key=key)
                loads.append(time.perf_counter() - t)
            size = p.stat().st_size
        rows.append({"streams": n, "save_s_median": statistics.median(saves),
                     "load_s_median": statistics.median(loads), "bytes": size})  # fmt: skip
        print(json.dumps(rows[-1]), flush=True)
    return rows


# --------------------------------------------------------------------------- 3: HTTP ingestion


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_http(url: str, timeout: float = 30.0) -> None:
    import urllib.request

    end = time.time() + timeout
    while time.time() < end:
        try:
            with urllib.request.urlopen(url, timeout=1):  # nosec B310
                return
        except Exception:
            time.sleep(0.2)
    raise RuntimeError(f"{url} did not come up")


def _service_config(d: Path, port: int, fsync: str) -> Path:
    (d / "ingest").write_text("i" * 32)
    (d / "oper").write_text("o" * 32)
    (d / "hook").write_text("h" * 32)
    (d / "slo.yaml").write_text((REPO / "deploy/config/slo.yaml").read_text())
    cfg = f"""apiVersion: sit/v1
kind: ServiceConfig
revision: bench
engine: {{window: 60s, allowed_lateness: 30s, request_timeout: 180s, dedup_retention: 600s,
         max_future: 3600s, streams: ["chat/*"]}}
slo_file: slo.yaml
storage: {{dir: state, fsync: {fsync}, fsync_interval: 200ms, checkpoint_interval: 60s}}
server: {{listen: "127.0.0.1:{port}", tick: 1s, queue_batches: 256, ack: durable}}
auth: {{ingest_token_file: ingest, operator_token_file: oper, webhook_token_file: hook}}
"""
    (d / "sit.yaml").write_text(cfg)
    return d / "sit.yaml"


async def _post_load(url: str, seconds: float, clients: int, batch: int) -> dict[str, Any]:
    import aiohttp

    lat: list[float] = []
    sent = refused = 0
    t_end = time.perf_counter() + seconds
    now = time.time()

    async def one(c: int) -> None:
        nonlocal sent, refused
        i = 0
        async with aiohttp.ClientSession(headers={"Authorization": "Bearer " + "i" * 32}) as s:
            while time.perf_counter() < t_end:
                recs = []
                for j in range(batch):
                    rid = f"c{c}-{i}-{j}"
                    t = now - 10 + (i % 50) * 0.1
                    recs.append({"stream": f"chat/s{(i + j) % 100}", "id": rid, "outcome": "ok",
                                 "t_arrival": t, "t_first_token": t + 0.3, "t_end": t + 1.0,
                                 "output_tokens": 24})  # fmt: skip
                body = "\n".join(json.dumps(r) for r in recs).encode()
                t0 = time.perf_counter()
                async with s.post(url, data=body,
                                  headers={"Content-Type": "application/x-ndjson"}) as r:  # fmt: skip
                    await r.read()
                    if r.status == 200:
                        lat.append(time.perf_counter() - t0)
                        sent += len(recs)  # one summary record = one request's lifecycle
                    else:
                        refused += 1
                i += 1

    t0 = time.perf_counter()
    await asyncio.gather(*(one(c) for c in range(clients)))
    elapsed = time.perf_counter() - t0
    # a summary record (arrival, first token, completion) is three lifecycle events
    return {"requests_per_s": sent / elapsed, "events_per_s": 3 * sent / elapsed,
            "batches_refused": refused, "ack_ms": _pcts(lat) if lat else None}  # fmt: skip


def service(seconds: float) -> list[dict[str, Any]]:
    rows = []
    for fsync in ("always", "interval", "never"):
        with tempfile.TemporaryDirectory() as d:
            port = _free_port()
            cfg = _service_config(Path(d), port, fsync)
            p = subprocess.Popen([sys.executable, "-m", "sit.cli", "serve", "--config", str(cfg),
                                  "--log-level", "WARNING"], cwd=d,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)  # fmt: skip
            try:
                _wait_http(f"http://127.0.0.1:{port}/readyz")
                res = asyncio.run(_post_load(f"http://127.0.0.1:{port}/v1/events", seconds,
                                             clients=4, batch=500))  # fmt: skip
            finally:
                p.terminate()
                p.wait(timeout=30)
        rows.append({"fsync": fsync, **res})
        print(json.dumps(rows[-1]), flush=True)
    return rows


# ------------------------------------------------------------------------------ 4: the gateway


async def _stream_requests(url: str, n: int, concurrency: int = 1) -> dict[str, list[float]]:
    """``n`` streamed completions, ``concurrency`` at a time (closed loop: each client sends its
    next request when the previous one finished)."""
    import aiohttp

    ttft: list[float] = []
    e2e: list[float] = []
    # the fake engine serves /v1/completions only; the first run posted chat completions,
    # got 404 from it and recorded no samples (BENCHMARKS.md)
    body = {"model": "m", "stream": True, "max_tokens": 16, "prompt": "hello there"}

    async def client(s: Any, k: int) -> None:
        for _ in range(k):
            t0 = time.perf_counter()
            first = None
            async with s.post(url, json=body) as r:
                async for chunk in r.content.iter_any():
                    if first is None and b'"text"' in chunk:
                        first = time.perf_counter()
            if first is not None:
                ttft.append(first - t0)
                e2e.append(time.perf_counter() - t0)

    conn = aiohttp.TCPConnector(limit=concurrency)
    async with aiohttp.ClientSession(connector=conn) as s:
        await asyncio.gather(*(client(s, n // concurrency) for _ in range(concurrency)))
    return {"ttft": ttft, "e2e": e2e}


def gateway(n: int) -> dict[str, Any]:
    procs = []
    try:
        with tempfile.TemporaryDirectory() as d:
            pe, pm, pg = _free_port(), _free_port(), _free_port()
            cfg = _service_config(Path(d), pm, "interval")
            procs.append(subprocess.Popen([sys.executable, "-m", "sit.cli", "fake-engine", "--listen",
                                           f"127.0.0.1:{pe}", "--prefill-ms", "20", "--decode-ms", "5",
                                           "--slots", "4"], stdout=subprocess.DEVNULL,
                                          stderr=subprocess.DEVNULL))  # fmt: skip
            procs.append(subprocess.Popen([sys.executable, "-m", "sit.cli", "serve", "--config", str(cfg),
                                           "--log-level", "WARNING"], cwd=d, stdout=subprocess.DEVNULL,
                                          stderr=subprocess.DEVNULL))  # fmt: skip
            procs.append(subprocess.Popen([sys.executable, "-m", "sit.cli", "gateway", "--listen",
                                           f"127.0.0.1:{pg}", "--backend", f"a=http://127.0.0.1:{pe}",
                                           "--monitor", f"http://127.0.0.1:{pm}",
                                           "--monitor-token-file", str(Path(d) / "ingest"),
                                           "--log-level", "WARNING"], stdout=subprocess.DEVNULL,
                                          stderr=subprocess.DEVNULL))  # fmt: skip
            for port, path in ((pe, "/health"), (pm, "/readyz"), (pg, "/healthz")):
                _wait_http(f"http://127.0.0.1:{port}{path}")
            warm = asyncio.run(_stream_requests(f"http://127.0.0.1:{pg}/v1/completions", 20))
            if not warm["ttft"]:
                raise RuntimeError("no streamed tokens came back through the gateway")
            res: dict[str, Any] = {}
            # direct, through the gateway, direct again (drift check), at each concurrency; the
            # engine has 4 slots, so 4 clients fill it and 16 queue in front of it
            for conc in (1, 4, 16):
                runs: dict[str, Any] = {}
                for label, port in (("direct", pe), ("gateway", pg), ("direct_again", pe)):
                    r = asyncio.run(_stream_requests(f"http://127.0.0.1:{port}/v1/completions",
                                                     n, conc))  # fmt: skip
                    runs[label] = {"n": len(r["ttft"]), "ttft_ms": _pcts(r["ttft"]),
                                   "e2e_ms": _pcts(r["e2e"])}  # fmt: skip
                over = {}
                for metric in ("ttft_ms", "e2e_ms"):
                    for q in ("p50", "p99"):
                        base = statistics.mean([runs["direct"][metric][q],
                                                runs["direct_again"][metric][q]])  # fmt: skip
                        over[f"{metric.removesuffix('_ms')}_{q}"] = (
                            runs["gateway"][metric][q] - base
                        )
                runs["overhead_ms"] = over
                res[f"concurrency_{conc}"] = runs
                print(json.dumps({"concurrency": conc, **over}), flush=True)
            # kept for the earlier report format: sequential overhead at the median
            res["overhead_ms_p50"] = {"ttft": res["concurrency_1"]["overhead_ms"]["ttft_p50"],
                                      "e2e": res["concurrency_1"]["overhead_ms"]["e2e_p50"]}  # fmt: skip
            return res
    finally:
        for p in procs:
            p.terminate()
        for p in procs:
            p.wait(timeout=30)


# --------------------------------------------------------------------------------------- main


def profile_engine(streams: int, per_window: int) -> str:
    """cProfile of three windows of ingest and window close at ``streams`` streams."""
    import cProfile
    import io
    import pstats

    eng = _engine(streams)
    rng = random.Random(7)
    batches = [_window_events(streams, k, per_window, rng) for k in range(3)]
    prof = cProfile.Profile()
    prof.enable()
    for k, evs in enumerate(batches):
        for i in range(0, len(evs), 500):
            eng.ingest(evs[i : i + 500])
        eng.advance(T0 + (k + 1) * 60.0 + 30.5)
    prof.disable()
    buf = io.StringIO()
    buf.write(f"cProfile: {streams} streams, 3 windows, {per_window} requests per stream per "
              f"window, five lifecycle events each ({sum(map(len, batches))} events)\n\n")  # fmt: skip
    for key in ("cumulative", "tottime"):
        pstats.Stats(prof, stream=buf).strip_dirs().sort_stats(key).print_stats(25)
    return buf.getvalue()


def meta() -> dict[str, Any]:
    cpu = ""
    with contextlib.suppress(OSError, StopIteration), open("/proc/cpuinfo") as f:
        cpu = next(ln.split(":", 1)[1].strip() for ln in f if ln.startswith("model name"))
    return {"date_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "cpu": cpu,
            "cpus": os.cpu_count(), "machine": platform.machine(),
            "python": platform.python_version(), "kernel": platform.release(),
            "note": "run with the local kind cluster paused (docker pause)"}  # fmt: skip


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--only", default="engine,checkpoint,service,gateway")
    ap.add_argument("--scales", default="", help="comma-separated stream counts")
    ap.add_argument("--out", default=str(OUT))
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    only = set(a.only.split(","))
    scales = [1, 100, 1000] if a.quick else [1, 10, 100, 1000, 10000]
    if a.scales:
        scales = [int(x) for x in a.scales.split(",")]
    import sit

    m = meta()
    m["sit_package"] = str(Path(sit.__file__).resolve().parent)
    m["scales"] = scales
    (out / "meta.json").write_text(json.dumps(m, indent=1))
    if "engine" in only:
        rows = engine_scaling(scales, windows=2 if a.quick else 3, per_window=20)
        (out / "engine_scaling.json").write_text(json.dumps(rows, indent=1))
    if "checkpoint" in only:
        rows = checkpoints(scales, per_window=20)
        (out / "checkpoints.json").write_text(json.dumps(rows, indent=1))
    if "service" in only:
        rows = service(seconds=5.0 if a.quick else 20.0)
        (out / "service_ingest.json").write_text(json.dumps(rows, indent=1))
    if "gateway" in only:
        res = gateway(n=100 if a.quick else 400)
        (out / "gateway_overhead.json").write_text(json.dumps(res, indent=1))
    if "profile" in only:
        (out / "profile_engine.txt").write_text(profile_engine(streams=1000, per_window=20))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
