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
from sit.windows import MAX_WINDOWS, WindowSeries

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


def read_windows_csv(
    path: str | Path, width: float, run_id: str = "", max_windows: int = MAX_WINDOWS
) -> WindowSeries:
    """Read a window file written by :func:`write_windows_csv`.

    Rows must be in time order with ``t_start`` spaced by multiples of ``width``, and at least one
    pair exactly ``width`` apart (so a wrong ``--width`` is caught, not read as huge gaps). Missing
    windows, a gap of ``k`` widths, are filled with ``k - 1`` empty windows, because the detector
    needs consecutive windows; ``meta["filled_windows"]`` on the result counts them. A file that
    would need more than ``max_windows`` windows raises ``ValueError`` naming the widest gap.
    """
    if not (math.isfinite(width) and width > 0):
        raise ValueError(f"width must be positive and finite, got {width!r}")
    with open(path, newline="") as fh:
        reader = csv.DictReader(fh)
        rows = list(reader)
        fields = reader.fieldnames or []
    qcols = [c for c in fields if c.startswith("q")]
    probs = tuple(float(c[1:]) for c in qcols)
    t = np.asarray([float(r["t_start"]) for r in rows])
    n = np.asarray([int(float(r["n"])) for r in rows], dtype=np.int64)
    q = np.asarray([[float(r[c]) for c in qcols] for r in rows]).reshape(len(rows), len(qcols))
    mean = np.asarray([float(r["mean"]) for r in rows])
    filled = 0
    if len(t) >= 2:
        d = np.diff(t)
        if not np.all(np.isfinite(t)) or np.any(d <= 0):
            raise ValueError(f"{path}: t_start must increase strictly (rows out of order?)")
        k = d / width
        steps = np.rint(k).astype(np.int64)
        if not np.allclose(k, steps, rtol=0.0, atol=1e-6):
            raise ValueError(f"{path}: t_start is not spaced by multiples of width {width}")
        if int(np.min(steps)) != 1:
            raise ValueError(
                f"{path}: no two windows are {width} s apart (smallest spacing "
                f"{float(np.min(d)):g} s); does width match the file?"
            )
        if int(np.max(steps)) > 1:
            idx = np.concatenate([[0], np.cumsum(steps)])
            total = int(idx[-1]) + 1
            if total > max_windows:
                j = int(np.argmax(steps))
                raise ValueError(
                    f"{path}: rows {j + 1} and {j + 2} (t_start {t[j]!r} and {t[j + 1]!r}) are "
                    f"{int(steps[j])} windows apart; filling the gaps would make {total} windows, "
                    f"more than max_windows={max_windows} (is a t_start wrong?)"
                )
            filled = total - len(t)
            t_all = t[0] + width * np.arange(total)
            n_all = np.zeros(total, dtype=np.int64)
            q_all = np.full((total, len(qcols)), np.nan)
            m_all = np.full(total, np.nan)
            n_all[idx], q_all[idx], m_all[idx] = n, q, mean
            t, n, q, mean = t_all, n_all, q_all, m_all
    return WindowSeries(t_start=t, width=float(width), n=n, probs=probs, q=q, mean=mean,
                        run_id=run_id, meta={"filled_windows": filled})  # fmt: skip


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
