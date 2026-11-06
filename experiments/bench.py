"""Benchmark suite for the streaming monitor (RQ5): latency distributions, memory, scaling, sketch.

    python -m experiments.bench [--quick]

Run on an otherwise idle machine (never during a testbed run); timings are machine-specific and
are reported with the hardware they came from. Five measurements:

1. **Window update**: one ``Detector.update`` (score, decision, delayed feedback) of SIT-forecast
   with the tracker, timed with ``perf_counter_ns`` over 20,000 windows, repeated 5 times:
   p50, p95, p99, p99.9 and max per repeat.
2. **Request ingestion**: ``StreamingWindower.add`` per request into DDSketch windows, and
   each ``flush_until`` (every simulated second), 200,000 requests, 5 repeats.
3. **Allocations**: ``tracemalloc`` bytes allocated per window update and the detector's
   retained size (pickled state).
4. **Many streams**: 1,000 and 10,000 independent detectors updated round-robin: time per round,
   per-stream update latency percentiles, resident memory added per stream.
5. **Sketch against exact decisions** (HB5's measure, here on production windows): the
   FreeInference TEST windows of the busiest stratum rebuilt with DDSketch quantiles (1% relative
   accuracy), replayed through the same fitted detectors and calibrated tracker; the share of
   alarm decisions that differ.

Output: ``results/bench/*.csv`` and ``results/bench/meta.json``.
"""

from __future__ import annotations

import argparse
import gc
import json
import os
import pickle
import platform
import resource
import time
import tracemalloc

import numpy as np
import pandas as pd

from experiments.data import N_MIN, REPO
from sit.calibrate import DelayedQuantileTracker
from sit.detector import Detector
from sit.features import FeatureConfig
from sit.labels import WindowClass, breach_indicator, window_classes
from sit.models import SITForecast
from sit.synthetic import SyntheticConfig, simulate
from sit.windows import StreamingWindower, windows_from_requests

OUT = REPO / "results" / "bench"
PCTS = (50, 95, 99, 99.9)


def _fitted(width: float = 15.0):  # type: ignore[no-untyped-def]
    def series(seed: int, dur: float = 3600.0):  # type: ignore[no-untyped-def]
        run = simulate(SyntheticConfig(duration_s=dur, warmup_s=120.0), seed)
        return windows_from_requests(run.t_complete, run.latency, width, t0=120.0, t1=dur)

    train = [series(s) for s in (1, 2, 3)]
    slo = float(np.nanquantile(np.concatenate([s.quantile(0.95) for s in train]), 0.9))
    model = SITForecast(FeatureConfig(slo=slo, n_min=N_MIN), horizon=4, ridge_lambda=1.0)
    model.fit(train)
    cal = series(4)
    b, d = breach_indicator(cal.quantile(0.95), cal.n, slo, N_MIN)
    sc = model.score_series(cal)[window_classes(b, d, 4) == WindowClass.NORMAL]
    tr = DelayedQuantileTracker(0.05)
    tr.fit(sc)
    return model, tr, slo, series


def _pct(x: np.ndarray) -> dict[str, float]:
    out = {f"p{p:g}_us": float(np.percentile(x, p)) / 1000.0 for p in PCTS}
    out["max_us"] = float(x.max()) / 1000.0
    out["mean_us"] = float(x.mean()) / 1000.0
    return out


def window_update(repeats: int, n: int) -> pd.DataFrame:
    model, tr, slo, series = _fitted()
    stream = []
    seed = 10
    while len(stream) < n:
        stream += list(series(seed, 7200.0).summaries())
        seed += 1
    stream = stream[:n]
    rows = []
    for r in range(repeats):
        det = Detector(model, tr, slo=slo, n_min=N_MIN, horizon=4)
        t = np.empty(n, dtype=np.int64)
        gc.disable()
        for i, w in enumerate(stream):
            t0 = time.perf_counter_ns()
            det.update(w)
            t[i] = time.perf_counter_ns() - t0
        gc.enable()
        rows.append({"repeat": r, "windows": n, **_pct(t)})
    return pd.DataFrame(rows)


def ingestion(repeats: int, n: int) -> pd.DataFrame:
    """Per-request cost of the streaming path (DDSketch windows) and of each window flush."""
    run = simulate(SyntheticConfig(duration_s=n / 6.0 + 200.0, warmup_s=0.0), 7)
    tc, lat = run.t_complete[:n], run.latency[:n]
    order = np.argsort(tc)
    tc, lat = tc[order], lat[order]
    rows = []
    for r in range(repeats):
        win = StreamingWindower(15.0, t0=float(tc[0]))
        t = np.empty(n, dtype=np.int64)
        flushes: list[int] = []
        next_flush = float(tc[0]) + 1.0
        gc.disable()
        for i in range(n):
            t0 = time.perf_counter_ns()
            win.add(float(tc[i]), float(lat[i]))
            t[i] = time.perf_counter_ns() - t0
            if tc[i] >= next_flush:
                f0 = time.perf_counter_ns()
                win.flush_until(float(tc[i]))
                flushes.append(time.perf_counter_ns() - f0)
                next_flush += 1.0
        gc.enable()
        fl = np.asarray(flushes, dtype=np.int64)
        rows.append({"repeat": r, "requests": n, **_pct(t),
                     "flush_p99_us": float(np.percentile(fl, 99)) / 1000.0 if fl.size else 0.0,
                     "flush_max_us": float(fl.max()) / 1000.0 if fl.size else 0.0,
                     "dropped_late": win.dropped_late})  # fmt: skip
    return pd.DataFrame(rows)


def allocations(n: int = 2000) -> dict[str, float]:
    model, tr, slo, series = _fitted()
    stream = list(series(20, 7200.0).summaries())[:n]
    det = Detector(model, tr, slo=slo, n_min=N_MIN, horizon=4)
    for w in stream[:100]:
        det.update(w)
    tracemalloc.start()
    before = tracemalloc.take_snapshot()
    for w in stream[100:]:
        det.update(w)
    after = tracemalloc.take_snapshot()
    tracemalloc.stop()
    alloc = sum(s.size_diff for s in after.compare_to(before, "filename") if s.size_diff > 0)
    return {
        "updates": n - 100,
        "retained_bytes_growth": float(alloc),
        "detector_state_bytes_pickled": float(len(pickle.dumps(det))),
    }


def _rss_kib() -> float:
    with open("/proc/self/status") as f:
        for line in f:
            if line.startswith("VmRSS:"):
                return float(line.split()[1])
    return float(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)


def many_streams(counts: tuple[int, ...], rounds: int = 20) -> pd.DataFrame:
    model, tr, slo, series = _fitted()
    stream = list(series(30, 7200.0).summaries())
    rows = []
    for k in counts:
        gc.collect()
        rss0 = _rss_kib()
        dets = [Detector(model, tr, slo=slo, n_min=N_MIN, horizon=4) for _ in range(k)]
        rss1 = _rss_kib()
        per = np.empty(k * rounds, dtype=np.int64)
        t_round = []
        j = 0
        for r in range(rounds):
            w = stream[r % len(stream)]
            t0r = time.perf_counter_ns()
            for d in dets:
                t0 = time.perf_counter_ns()
                d.update(w)
                per[j] = time.perf_counter_ns() - t0
                j += 1
            t_round.append(time.perf_counter_ns() - t0r)
        rows.append(
            {
                "streams": k,
                "rounds": rounds,
                "rss_added_kib_per_stream": (rss1 - rss0) / k,
                "round_ms_median": float(np.median(t_round)) / 1e6,
                "round_ms_max": float(np.max(t_round)) / 1e6,
                **_pct(per),
            }
        )
        del dets
    return pd.DataFrame(rows)


def sketch_agreement() -> pd.DataFrame:
    """Replay FreeInference TEST windows (busiest stratum) with sketch and exact quantiles."""
    from experiments.evaluate import Splits, fit, make_calibrator, slo_rule
    from experiments.production import freeinference as fi
    from experiments.registry import BY_NAME

    rec = fi.load(fi.WEEKS)
    rows = []
    runs_exact = fi.stratum_runs(rec, "deepseek-v4-flash", "A")
    splits = Splits.from_runs(
        runs_exact, {"train": "train", "cal_a": "cal_a", "cal_b": "cal_b", "test": "test"}
    )
    slo = slo_rule(splits.train)
    g = rec[(rec["service"] == "deepseek-v4-flash") & (rec["deployment"] == "A")]
    g = g[fi.in_week(g)]
    from sit.records import to_windows

    for name in ("sit-forecast", "sit-level", "static"):
        method = BY_NAME[name]
        cfg = method.grid[0]
        model = fit(method, cfg, splits.train, slo, seed=0)
        cal = make_calibrator("track", 0.05, method, model, splits, slo)
        n = diff = 0
        for r in splits.test:
            t0 = float(r.extra["t_load_start"])
            day = g[(g["t_obs"] >= t0) & (g["t_obs"] < t0 + fi.DAY_S)]
            sk = to_windows(day, fi.WIDTH_S, t0=t0, t1=t0 + fi.DAY_S, method="sketch")
            a = [
                d.alarm for d in Detector(model, cal, slo=slo, n_min=N_MIN, horizon=4).run(r.series)
            ]
            b = [d.alarm for d in Detector(model, cal, slo=slo, n_min=N_MIN, horizon=4).run(sk)]
            n += len(a)
            diff += int(np.sum(np.asarray(a) != np.asarray(b)))
        rows.append({"method": name, "windows": n, "decisions_differing": diff,
                     "share": diff / max(n, 1)})  # fmt: skip
    return pd.DataFrame(rows)


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--skip-production", action="store_true")
    a = ap.parse_args()
    reps, n_win, n_req = (2, 3000, 20000) if a.quick else (5, 20000, 200000)
    counts = (100, 1000) if a.quick else (1000, 10000)
    OUT.mkdir(parents=True, exist_ok=True)
    meta = {
        "machine": platform.machine(),
        "processor": platform.processor(),
        "python": platform.python_version(),
        "cpus": os.cpu_count(),
        "load_avg_at_start": os.getloadavg(),
        "quick": a.quick,
    }
    wu = window_update(reps, n_win)
    wu.to_csv(OUT / "window_update.csv", index=False)
    ing = ingestion(reps, n_req)
    ing.to_csv(OUT / "ingestion.csv", index=False)
    meta["allocations"] = allocations()
    ms = many_streams(counts)
    ms.to_csv(OUT / "many_streams.csv", index=False)
    if not a.skip_production:
        sk = sketch_agreement()
        sk.to_csv(OUT / "sketch_agreement.csv", index=False)
        print(sk.to_string(index=False))
    meta["load_avg_at_end"] = os.getloadavg()
    (OUT / "meta.json").write_text(json.dumps(meta, indent=1))
    print(wu.round(2).to_string(index=False))
    print(ing.round(2).to_string(index=False))
    print(ms.round(2).to_string(index=False))
    print(json.dumps(meta["allocations"]))


if __name__ == "__main__":
    main()
