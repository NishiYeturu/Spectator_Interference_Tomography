"""End-to-end profile on production data: can the streaming monitor keep up, and where does the
offline evaluation spend its time? (engineering measurement; no result of the paper depends on it)

    python -m experiments.bench_e2e

1. **Streaming replay.** The busiest stream of the one-year trace (DeepSeek-V3-0324, the first
   three TEST days, about 2.3 million requests) is replayed in completion order through the
   library's streaming path: ``StreamingWindower.add`` per request (DDSketch windows of 300 s),
   ``flush_until`` once per simulated second, and ``Detector.update`` per emitted window, with
   SIT-forecast fitted on the stratum's TRAIN days in its registered configuration and a delayed-
   feedback tracker calibrated on CAL-B. Reported, from a timing pass (preallocated arrays,
   garbage collection on): per-request and per-window latency percentiles and total processing
   time against the three days covered; from a separate untimed pass: peak traced memory.
2. **Offline evaluation profile.** ``cProfile`` of the registered evaluation of one stratum
   (GLM-4.6-TEE, all ten detectors, five rules, five targets), with CAL-B standing in for TEST so
   that nothing new is read: the functions with the largest cumulative time.

Run on an otherwise idle machine. Output: ``results/bench/e2e_chutes.json``.
"""

from __future__ import annotations

import cProfile
import json
import pstats
import time
import tracemalloc

import numpy as np

from experiments.data import N_MIN, REPO
from experiments.evaluate import HORIZON, Splits, fit, make_calibrator, slo_rule
from experiments.production import chutes as cu
from experiments.registry import BY_NAME
from sit.detector import Detector
from sit.windows import StreamingWindower

OUT = REPO / "results" / "bench" / "e2e_chutes.json"
STREAM = "cu-deepseek-v3-0324-tee"
PCTS = (50, 95, 99, 99.9)


def _pct(ns: np.ndarray) -> dict[str, float]:
    out = {f"p{p:g}_us": float(np.percentile(ns, p)) / 1000.0 for p in PCTS}
    out["max_us"] = float(ns.max()) / 1000.0
    return out


def _replay(model, cal, slo, ts, ls, timed: bool):  # type: ignore[no-untyped-def]
    """One pass of the streaming path; with ``timed`` it records per-call times in preallocated
    arrays (no tracing), otherwise it runs plain so that memory can be traced separately."""
    win = StreamingWindower(cu.WIDTH_S, t0=324 * cu.DAY_S)
    det = Detector(model, cal, slo=slo, n_min=N_MIN, horizon=HORIZON)
    n = len(ts)
    add_ns = np.zeros(n if timed else 0, dtype=np.int64)
    flush_ns = np.zeros(n if timed else 0, dtype=np.int64)
    upd_ns = np.zeros(n if timed else 0, dtype=np.int64)
    nf = nu = 0
    next_flush = ts[0] + 1.0
    clock = time.perf_counter_ns
    wall0 = time.perf_counter()
    for i in range(n):
        t, x = ts[i], ls[i]
        if timed:
            t0 = clock()
            win.add(t, x)
            add_ns[i] = clock() - t0
        else:
            win.add(t, x)
        if t >= next_flush:
            if timed:
                f0 = clock()
                out = win.flush_until(t)
                flush_ns[nf] = clock() - f0
                nf += 1
            else:
                out = win.flush_until(t)
            for w in out:
                if timed:
                    u0 = clock()
                    det.update(w)
                    upd_ns[nu] = clock() - u0
                    nu += 1
                else:
                    det.update(w)
            next_flush = t + 1.0
    for w in win.flush_until(ts[-1] + cu.WIDTH_S):  # the last open window
        det.update(w)
    wall = time.perf_counter() - wall0
    return wall, add_ns, flush_ns[:nf], upd_ns[:nu], win, det


def streaming() -> dict[str, object]:
    runs = cu.stratum_runs(STREAM, range(282, 324))
    names = {"train": "train", "cal_a": "cal_a", "cal_b": "cal_b", "test": "cal_b"}
    splits = Splits.from_runs(runs, names)
    slo = slo_rule(splits.train, 0.9)
    meta = json.loads((REPO / "results/production/chutes/test" / STREAM / "meta.json").read_text())
    chosen = meta["chosen"]["sit-forecast"]
    method = BY_NAME["sit-forecast"]
    model = fit(method, chosen, splits.train, slo)
    cal = make_calibrator("track", 0.05, method, model, splits, slo)
    rows = [cu.to_records(cu.load_day(STREAM, d), STREAM) for d in (324, 325, 326)]
    t_obs = np.concatenate([r["t_obs"].to_numpy() for r in rows])
    lat = np.concatenate([r["latency_s"].to_numpy() for r in rows])
    ok = np.isfinite(lat)
    t_obs, lat = t_obs[ok], lat[ok]
    order = np.argsort(t_obs, kind="stable")  # observation order: start + TTFT
    t_obs, lat = t_obs[order], lat[order]
    # pass 1, timing, garbage collection left on so that its pauses show in the tails
    ts, ls = t_obs.tolist(), lat.tolist()  # built before any measurement, so not counted
    wall, add_ns, flush_ns, upd_ns, win, det = _replay(model, cal, slo, ts, ls, timed=True)
    # pass 2, memory only
    tracemalloc.start()
    _replay(model, cal, slo, ts, ls, timed=False)
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    covered = float(t_obs[-1] - t_obs[0])
    return {
        "stream": STREAM,
        "requests": len(t_obs),
        "windows_updated_timed": len(upd_ns),
        "simulated_seconds": covered,
        "processing_seconds_timed_pass": wall,
        "real_time_factor": covered / wall,
        "requests_per_second_processed": len(t_obs) / wall,
        "add": _pct(add_ns),
        "flush": _pct(flush_ns),
        "window_update": _pct(upd_ns),
        "peak_traced_mib_untimed_pass": peak / 2**20,  # the monitor's allocations, not the input
        "dropped_late": win.dropped_late,
        "alarms": int(det.stats.alarms) if hasattr(det.stats, "alarms") else None,
    }


def offline_profile() -> dict[str, object]:
    from experiments.evaluate import evaluate
    from experiments.registry import ALPHAS, METHODS, RULES

    runs = cu.stratum_runs("cu-glm-4.6-tee", range(282, 324))
    names = {"train": "train", "cal_a": "cal_a", "cal_b": "cal_b", "test": "cal_b"}
    splits = Splits.from_runs(runs, names)
    slo = slo_rule(splits.train, 0.9)
    pr = cProfile.Profile()
    t0 = time.perf_counter()
    pr.enable()
    evaluate(METHODS, splits, slo, ALPHAS, RULES, tag="profile")
    pr.disable()
    total = time.perf_counter() - t0
    st = pstats.Stats(pr)
    rows = []
    for (file, line, fn), (_cc, _nc, tt, ct, _callers) in st.stats.items():  # type: ignore[attr-defined]
        rows.append({"function": f"{file.split('/')[-1]}:{line}:{fn}", "cumulative_s": ct,
                     "own_s": tt})  # fmt: skip
    rows.sort(key=lambda r: -float(r["own_s"]))
    top_own = rows[:12]
    rows.sort(key=lambda r: -float(r["cumulative_s"]))
    return {"stratum": "cu-glm-4.6-tee", "total_s": total, "top_own_time": top_own,
            "top_cumulative": rows[:15]}  # fmt: skip


def main() -> None:
    res = {"streaming": streaming()}
    print(json.dumps(res["streaming"], indent=1), flush=True)
    res["offline_profile"] = offline_profile()
    for r in res["offline_profile"]["top_own_time"][:12]:  # type: ignore[index]
        print(f"{r['own_s']:8.2f} s own  {r['cumulative_s']:8.2f} s cum  {r['function']}")
    OUT.write_text(json.dumps(res, indent=1, default=float))


if __name__ == "__main__":
    main()
