"""Turn the monitor's outputs file into window series a detector can be fitted on.

The service appends every closed window (``WindowRecord``) to ``outputs_file`` as one JSON line.
:func:`export_windows` reads those lines for one stream and one latency metric and writes the
windows CSV of :func:`sit.io.write_windows_csv`, which ``sit fit`` and ``sit replay`` read. So a
detector for a stream is fitted on the windows the platform itself computed, with the same
window grid, completion-time assignment and sketch quantiles it will see online.

A window can appear twice in the file: after a crash, recovery replays the journal from the last
checkpoint and closes the same windows again (with identical content, because the engine is
deterministic). Duplicates are collapsed by window index and counted; differing duplicates are
an error. Windows missing from the file (the monitor was down) stay missing here and become
empty windows when the CSV is read back (``meta["filled_windows"]``).
"""

from __future__ import annotations

import json
import math
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np

from sit.io import write_windows_csv
from sit.windows import WindowSeries

__all__ = ["export_windows", "read_window_records"]


def read_window_records(path: str | Path, stream: str) -> Iterator[dict[str, Any]]:
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            rec = json.loads(line)
            if rec.get("type") == "WindowRecord" and rec.get("stream") == stream:
                yield rec


def export_windows(outputs: str | Path, stream: str, metric: str, out: str | Path,
                   t_from: float | None = None, t_to: float | None = None) -> dict[str, Any]:  # fmt: skip
    """Write ``stream``'s windows of ``metric`` (``ttft``, ``e2e`` or ``queue``) whose start lies
    in ``[t_from, t_to)`` to ``out``; returns counts for the caller to report."""
    by_index: dict[int, dict[str, Any]] = {}
    duplicates = 0
    for rec in read_window_records(outputs, stream):
        if t_from is not None and rec["t_start"] < t_from:
            continue
        if t_to is not None and rec["t_start"] >= t_to:
            continue
        k = int(rec["index"])
        if k in by_index:
            if json.dumps(by_index[k], sort_keys=True) != json.dumps(rec, sort_keys=True):
                raise ValueError(f"window {k} of {stream} appears twice with different content")
            duplicates += 1
            continue
        by_index[k] = rec
    if not by_index:
        raise ValueError(f"no windows of {stream!r} in {outputs}")
    keys = sorted(by_index)
    first = by_index[keys[0]]
    if metric not in first["latency"]:
        raise ValueError(f"metric {metric!r} not in the records (have {sorted(first['latency'])})")
    probs = tuple(float(p) for p in first["latency"][metric]["q"])
    width = float(first["t_end"]) - float(first["t_start"])
    t = np.asarray([float(by_index[k]["t_start"]) for k in keys])
    n = np.asarray([int(by_index[k]["latency"][metric]["n"]) for k in keys], dtype=np.int64)
    # JSON object keys are the probabilities' str() (which is repr() for floats)
    q = np.asarray([[float(by_index[k]["latency"][metric]["q"][str(p)]) for p in probs]
                    for k in keys])  # fmt: skip
    mean = np.asarray([float(by_index[k]["latency"][metric].get("mean", math.nan)) for k in keys])
    no_mean = int(np.sum((n > 0) & ~np.isfinite(mean)))
    series = WindowSeries(t_start=t, width=width, n=n, probs=probs, q=q, mean=mean,
                          run_id=f"{stream}:{metric}")  # fmt: skip
    write_windows_csv(series, out)
    span = (keys[-1] - keys[0] + 1) if keys else 0
    return {"stream": stream, "metric": metric, "width_s": width, "windows": len(keys),
            "missing_windows": span - len(keys), "duplicates": duplicates,
            "windows_without_mean": no_mean, "t_first": float(t[0]), "t_last": float(t[-1])}  # fmt: skip
