"""H5: CPU cost per window update and state size of the streaming detectors.

    python -m experiments.overhead

Each method is fit with its selected configuration (``results/testbed/meta.json``) on the testbed
TRAIN runs, calibrated on CAL-B with the tracking rule, then fed the TEST windows one at a time
through :class:`sit.detector.Detector`; every update (score, decision, delayed feedback) is timed
with ``perf_counter_ns``. The quantile sketch is measured separately: insert cost, size, and its
largest relative error against exact order statistics on the TEST requests' TTFT.

Timings depend on the machine; run this on an otherwise idle host (here: the testbed VM after the
campaign finished). Outputs: ``results/overhead/{overhead,sketch}.csv`` and ``meta.json``.
"""

from __future__ import annotations

import json
import math
import pickle
import platform
import time
from pathlib import Path

import numpy as np
import pandas as pd

from experiments.data import REPO, TESTBED_DIR, WIDTH_S, load_campaign, read_testbed_requests
from experiments.evaluate import Splits, fit, make_calibrator, slo_rule
from experiments.registry import METHODS, PRIMARY_ALPHA
from sit.detector import Detector
from sit.sketch import DDSketch

OUT = REPO / "results" / "overhead"
REPEATS = 5


def detector_costs(
    splits: Splits, slo: float, chosen: dict[str, dict[str, object]]
) -> pd.DataFrame:
    stream = [w for r in splits.test for w in r.series.summaries()]
    rows = []
    for method in METHODS:
        cfg = dict(chosen.get(method.name, method.grid[0]))
        model = fit(method, cfg, splits.train, slo, seed=0)
        cal = make_calibrator("track", PRIMARY_ALPHA, method, model, splits, slo)
        times: list[int] = []
        det = None
        for _ in range(REPEATS):
            det = Detector(model, cal, slo=slo, n_min=20, horizon=4)
            for w in stream[:20]:  # warm caches; not timed
                det.update(w)
            det = Detector(model, cal, slo=slo, n_min=20, horizon=4)
            for w in stream:
                t0 = time.perf_counter_ns()
                det.update(w)
                times.append(time.perf_counter_ns() - t0)
        assert det is not None
        per_stream = len(pickle.dumps((det._stream, det.calibrator, det._pending)))
        us = np.asarray(times, dtype=float) / 1e3
        rows.append(
            {
                "method": method.name,
                "config": json.dumps(cfg, sort_keys=True),
                "updates": len(times),
                "us_median": float(np.median(us)),
                "us_p99": float(np.percentile(us, 99)),
                "us_mean": float(us.mean()),
                "state_bytes": per_stream,
                "model_bytes": len(pickle.dumps(model)),
            }
        )
    return pd.DataFrame(rows)


def sketch_costs(root: Path, test_ids: list[str], eps: float = 0.01) -> pd.DataFrame:
    rows = []
    probs = (0.5, 0.75, 0.9, 0.95, 0.99)
    for rid in test_ids:
        obs, man = read_testbed_requests(root / rid)
        t0 = float(man["t_load_start"]) + 150.0
        t = obs["t_obs"].to_numpy()
        x = obs["ttft"].to_numpy()
        keep = t >= t0
        t, x = t[keep], x[keep]
        idx = ((t - t0) // WIDTH_S).astype(int)
        worst = 0.0
        add_ns = 0
        n_add = 0
        sizes = []
        for k in np.unique(idx):
            v = x[idx == k]
            if len(v) < 20:
                continue
            sk = DDSketch(eps=eps)
            s0 = time.perf_counter_ns()
            for val in v:
                sk.add(float(val))
            add_ns += time.perf_counter_ns() - s0
            n_add += len(v)
            srt = np.sort(v)
            for p in probs:
                exact = float(srt[math.floor(p * (len(v) - 1))])
                if exact > 0:
                    worst = max(worst, abs(sk.quantile(p) - exact) / exact)
            sizes.append(len(pickle.dumps(sk)))
        rows.append(
            {
                "run_id": rid,
                "eps": eps,
                "values": n_add,
                "us_per_add": add_ns / 1e3 / max(n_add, 1),
                "max_rel_err": worst,
                "state_bytes": float(np.median(sizes)) if sizes else math.nan,
            }
        )
    return pd.DataFrame(rows)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    runs = load_campaign()
    conv = [r for r in runs if not r.split.startswith("shift")]
    splits = Splits.from_runs(conv, {k: k for k in ("train", "cal_a", "cal_b", "test")})
    meta_path = REPO / "results" / "testbed" / "meta.json"
    meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}
    slo = float(meta.get("slo_conv_s", slo_rule(splits.train)))
    det = detector_costs(splits, slo, meta.get("chosen", {}))
    det.to_csv(OUT / "overhead.csv", index=False)
    sk = sketch_costs(TESTBED_DIR, [r.run_id for r in splits.test])
    sk.to_csv(OUT / "sketch.csv", index=False)
    (OUT / "meta.json").write_text(
        json.dumps(
            {
                "python": platform.python_version(),
                "machine": platform.machine(),
                "processor": platform.processor(),
                "repeats": REPEATS,
                "test_windows": sum(len(r.series) for r in splits.test),
                "note": "wall-clock per update on the testbed VM after the campaign",
            },
            indent=1,
        )
    )
    print(det[["method", "us_median", "us_p99", "state_bytes"]].round(1).to_string(index=False))
    print(sk.round(4).to_string(index=False))


if __name__ == "__main__":
    main()
