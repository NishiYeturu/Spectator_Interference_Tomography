"""CSV and JSON input/output for request logs, window series and fitted detectors.

Only the standard library and NumPy are needed, so the detector can run inside a small
metrics sidecar.
"""

from __future__ import annotations

import csv
import json
import math
from dataclasses import asdict
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

from sit.calibrate import Calibrator, DelayedQuantileTracker, PACThreshold, SplitConformal
from sit.features import FeatureConfig
from sit.models import SITForecast
from sit.windows import WindowSeries

__all__ = [
    "load_bundle",
    "read_requests_csv",
    "read_windows_csv",
    "save_bundle",
    "write_windows_csv",
]

BUNDLE_VERSION = 1


def read_requests_csv(path: str | Path) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
    """Read ``t_complete`` and ``latency`` columns (seconds) from a CSV with a header."""
    with open(path, newline="") as fh:
        rows = list(csv.DictReader(fh))
    if not rows:
        return np.zeros(0), np.zeros(0)
    t = np.asarray([float(r["t_complete"]) for r in rows])
    lat = np.asarray([float(r["latency"]) for r in rows])
    return t, lat


def write_windows_csv(series: WindowSeries, path: str | Path) -> None:
    cols = ["t_start", "n", "mean"] + [f"q{p:g}" for p in series.probs]
    with open(path, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(cols)
        for i in range(len(series)):
            w.writerow(
                [repr(float(series.t_start[i])), int(series.n[i]), repr(float(series.mean[i]))]
                + [repr(float(v)) for v in series.q[i]]
            )


def read_windows_csv(path: str | Path, width: float, run_id: str = "") -> WindowSeries:
    with open(path, newline="") as fh:
        reader = csv.DictReader(fh)
        rows = list(reader)
        fields = reader.fieldnames or []
    qcols = [c for c in fields if c.startswith("q")]
    probs = tuple(float(c[1:]) for c in qcols)
    return WindowSeries(
        t_start=np.asarray([float(r["t_start"]) for r in rows]),
        width=float(width),
        n=np.asarray([int(float(r["n"])) for r in rows], dtype=np.int64),
        probs=probs,
        q=np.asarray([[float(r[c]) for c in qcols] for r in rows]).reshape(len(rows), len(qcols)),
        mean=np.asarray([float(r["mean"]) for r in rows]),
        run_id=run_id,
    )


def _calibrator_state(cal: Calibrator) -> dict[str, Any]:
    if isinstance(cal, DelayedQuantileTracker):
        return {
            "kind": "track",
            "alpha": cal.alpha,
            "eta_frac": cal.eta_frac,
            "margin": cal.margin,
            "lo": cal.lo,
            "hi": cal.hi,
            "tau": cal.threshold,
        }
    if isinstance(cal, PACThreshold):
        return {"kind": "pac", "alpha": cal.alpha, "delta": cal.delta, "tau": cal.threshold}
    if isinstance(cal, SplitConformal):
        return {"kind": "split", "alpha": cal.alpha, "tau": cal.threshold}
    raise TypeError(f"cannot serialise calibrator {type(cal).__name__}")


def _calibrator_from_state(st: dict[str, Any]) -> Calibrator:
    kind = st["kind"]
    tau = float(st["tau"]) if st["tau"] is not None else math.inf
    if kind == "track":
        t = DelayedQuantileTracker(st["alpha"], st["eta_frac"], st["margin"])
        t.lo, t.hi, t._tau = float(st["lo"]), float(st["hi"]), tau
        return t
    if kind == "pac":
        p = PACThreshold(st["alpha"], st["delta"])
        p._threshold = tau
        return p
    if kind == "split":
        s = SplitConformal(st["alpha"])
        s._threshold = tau
        return s
    raise ValueError(f"unknown calibrator kind {kind!r}")


def save_bundle(
    path: str | Path, model: SITForecast, calibrator: Calibrator, *, n_min: int
) -> None:
    """Save a fitted SIT forecaster and calibrator as JSON."""
    if model._w is None or model._mu is None or model._sd is None:
        raise RuntimeError("model is not fitted")
    tau = calibrator.threshold
    state = _calibrator_state(calibrator)
    state["tau"] = tau if math.isfinite(tau) else None
    payload = {
        "version": BUNDLE_VERSION,
        "model": {
            "name": model.name,
            "features": asdict(model.features),
            "horizon": model.horizon,
            "ridge_lambda": model.ridge_lambda,
            "w": model._w.tolist(),
            "b": model._b,
            "mu": model._mu.tolist(),
            "sd": model._sd.tolist(),
        },
        "calibrator": state,
        "n_min": n_min,
    }
    Path(path).write_text(json.dumps(payload, indent=2))


def load_bundle(path: str | Path) -> tuple[SITForecast, Calibrator, int]:
    """Load a bundle written by :func:`save_bundle`."""
    payload = json.loads(Path(path).read_text())
    if payload.get("version") != BUNDLE_VERSION:
        raise ValueError("unsupported bundle version")
    m = payload["model"]
    model = SITForecast(FeatureConfig(**m["features"]), m["horizon"], m["ridge_lambda"], m["name"])
    model._w = np.asarray(m["w"], dtype=float)
    model._b = float(m["b"])
    model._mu = np.asarray(m["mu"], dtype=float)
    model._sd = np.asarray(m["sd"], dtype=float)
    return model, _calibrator_from_state(payload["calibrator"]), int(payload["n_min"])
