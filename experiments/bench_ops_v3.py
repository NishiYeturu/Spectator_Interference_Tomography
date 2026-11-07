"""Benchmarks of the operations platform, third version (reviews 02 and 04).

    python -m experiments.bench_ops_v3 --only bytes,engine,close,ckpt,stall,sustained,gateway \
        [--out results/bench-ops/v3] [--allow-dirty] [--quick]

Run on an otherwise idle machine with the local cluster paused (``docker pause``). The results of
the first harness (``bench_ops.py``) stay in ``results/bench-ops/`` as they were; reviews 02 and
04 found that they came from an uncommitted tree and that its HTTP figure was a 20 s burst.

What this version adds:

* **Provenance.** Every result file is written next to ``meta.json``: the commit, whether the tree
  was clean (a dirty tree is refused unless ``--allow-dirty``, which is recorded), GC thresholds,
  the load average before and after each part, the filesystem of the temporary directory, the
  Python and package versions.
* **engine**: ingest and window close at 1 to 2,000 streams (``--scales``), three repetitions per
  scale in rotated order; resident memory read *before* the state is pickled; medians with
  min-max ranges.
* **close** (review 04, R3): the cost of closing a window against requests per stream per window
  (20, 200, 1,000 at 100 streams), with 32-character ids, the events of all requests interleaved
  by time, 12 windows so the deduplication map holds its steady-state ten windows, and 0 or 5
  streams whose latency SLOs are breached (their alerts fire). Per close, per stream and per
  request, with ranges over the last three closes.
* **bytes**: memory and pickled bytes per open record, per finished record waiting for its
  window and per deduplication id (tracemalloc; the 360 bytes per record had no script).
* **stall** (review 02, V4; review 04, V5): the deployed configuration at its stream bound (2,000
  streams, 20 requests per stream per window) for 11 minutes, with window closes, checkpoints
  and one backup; ``/healthz`` sampled every 100 ms, so the worst latency is the longest the
  event loop could not answer.
* **ckpt** (review 02, V3): peak resident memory of ``save_state`` and ``load_state``, each in a
  fresh process, at 1,000 and 3,000 streams, against the payload size.
* **sustained** (review 02, R2 and V1; review 04, R2 and V2): ``sit serve`` with the deployed
  configuration (``deploy/config/sit.yaml``; paths, port and tokens replaced, and no action
  policy, detector, kill switch or Alertmanager, so incidents open internally), two streams
  at 4:1, open-loop Poisson request rates for long enough that the deduplication map reaches
  steady state (``--sustain-s``, default 780 s). Each request's five lifecycle events are sent as
  the gateway's emitter sends them (one JSON object per event, a JSON list per batch, a batch
  every 0.25 s or 500 records) by four simulated gateways, each event when it happens. Counted
  from the monitor's own counters: applied and refused events by status; also HTTP results,
  acknowledgement latency, event-loop lag, peak resident memory, journal and checkpoint size,
  windows closed and checkpoints taken.
* **profile**: cProfile of ingest and window close at 1,000 streams, at the named commit (the
  first harness's archived profile was written after the change it motivated).
* **gateway** (review 04, R6 and V7): a backend that sleeps (not CPU-bound) and writes its send
  time into each chunk; the gateway with tracing on (to a local OTLP sink) and telemetry to a
  capture endpoint. Measured: the client's TTFT directly and through the gateway, and the
  gateway's first-token timestamp error (its ``first_token`` event time minus the backend's send
  time of the first content chunk), at concurrency 1, 16 and 64, five interleaved repetitions,
  idle and with a CPU noise process.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import gc
import heapq
import json
import math
import os
import platform
import random
import re
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from experiments.bench_ops import T0, _engine, _free_port, _pcts, _rss_mib, _wait_http

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "results" / "bench-ops" / "v3"
OPS = ("bytes", "engine", "close", "ckpt", "profile", "stall", "sustained", "gateway")


# ---------------------------------------------------------------------------------- provenance


def _git(*args: str, cwd: Path) -> str:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True,
                          check=True).stdout.strip()  # fmt: skip


def provenance(allow_dirty: bool) -> dict[str, Any]:
    import aiohttp
    import numpy
    import prometheus_client

    import sit

    pkg = Path(sit.__file__).resolve().parent
    root = Path(_git("rev-parse", "--show-toplevel", cwd=pkg))
    dirty = _git("status", "--porcelain", "--", "src", "experiments", "deploy/config", cwd=root)
    if dirty and not allow_dirty:
        raise SystemExit("refusing to benchmark a dirty tree (src, experiments or deploy/config "
                         "changed; commit first, or pass --allow-dirty, which is recorded):\n"
                         + dirty)  # fmt: skip
    fs = ""
    with contextlib.suppress(OSError, subprocess.CalledProcessError):
        fs = subprocess.run(["stat", "-f", "-c", "%T", tempfile.gettempdir()],
                            capture_output=True, text=True, check=True).stdout.strip()  # fmt: skip
    cpu = ""
    with contextlib.suppress(OSError, StopIteration), open("/proc/cpuinfo") as f:
        cpu = next(ln.split(":", 1)[1].strip() for ln in f if ln.startswith("model name"))
    return {
        "date_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "commit": _git("rev-parse", "HEAD", cwd=root), "dirty": bool(dirty),
        "dirty_files": dirty.splitlines(), "sit_package": str(pkg), "sit_version": sit.__version__,
        "python": platform.python_version(), "implementation": platform.python_implementation(),
        "packages": {"aiohttp": aiohttp.__version__, "numpy": numpy.__version__,
                     "prometheus_client": getattr(prometheus_client, "__version__", "?")},
        "gc_enabled": gc.isenabled(), "gc_threshold": gc.get_threshold(),
        "loadavg_start": os.getloadavg(), "cpu": cpu, "cpus": os.cpu_count(),
        "kernel": platform.release(), "machine": platform.machine(),
        "tmp_filesystem": fs,
        "note": "run with the local kind cluster paused (docker pause); a cloud sandbox VM, "
                "whose virtual disk may not honour fsync as a physical disk would",
    }  # fmt: skip


def _range(xs: list[float]) -> dict[str, float]:
    return {"median": statistics.median(xs), "min": min(xs), "max": max(xs), "n": len(xs)}


# ------------------------------------------------------------------------------------ engine


def _measure_engine(n: int, windows: int, per_window: int, seed: int) -> dict[str, Any]:
    from experiments.bench_ops import _window_events

    gc.collect()
    rss0 = _rss_mib()
    eng = _engine(n)
    rng = random.Random(seed)
    ingest_s, events, advance = 0.0, 0, []
    for k in range(windows):
        evs = _window_events(n, k, per_window, rng)
        t = time.perf_counter()
        for i in range(0, len(evs), 500):
            eng.ingest(evs[i : i + 500])
        ingest_s += time.perf_counter() - t
        events += len(evs)
        t = time.perf_counter()
        eng.advance(T0 + (k + 1) * 60.0 + 30.0 + 0.5)
        advance.append(time.perf_counter() - t)
    rss = _rss_mib() - rss0  # before pickling (review 04: it used to include the payload)
    import pickle

    size = len(pickle.dumps(eng, protocol=5))
    del eng
    return {"ingest_us_per_event": ingest_s / events * 1e6, "advance_s": statistics.median(advance),
            "state_bytes": size, "rss_mib": rss}  # fmt: skip


def engine(scales: list[int], reps: int, windows: int) -> list[dict[str, Any]]:
    raw: dict[int, list[dict[str, Any]]] = {n: [] for n in scales}
    for r in range(reps):
        order = scales[r % len(scales) :] + scales[: r % len(scales)]  # rotated run order
        for n in order:
            row = _measure_engine(n, windows, 20, seed=1000 * r + n)
            raw[n].append(row)
            print(json.dumps({"part": "engine", "rep": r, "streams": n, **row}), flush=True)
    out = []
    for n in scales:
        rows = raw[n]
        out.append({
            "streams": n, "reps": len(rows), "windows": windows, "per_window": 20,
            "ingest_us_per_event": _range([x["ingest_us_per_event"] for x in rows]),
            "close_s": _range([x["advance_s"] for x in rows]),
            "close_us_per_stream": _range([x["advance_s"] / n * 1e6 for x in rows]),
            "state_bytes_per_stream": _range([x["state_bytes"] / n for x in rows]),
            "rss_kib_per_stream": _range([x["rss_mib"] * 1024 / n for x in rows]),
        })  # fmt: skip
    return out


# ------------------------------------------------------------------------------- close cost


def _close_workload(streams: int, per_window: int, k: int, slow: int,
                    rng: random.Random) -> list[Any]:  # fmt: skip
    from sit.ops.events import Event, Phase

    reqs = []
    w0 = T0 + k * 60.0
    for s in range(streams):
        name = f"chat/s{s}"
        bad = s < slow  # TTFT far above the 2 s objective: its latency SLOs burn, alerts fire
        for _ in range(per_window):
            t = w0 + rng.uniform(0.0, 50.0)
            ttft = rng.uniform(4.0, 8.0) if bad else rng.lognormvariate(-1.0, 0.5)
            rid = f"{rng.getrandbits(128):032x}"  # the gateway's uuid4().hex length
            e2e = ttft + rng.uniform(0.2, 3.0)
            reqs += [(t, Event(name, rid, Phase.ARRIVED, t, streaming=True)),
                     (t + 0.001, Event(name, rid, Phase.ADMITTED, t + 0.001)),
                     (t + 0.002, Event(name, rid, Phase.STARTED, t + 0.002)),
                     (t + ttft, Event(name, rid, Phase.FIRST_TOKEN, t + ttft)),
                     (t + e2e, Event(name, rid, Phase.COMPLETED, t + e2e, output_tokens=24))]  # fmt: skip
    reqs.sort(key=lambda x: x[0])  # interleaved by time, as a gateway delivers them
    return [e for _, e in reqs]


def close_cost(streams: int, per_windows: list[int], slows: list[int], windows: int,
               ) -> list[dict[str, Any]]:  # fmt: skip
    from sit.ops.engine import Engine, EngineConfig
    from sit.ops.slo import load_slo_config

    rows = []
    for per_window in per_windows:
        for slow in slows:
            gc.collect()
            cfg = EngineConfig(width_s=60.0, allowed_lateness_s=30.0, request_timeout_s=180.0,
                               dedup_retention_s=600.0, max_streams=streams * 2,
                               max_inflight_total=10**8, max_inflight_per_stream=10**8,
                               max_dedup_total=10**8, max_close_per_advance=10_000, t0=T0)  # fmt: skip
            eng = Engine(cfg, load_slo_config(REPO / "deploy/config/slo.yaml"))
            rng = random.Random(per_window * 10 + slow)
            closes, firing = [], 0
            for k in range(windows):
                evs = _close_workload(streams, per_window, k, slow, rng)
                for i in range(0, len(evs), 500):
                    eng.ingest(evs[i : i + 500])
                t = time.perf_counter()
                eng.advance(T0 + (k + 1) * 60.0 + 30.0 + 0.5)
                closes.append(time.perf_counter() - t)
                firing = len(eng.alerts.firing())
            last = closes[-3:]
            st = eng.stats()
            rows.append({
                "streams": streams, "requests_per_stream_per_window": per_window,
                "slow_streams": slow, "alerts_firing_at_end": firing, "windows": windows,
                "dedup_entries_at_end": st["dedup_entries"],
                "close_s": _range(last),
                "close_us_per_stream": _range([c / streams * 1e6 for c in last]),
                "close_us_per_request": _range([c / (streams * per_window) * 1e6 for c in last]),
            })  # fmt: skip
            print(json.dumps({"part": "close", **rows[-1]}), flush=True)
            del eng
    return rows


# ---------------------------------------------------------------------------- bytes per item


def bytes_per_item(n: int = 100_000) -> dict[str, Any]:
    """Memory (tracemalloc) and pickled bytes per open record, per finished record waiting for its
    window to close, and per deduplication id, for ``n`` requests with 32-character ids in one
    stream (review 02: the 360 bytes per record had no script, the ~200 per id was an estimate)."""
    import pickle
    import tracemalloc

    from sit.ops.engine import Engine, EngineConfig
    from sit.ops.events import Event, Phase

    cfg = EngineConfig(width_s=60.0, allowed_lateness_s=30.0, request_timeout_s=180.0,
                       dedup_retention_s=600.0, max_inflight_total=10**8,
                       max_inflight_per_stream=10**8, max_dedup_total=10**8, t0=T0)  # fmt: skip
    eng = Engine(cfg)
    eng.advance(T0)
    rng = random.Random(1)
    gc.collect()
    tracemalloc.start()
    base = tracemalloc.get_traced_memory()[0]
    p0 = len(pickle.dumps(eng, protocol=5))
    ids = [f"{rng.getrandbits(128):032x}" for _ in range(n)]
    evs = [Event("chat/a", rid, Phase.ARRIVED, T0 + 1 + i * 1e-4, streaming=True)
           for i, rid in enumerate(ids)]  # fmt: skip
    del ids
    for i in range(0, n, 500):
        eng.ingest(evs[i : i + 500])
    del evs
    gc.collect()
    open_b = tracemalloc.get_traced_memory()[0] - base
    open_p = len(pickle.dumps(eng, protocol=5)) - p0
    rids = list(eng.streams["chat/a"].records)
    evs = [Event("chat/a", rid, Phase.COMPLETED, T0 + 20 + i * 1e-4, output_tokens=24)
           for i, rid in enumerate(rids)]  # fmt: skip
    del rids
    for i in range(0, n, 500):
        eng.ingest(evs[i : i + 500])
    del evs
    gc.collect()
    fin_b = tracemalloc.get_traced_memory()[0] - base
    fin_p = len(pickle.dumps(eng, protocol=5)) - p0
    eng.advance(T0 + 60.0 + 30.0 + 1.0)  # window 0 closes: the records become deduplication ids
    gc.collect()
    ded_b = tracemalloc.get_traced_memory()[0] - base
    ded_p = len(pickle.dumps(eng, protocol=5)) - p0
    tracemalloc.stop()
    st = eng.stats()
    assert st["records"] == 0 and st["dedup_entries"] == n, st
    # bytes per journaled event: the gateway's five events per request, 500 events per record
    from sit.ops.journal import Journal

    with tempfile.TemporaryDirectory() as td:
        j = Journal(Path(td), fsync="never").open()
        wire = []
        for i in range(10_000):
            rid = f"{rng.getrandbits(128):032x}"
            t = T0 + i * 0.01
            for dt, phase in ((0.0, "arrived"), (0.001, "admitted"), (0.002, "started"),
                              (0.4, "first_token"), (1.9, "completed")):  # fmt: skip
                ev = {"stream": "chat/stable", "id": rid, "phase": phase, "t": t + dt}
                if phase == "completed":
                    ev["output_tokens"] = 24
                wire.append(ev)
        for i in range(0, len(wire), 500):
            j.append("events", wire[i : i + 500])
        j.close()
        journal_per_event = j.size_bytes() / len(wire)
    # a queued event is held twice, in wire form (journaled) and parsed (applied)
    from sit.ops.events import parse_record

    gc.collect()
    tracemalloc.start()
    q0 = tracemalloc.get_traced_memory()[0]
    queued = [(dict(ev), parse_record(ev)) for ev in wire]
    queued_per_event = (tracemalloc.get_traced_memory()[0] - q0) / len(queued)
    tracemalloc.stop()
    del queued
    return {"n": n, "id_chars": 32, "journal_bytes_per_event": journal_per_event,
            "queued_event_bytes": queued_per_event,
            "open_record_bytes": open_b / n, "open_record_pickled_bytes": open_p / n,
            "finished_record_bytes": fin_b / n, "finished_record_pickled_bytes": fin_p / n,
            "dedup_id_bytes": ded_b / n, "dedup_id_pickled_bytes": ded_p / n,
            "method": "tracemalloc (Python allocations) and pickle size, differences over n "
                      "requests in one stream; excludes allocator overhead outside Python"}  # fmt: skip


# --------------------------------------------------------------------------- checkpoint memory


def _status_mib(key: str) -> float:
    with open("/proc/self/status") as f:
        for line in f:
            if line.startswith(key + ":"):
                return float(line.split()[1]) / 1024
    return math.nan


def _reset_peak() -> None:
    """Reset the kernel's resident high-water mark (VmHWM) to the current RSS (Linux 4.0+), so
    the next peak read belongs to what runs after this call, not to building the engine."""
    with open("/proc/self/clear_refs", "w") as f:
        f.write("5")


def _ckpt_child(n: int, what: str) -> dict[str, Any]:
    """Run in a fresh interpreter. ``save``: build the engine, reset the peak, save, read the
    peak. ``load``: only load the file the save wrote (building nothing first), so the peak is
    the load's own."""
    from experiments.bench_ops import _window_events
    from sit.ops.state import load_state, save_state

    d = Path(os.environ["BENCH_CKPT_DIR"])
    key = b"k" * 32
    if what == "save":
        eng = _engine(n)
        rng = random.Random(n)
        for k in range(3):
            evs = _window_events(n, k, 20, rng)
            for i in range(0, len(evs), 500):
                eng.ingest(evs[i : i + 500])
            eng.advance(T0 + (k + 1) * 60.0 + 30.5)
        del evs
        gc.collect()
        _reset_peak()
        base = _status_mib("VmRSS")
        t = time.perf_counter()
        p = save_state(eng, d, seq=1, key=key, keep=1)
        dt = time.perf_counter() - t
        return {"rss_before_mib": base, "peak_mib": _status_mib("VmHWM"), "seconds": dt,
                "file_bytes": p.stat().st_size}  # fmt: skip
    gc.collect()
    _reset_peak()
    base = _status_mib("VmRSS")
    p = sorted(d.glob("state-*.ckpt"))[-1]
    t = time.perf_counter()
    eng2, _ = load_state(p, key=key)
    dt = time.perf_counter() - t
    return {"rss_before_mib": base, "rss_after_mib": _status_mib("VmRSS"),
            "peak_mib": _status_mib("VmHWM"), "seconds": dt, "file_bytes": p.stat().st_size,
            "streams_loaded": len(eng2.streams)}  # fmt: skip


def ckpt_memory(scales: list[int]) -> list[dict[str, Any]]:
    rows = []
    for n in scales:
        with tempfile.TemporaryDirectory() as d:
            res = {}
            for what in ("save", "load"):
                r = subprocess.run([sys.executable, "-m", "experiments.bench_ops_v3", "--child",
                                    f"ckpt:{n}:{what}"], cwd=REPO, capture_output=True, text=True,
                                   env={**os.environ, "BENCH_CKPT_DIR": d}, check=True)  # fmt: skip
                res[what] = json.loads(r.stdout.strip().splitlines()[-1])
            payload_mib = res["save"]["file_bytes"] / 2**20
            rows.append({"streams": n, "payload_mib": payload_mib, **res,
                         "save_peak_over_engine_mib": res["save"]["peak_mib"]
                         - res["save"]["rss_before_mib"],
                         "load_peak_over_start_mib": res["load"]["peak_mib"]
                         - res["load"]["rss_before_mib"],
                         "load_engine_mib": res["load"]["rss_after_mib"]
                         - res["load"]["rss_before_mib"]})  # fmt: skip
            print(json.dumps({"part": "ckpt", **rows[-1]}), flush=True)
    return rows


# ---------------------------------------------------------------------------- sustained ingest


def _deployed_config(d: Path, port: int) -> Path:
    """deploy/config/sit.yaml with only the paths, the port and the tokens replaced, and without
    the action policy, the detector bundle, the kill switch and Alertmanager (incidents are then
    opened by the monitor itself)."""
    import yaml

    doc = yaml.safe_load((REPO / "deploy/config/sit.yaml").read_text())
    for name in ("ingest", "oper", "hook", "ckey"):
        (d / name).write_text(name[0] * 32)
    (d / "slo.yaml").write_text((REPO / "deploy/config/slo.yaml").read_text())
    doc["revision"] = "bench-deployed"
    doc["slo_file"] = str(d / "slo.yaml")
    for k in ("actions_file", "alertmanager", "kill_switch_file", "detectors"):
        doc.pop(k, None)
    # no Alertmanager runs beside the benchmark: the monitor opens incidents itself
    doc.setdefault("incidents", {})["source"] = "internal"
    doc["storage"]["dir"] = str(d / "state")
    doc["outputs_file"] = str(d / "state" / "outputs" / "windows.ndjson")
    doc["server"]["listen"] = f"127.0.0.1:{port}"
    doc["auth"] = {
        "ingest_token_file": str(d / "ingest"),
        "operator_token_file": str(d / "oper"),
        "webhook_token_file": str(d / "hook"),
        "checkpoint_key_file": str(d / "ckey"),
    }
    (d / "sit.yaml").write_text(yaml.safe_dump(doc, sort_keys=False))
    return d / "sit.yaml"


def _scrape(text: str) -> dict[str, float]:
    out: dict[str, float] = {}
    for line in text.splitlines():
        if line.startswith("#") or not line.strip():
            continue
        name, _, value = line.rpartition(" ")
        with contextlib.suppress(ValueError):
            out[name] = float(value)
    return out


def _proc_kib(pid: int, key: str) -> float:
    with open(f"/proc/{pid}/status") as f:
        for line in f:
            if line.startswith(key + ":"):
                return float(line.split()[1])
    return math.nan


async def _open_loop(url: str, rate: float, seconds: float, seed: int, pid: int,
                     gateways: int = 4, streams: int = 0, probe: Any = None,
                     ) -> dict[str, Any]:  # fmt: skip
    """Open-loop load; ``streams`` = 0: two streams at 4:1, else that many streams, uniformly.
    ``probe``: an extra coroutine run alongside (the stall test's health sampling)."""
    import aiohttp

    rng = random.Random(seed)
    heaps: list[list[tuple[float, int, dict[str, Any]]]] = [[] for _ in range(gateways)]
    seq = 0
    http: dict[str, int] = {}
    ack: list[float] = []
    sent_events = requests = 0
    t_start = time.time()
    t_stop = t_start + seconds
    next_arrival = t_start
    rss_peak = 0.0

    def new_request(t: float) -> None:
        nonlocal seq, requests
        if streams:
            stream = f"chat/s{rng.randrange(streams)}"
        else:
            stream = "chat/stable" if rng.random() < 0.8 else "chat/canary"
        rid = f"{rng.getrandbits(128):032x}"
        ttft = rng.lognormvariate(-1.0, 0.5)
        e2e = ttft + rng.uniform(0.5, 3.0)
        g = requests % gateways
        requests += 1
        for dt, phase, extra in ((0.0, "arrived", {"streaming": True}), (0.001, "admitted", {}),
                                 (0.002, "started", {}), (ttft, "first_token", {}),
                                 (e2e, "completed", {"output_tokens": 24})):  # fmt: skip
            seq += 1
            heapq.heappush(heaps[g], (t + dt, seq, {"stream": stream, "id": rid, "phase": phase,
                                                     "t": t + dt, **extra}))  # fmt: skip

    async def gateway(g: int, s: aiohttp.ClientSession) -> None:
        nonlocal sent_events
        pending: list[dict[str, Any]] = []
        while True:
            now = time.time()
            h = heaps[g]
            while h and h[0][0] <= now:
                pending.append(heapq.heappop(h)[2])
            while pending:
                batch, pending = pending[:500], pending[500:]
                t0 = time.perf_counter()
                try:
                    async with s.post(url, json=batch) as r:
                        await r.read()
                        http[str(r.status)] = http.get(str(r.status), 0) + 1
                        if r.status in (200, 202):
                            ack.append(time.perf_counter() - t0)
                            sent_events += len(batch)
                        else:  # the emitter keeps a refused batch and retries it
                            pending = batch + pending
                            break
                except aiohttp.ClientError as e:
                    http[type(e).__name__] = http.get(type(e).__name__, 0) + 1
                    pending = batch + pending
                    break
            if now > t_stop + 10 and not h and not pending:
                return
            await asyncio.sleep(0.25)

    async def arrivals() -> None:
        nonlocal next_arrival, rss_peak
        while True:
            now = time.time()
            while next_arrival <= min(now, t_stop):
                new_request(next_arrival)
                next_arrival += rng.expovariate(rate)
            if now >= t_stop:
                return
            rss_peak = max(rss_peak, _proc_kib(pid, "VmRSS"))
            await asyncio.sleep(0.05)

    headers = {"Authorization": "Bearer " + "i" * 32}
    async with aiohttp.ClientSession(headers=headers) as s:
        extra = [probe] if probe is not None else []
        await asyncio.gather(arrivals(), *(gateway(g, s) for g in range(gateways)), *extra)
    elapsed = time.time() - t_start
    return {"requests": requests, "offered_req_per_s": requests / seconds,
            "events_sent": sent_events, "elapsed_s": elapsed, "http": http,
            "ack_ms": _pcts(ack) if ack else None, "rss_sampled_peak_mib": rss_peak / 1024}  # fmt: skip


def sustained(rates: list[float], seconds: float) -> list[dict[str, Any]]:
    import urllib.request

    rows = []
    for rate in rates:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            port = _free_port()
            cfg = _deployed_config(d, port)
            p = subprocess.Popen([sys.executable, "-m", "sit.cli", "serve", "--config", str(cfg),
                                  "--log-level", "WARNING"], cwd=d,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)  # fmt: skip
            try:
                _wait_http(f"http://127.0.0.1:{port}/readyz")
                la0 = os.getloadavg()
                res = asyncio.run(_open_loop(f"http://127.0.0.1:{port}/v1/events", rate, seconds,
                                             seed=int(rate), pid=p.pid))  # fmt: skip
                time.sleep(2.0)  # the last batches apply
                m = _scrape(urllib.request.urlopen(  # nosec B310 - a local URL
                    f"http://127.0.0.1:{port}/metrics", timeout=30).read().decode())  # fmt: skip
                req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/v1/status",
                    headers={"Authorization": "Bearer " + "o" * 32},
                )
                status = json.loads(urllib.request.urlopen(req, timeout=30).read())  # nosec B310
                hwm = _proc_kib(p.pid, "VmHWM") / 1024
            finally:
                p.terminate()
                p.wait(timeout=60)
        statuses = {k.split('status="')[1].rstrip('"}'): v for k, v in m.items()
                    if k.startswith("sit_ingest_records_total{")}  # fmt: skip
        applied = statuses.get("applied", 0.0)
        not_applied = {k: v for k, v in statuses.items()
                       if k not in ("applied", "accepted") and v > 0}  # fmt: skip
        lag_buckets = {
            k: v for k, v in m.items() if k.startswith("sit_event_loop_lag_seconds_bucket")
        }
        eng = status
        row = {
            "offered_req_per_s": rate, **res,
            "applied_events": applied, "not_applied": not_applied,
            "windows_closed": eng.get("windows_closed"),
            "checkpoints": m.get("sit_checkpoint_seconds_count", 0.0),
            "checkpoint_s_mean": (m.get("sit_checkpoint_seconds_sum", 0.0)
                                  / max(1.0, m.get("sit_checkpoint_seconds_count", 0.0))),
            "checkpoint_bytes": m.get("sit_checkpoint_bytes"),
            "journal_bytes": m.get("sit_journal_bytes"),
            "dedup_entries_at_end": m.get("sit_dedup_entries"),
            "held_records_at_end": m.get("sit_open_request_records"),
            "loop_lag_max_s_last_2min": m.get("sit_event_loop_lag_max_seconds"),
            "loop_lag_over_1s": (m.get("sit_event_loop_lag_seconds_count", 0.0)
                                 - lag_buckets.get('sit_event_loop_lag_seconds_bucket{le="1.0"}', 0.0)),
            "loop_lag_count": m.get("sit_event_loop_lag_seconds_count"),
            "rss_peak_mib": hwm, "loadavg_start": la0, "loadavg_end": os.getloadavg(),
        }  # fmt: skip
        row["pass"] = {
            "closes_ge_4": (row["windows_closed"] or 0) >= 4,  # windows closed (all streams)
            "checkpoints_ge_3": row["checkpoints"] >= 3,
            "zero_not_applied": not not_applied,
            "rss_below_80pct_of_1GiB": hwm < 0.8 * 1024,
        }  # fmt: skip
        rows.append(row)
        print(json.dumps({"part": "sustained", **row}), flush=True)
    return rows


# ------------------------------------------------------------------------------- stall test


def stall(streams: int, per_stream_per_window: int, seconds: float, backup_at_s: float,
          ) -> dict[str, Any]:  # fmt: skip
    """Review 02, V4 and review 04, V5: the deployed configuration at its stream bound, with
    traffic, window closes, checkpoints and one backup; ``/healthz`` sampled every 100 ms. The
    worst health-check latency is the longest the monitor's loop could not answer."""
    import urllib.request

    rate = streams * per_stream_per_window / 60.0
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        port = _free_port()
        cfg = _deployed_config(d, port)
        p = subprocess.Popen([sys.executable, "-m", "sit.cli", "serve", "--config", str(cfg),
                              "--log-level", "WARNING"], cwd=d,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)  # fmt: skip
        health: list[tuple[float, float]] = []
        backup: dict[str, Any] = {}
        try:
            _wait_http(f"http://127.0.0.1:{port}/readyz")
            t_start = time.time()

            async def probe() -> None:
                import aiohttp

                async with aiohttp.ClientSession() as s:
                    took_backup = False
                    while time.time() < t_start + seconds + 5:
                        t0 = time.perf_counter()
                        try:
                            async with s.get(f"http://127.0.0.1:{port}/healthz") as r:
                                await r.read()
                        except aiohttp.ClientError:
                            pass
                        health.append((time.time() - t_start, time.perf_counter() - t0))
                        if not took_backup and time.time() - t_start >= backup_at_s:
                            took_backup = True
                            asyncio.get_running_loop().create_task(take_backup(s))
                        await asyncio.sleep(0.1)

            async def take_backup(s: Any) -> None:
                t0 = time.perf_counter()
                async with s.get(
                    f"http://127.0.0.1:{port}/v1/backup",
                    headers={"Authorization": "Bearer " + "o" * 32},
                ) as r:
                    body = await r.read()
                    backup.update({"status": r.status, "bytes": len(body),
                                   "seconds": time.perf_counter() - t0,
                                   "at_s": time.time() - t_start})  # fmt: skip

            res = asyncio.run(_open_loop(f"http://127.0.0.1:{port}/v1/events", rate, seconds,
                                         seed=streams, pid=p.pid, streams=streams,
                                         probe=probe()))  # fmt: skip
            time.sleep(2.0)
            m = _scrape(urllib.request.urlopen(  # nosec B310 - a local URL
                f"http://127.0.0.1:{port}/metrics", timeout=60).read().decode())  # fmt: skip
            hwm = _proc_kib(p.pid, "VmHWM") / 1024
        finally:
            p.terminate()
            p.wait(timeout=120)
    lat = [x[1] for x in health]
    worst = max(health, key=lambda x: x[1]) if health else (None, None)
    statuses = {k.split('status="')[1].rstrip('"}'): v for k, v in m.items()
                if k.startswith("sit_ingest_records_total{")}  # fmt: skip
    row = {
        "streams": streams, "requests_per_stream_per_window": per_stream_per_window,
        "offered_req_per_s": rate, "seconds": seconds, **res,
        "healthz_ms": _pcts(lat) if lat else None, "worst_healthz_at_s": worst[0],
        "healthz_samples": len(lat), "backup": backup,
        "applied_events": statuses.get("applied", 0.0),
        "not_applied": {k: v for k, v in statuses.items()
                        if k not in ("applied", "accepted") and v > 0},
        "checkpoints": m.get("sit_checkpoint_seconds_count", 0.0),
        "checkpoint_s_mean": (m.get("sit_checkpoint_seconds_sum", 0.0)
                              / max(1.0, m.get("sit_checkpoint_seconds_count", 0.0))),
        "checkpoint_bytes": m.get("sit_checkpoint_bytes"),
        "loop_lag_max_s_last_2min": m.get("sit_event_loop_lag_max_seconds"),
        "tick_apply_s_sum": m.get('sit_engine_apply_seconds_sum{kind="tick"}'),
        "rss_peak_mib": hwm,
    }  # fmt: skip
    row["pass_worst_stall_under_1s"] = bool(lat) and max(lat) < 1.0
    print(json.dumps({"part": "stall", **row}), flush=True)
    return row


# ------------------------------------------------------------------------- gateway timestamps


class _SleepBackend:
    """A streaming backend that sleeps (no CPU work) and writes its send time into each chunk."""

    def __init__(self, prefill_s: float = 0.05, tokens: int = 16, token_s: float = 0.01) -> None:
        self.prefill_s, self.tokens, self.token_s = prefill_s, tokens, token_s

    def app(self) -> Any:
        from aiohttp import web

        async def h(request: web.Request) -> web.StreamResponse:
            await request.read()
            resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
            await resp.prepare(request)
            await asyncio.sleep(self.prefill_s)
            for _ in range(self.tokens):
                obj = {"choices": [{"delta": {"content": "x"}}], "t_sent": time.time()}
                await resp.write(b"data: " + json.dumps(obj).encode() + b"\n\n")
                await asyncio.sleep(self.token_s)
            usage = {"choices": [{"delta": {}}], "usage": {"completion_tokens": self.tokens}}
            await resp.write(b"data: " + json.dumps(usage).encode() + b"\n\ndata: [DONE]\n\n")
            await resp.write_eof()
            return resp

        a = web.Application()
        a.router.add_post("/v1/chat/completions", h)
        return a


class _Capture:
    def __init__(self) -> None:
        self.first: dict[str, float] = {}

    def app(self) -> Any:
        from aiohttp import web

        async def events(request: web.Request) -> web.Response:
            body = await request.json()
            for e in body if isinstance(body, list) else [body]:
                if e.get("phase") == "first_token":
                    self.first[e["id"]] = float(e["t"])
            return web.json_response({"accepted": 1})

        async def traces(request: web.Request) -> web.Response:
            await request.read()
            return web.Response(status=200)

        a = web.Application()
        a.router.add_post("/v1/events", events)
        a.router.add_post("/v1/traces", traces)
        return a


async def _clients(url: str, n: int, conc: int, tag: str) -> list[tuple[str, float, float]]:
    """``n`` streamed chat completions, ``conc`` at a time; per request (id, client TTFT, backend
    send time of the first content chunk)."""
    import aiohttp

    out: list[tuple[str, float, float]] = []
    counter = iter(range(n))
    body = {"stream": True, "messages": [{"role": "user", "content": "hi"}]}

    async def one(s: aiohttp.ClientSession) -> None:
        for i in counter:
            rid = f"{tag}-{i}"
            t0 = time.perf_counter()
            first = sent = None
            async with s.post(url, json=body, headers={"X-Request-Id": rid}) as r:
                buf = b""
                async for chunk in r.content.iter_any():
                    buf += chunk
                    if first is None and b'"t_sent"' in buf:
                        first = time.perf_counter()
                        m = re.search(rb'"t_sent": ([0-9.]+)', buf)
                        sent = float(m.group(1)) if m else None
            if first is not None and sent is not None:
                out.append((rid, first - t0, sent))

    async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(limit=0)) as s:
        await asyncio.gather(*(one(s) for _ in range(conc)))
    return out


def gateway_error(concs: list[int], reps: int, n: int, noise: list[bool]) -> dict[str, Any]:
    def n_of(conc: int) -> int:  # sequential runs are the slow ones: half the requests
        return max(n // 2, 20) if conc == 1 else n

    from aiohttp import web

    async def run() -> dict[str, Any]:
        backend, cap = _SleepBackend(tokens=8), _Capture()  # TTFT needs only the first chunk
        rb, rc = web.AppRunner(backend.app()), web.AppRunner(cap.app())
        await rb.setup()
        await rc.setup()
        pb, pc, pg = _free_port(), _free_port(), _free_port()
        await web.TCPSite(rb, "127.0.0.1", pb).start()
        await web.TCPSite(rc, "127.0.0.1", pc).start()
        d = Path(tempfile.mkdtemp())
        (d / "tok").write_text("i" * 32)
        env = {**os.environ, "OTEL_EXPORTER_OTLP_ENDPOINT": f"http://127.0.0.1:{pc}"}
        gw = subprocess.Popen([sys.executable, "-m", "sit.cli", "gateway", "--listen",
                               f"127.0.0.1:{pg}", "--backend", f"a=http://127.0.0.1:{pb}",
                               "--monitor", f"http://127.0.0.1:{pc}", "--monitor-token-file",
                               str(d / "tok"), "--max-concurrency", "256",
                               "--log-level", "WARNING"], env=env,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)  # fmt: skip
        results: dict[str, Any] = {}
        try:
            for _ in range(100):
                with contextlib.suppress(OSError):
                    import urllib.request

                    urllib.request.urlopen(f"http://127.0.0.1:{pg}/healthz", timeout=1)  # nosec B310
                    break
                await asyncio.sleep(0.2)
            await _clients(f"http://127.0.0.1:{pg}/v1/chat/completions", 20, 2, "warm")
            for noisy in noise:
                hog = None
                if noisy:
                    hog = subprocess.Popen([sys.executable, "-m", "sit.cli", "noise", "--mode",
                                            "cpu", "--ramp", "0", "--intensity", "1.0"],
                                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)  # fmt: skip
                    await asyncio.sleep(2.0)
                try:
                    for conc in concs:
                        reps_out: list[dict[str, Any]] = []
                        for r in range(reps):  # interleaved: direct, gateway, direct, gateway...
                            tag = f"{'noise' if noisy else 'idle'}-c{conc}-r{r}"
                            direct = await _clients(f"http://127.0.0.1:{pb}/v1/chat/completions",
                                                    n_of(conc), conc, tag + "-d")  # fmt: skip
                            via = await _clients(f"http://127.0.0.1:{pg}/v1/chat/completions",
                                                 n_of(conc), conc, tag + "-g")  # fmt: skip
                            await asyncio.sleep(0.6)  # the emitter flushes every 0.25 s
                            err = [
                                cap.first[rid] - sent for rid, _, sent in via if rid in cap.first
                            ]
                            reps_out.append({
                                "direct_ttft_ms": _pcts([x[1] for x in direct]),
                                "gateway_ttft_ms": _pcts([x[1] for x in via]),
                                "timestamp_error_ms": _pcts(err) if err else None,
                                "matched": len(err), "requests": len(via)})  # fmt: skip
                        key = f"{'noise' if noisy else 'idle'}_concurrency_{conc}"
                        results[key] = {
                            "reps": reps_out,
                            "overhead_ttft_p50_ms": _range([x["gateway_ttft_ms"]["p50"]
                                                            - x["direct_ttft_ms"]["p50"]
                                                            for x in reps_out]),
                            "overhead_ttft_p99_ms": _range([x["gateway_ttft_ms"]["p99"]
                                                            - x["direct_ttft_ms"]["p99"]
                                                            for x in reps_out]),
                            "timestamp_error_p50_ms": _range([x["timestamp_error_ms"]["p50"]
                                                              for x in reps_out
                                                              if x["timestamp_error_ms"]]),
                            "timestamp_error_p99_ms": _range([x["timestamp_error_ms"]["p99"]
                                                              for x in reps_out
                                                              if x["timestamp_error_ms"]]),
                        }  # fmt: skip
                        print(json.dumps({"part": "gateway", "condition": key,
                                          **{k: v for k, v in results[key].items()
                                             if k != "reps"}}), flush=True)  # fmt: skip
                finally:
                    if hog is not None:
                        hog.terminate()
                        hog.wait(timeout=30)
        finally:
            gw.terminate()
            gw.wait(timeout=30)
            await rb.cleanup()
            await rc.cleanup()
        return results

    return asyncio.run(run())


# ---------------------------------------------------------------------------------------- main


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default=",".join(OPS))
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--allow-dirty", action="store_true")
    ap.add_argument("--quick", action="store_true", help="tiny sizes: checks the harness only")
    ap.add_argument("--scales", default="1,10,100,1000,2000")
    ap.add_argument("--rates", default="1000,1250,1500")
    ap.add_argument("--sustain-s", type=float, default=780.0)
    ap.add_argument("--stall-streams", type=int, default=2000)
    ap.add_argument("--child", help=argparse.SUPPRESS)
    a = ap.parse_args()
    if a.child:
        _, n, what = a.child.split(":")
        print(json.dumps(_ckpt_child(int(n), what)))
        return 0
    only = [x for x in a.only.split(",") if x]
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    meta = provenance(a.allow_dirty)
    meta["parts"] = {}
    (out / "meta.json").write_text(json.dumps(meta, indent=1))
    q = a.quick
    status = 0
    for part in only:
        la0, t0 = os.getloadavg(), time.time()
        if part == "engine":
            scales = [1, 10] if q else [int(x) for x in a.scales.split(",")]
            res: Any = engine(scales, reps=1 if q else 3, windows=2 if q else 3)
        elif part == "close":
            res = close_cost(10 if q else 100, [20] if q else [20, 200, 1000],
                             [0, 5], windows=3 if q else 12)  # fmt: skip
        elif part == "bytes":
            res = bytes_per_item(10_000 if q else 100_000)
            print(json.dumps({"part": "bytes", **res}), flush=True)
        elif part == "ckpt":
            res = ckpt_memory([10] if q else [1000, 3000])
        elif part == "sustained":
            res = sustained([50.0] if q else [float(x) for x in a.rates.split(",")],
                            20.0 if q else a.sustain_s)  # fmt: skip
        elif part == "stall":
            res = stall(50 if q else a.stall_streams, 20, 30.0 if q else 660.0,
                        15.0 if q else 390.0)  # fmt: skip
        elif part == "profile":
            from experiments.bench_ops import profile_engine

            # cProfile inflates the profiled paths three to four times: read shares, not times
            text = profile_engine(streams=200 if q else 1000, per_window=20)
            (out / "profile_engine.txt").write_text(
                f"commit {meta['commit']} (dirty: {meta['dirty']}); cProfile inflates the "
                "profiled paths about 3.5-4.4 times (review 04): read shares, not times\n\n"
                + text)  # fmt: skip
            res = {"file": "profile_engine.txt"}
        elif part == "gateway":
            res = gateway_error([1, 4] if q else [1, 16, 64], 1 if q else 5, 20 if q else 200,
                                [False] if q else [False, True])  # fmt: skip
        else:
            raise SystemExit(f"unknown part {part}")
        (out / f"{part}.json").write_text(json.dumps(res, indent=1))
        if part == "sustained":
            refused = [r for r in res if r["not_applied"]]
            for r in refused:  # review 04, V3: refusals are reported and fail the run
                print(f"NOT APPLIED at {r['offered_req_per_s']:g} req/s: {r['not_applied']}",
                      file=sys.stderr)  # fmt: skip
            status = 3 if refused else status
        meta["parts"][part] = {"started": t0, "seconds": time.time() - t0, "loadavg_start": la0,
                               "loadavg_end": os.getloadavg()}  # fmt: skip
        (out / "meta.json").write_text(json.dumps(meta, indent=1))
    return status


if __name__ == "__main__":
    raise SystemExit(main())
