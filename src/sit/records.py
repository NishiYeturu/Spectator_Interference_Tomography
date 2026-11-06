"""One request-record format for every dataset SIT is evaluated on, with integrity checks.

Each dataset adapter (CPU testbed, production traces, replays) produces a table with the columns
of :data:`COLUMNS`, one row per request, plus a provenance record. The detector never sees the
table: :func:`to_windows` turns the rows of one stream into the causal window series the detector
consumes, using only what a monitor at the measurement point could have seen at each window's end.

Rows keep the dataset's own timestamps (``t_start``, ``t_obs`` in seconds on the dataset's clock),
so every transformation stays recoverable. ``latency_type`` names what was measured and where;
streams of different types are never mixed (:func:`check_records`).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from sit.windows import DEFAULT_PROBS, WindowSeries, windows_from_requests

#: Measured quantities. The measurement boundary is recorded per dataset in its provenance.
LATENCY_TYPES = {
    "ttft": "time to first token, request receipt to first output token",
    "e2e": "end to end, request submission to complete response",
    "inference": "model execution time only, excluding queueing and transfer",
    "queue": "time spent waiting before execution",
}
STATUSES = ("ok", "error", "timeout")

#: Required columns and their meaning.
COLUMNS = {
    "request_id": "unique within the dataset",
    "t_start": "request start at the measurement point (s, dataset clock)",
    "t_obs": "time the latency became observable at the measurement point (s, dataset clock)",
    "latency_s": "measured latency of type latency_type (s); NaN when status is error",
    "latency_type": f"one of {sorted(LATENCY_TYPES)}",
    "service": "model or service identifier",
    "deployment": "provider, cluster or deployment identifier ('' if none)",
    "status": f"one of {STATUSES}",
    "origin": "dataset identifier",
    "session": "session identifier ('' if none)",
}


@dataclass
class CheckReport:
    """Counts of every integrity problem found; ``fatal`` lists the problems that block analysis."""

    n_rows: int
    counts: dict[str, int] = field(default_factory=dict)
    fatal: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.fatal

    def as_dict(self) -> dict[str, object]:
        return {"n_rows": self.n_rows, **self.counts, "fatal": list(self.fatal)}


def check_records(
    df: pd.DataFrame,
    *,
    max_latency_s: float = 3600.0,
    clock_tol_s: float = 0.002,
) -> CheckReport:
    """Integrity checks on a request-record table.

    Fatal: missing columns, more than one latency type, unknown statuses or latency types,
    duplicate request ids, rows observed before they started, and OK rows whose latency is
    missing, negative or not finite. Counted but not fatal: missing timestamps (dropped by
    :func:`clean`), latencies above ``max_latency_s``, rows whose ``t_obs`` differs from
    ``t_start + latency_s`` by more than ``clock_tol_s`` (expected for latency types observed at a
    later event than their end, e.g. e2e logged with a delay), errors, timeouts.
    """
    rep = CheckReport(n_rows=len(df))
    missing = [c for c in COLUMNS if c not in df.columns]
    if missing:
        rep.fatal.append(f"missing columns {missing}")
        return rep
    types = sorted(set(df["latency_type"].astype(str)))
    rep.counts["latency_types"] = len(types)
    if len(types) > 1:
        rep.fatal.append(f"mixed latency types {types}")
    unknown_types = [t for t in types if t not in LATENCY_TYPES]
    if unknown_types:
        rep.fatal.append(f"unknown latency types {unknown_types}")
    bad_status = ~df["status"].isin(STATUSES)
    rep.counts["unknown_status"] = int(bad_status.sum())
    if bad_status.any():
        rep.fatal.append("unknown status values")
    dup = df["request_id"].duplicated(keep=False)
    rep.counts["duplicate_request_ids"] = int(dup.sum())
    if dup.any():
        rep.fatal.append("duplicate request ids")
    ts, to = df["t_start"].to_numpy(float), df["t_obs"].to_numpy(float)
    lat = df["latency_s"].to_numpy(float)
    miss_t = ~np.isfinite(ts) | ~np.isfinite(to)
    rep.counts["missing_timestamps"] = int(miss_t.sum())
    with np.errstate(invalid="ignore"):
        before = np.isfinite(ts) & np.isfinite(to) & (to < ts - clock_tol_s)
        ok = df["status"].eq("ok").to_numpy()
        bad_lat = ok & (~np.isfinite(lat) | (lat < 0))
        too_long = ok & np.isfinite(lat) & (lat > max_latency_s)
        drift = ok & ~miss_t & np.isfinite(lat) & (np.abs(to - (ts + lat)) > clock_tol_s)
    rep.counts["observed_before_start"] = int(before.sum())
    if before.any():
        rep.fatal.append("rows observed before they started")
    rep.counts["invalid_latency_ok_rows"] = int(bad_lat.sum())
    if bad_lat.any():
        rep.fatal.append("OK rows with missing, negative or non-finite latency")
    rep.counts["latency_above_max"] = int(too_long.sum())
    rep.counts["t_obs_not_start_plus_latency"] = int(drift.sum())
    rep.counts["errors"] = int(df["status"].eq("error").sum())
    rep.counts["timeouts"] = int(df["status"].eq("timeout").sum())
    order = np.argsort(ts, kind="stable")
    rep.counts["start_order_inversions_in_file"] = int(np.sum(np.diff(order) < 0))
    return rep


def clean(df: pd.DataFrame) -> pd.DataFrame:
    """Drop rows without timestamps; keep everything else (errors stay, with their status)."""
    keep = np.isfinite(df["t_start"].to_numpy(float)) & np.isfinite(df["t_obs"].to_numpy(float))
    out: pd.DataFrame = df.loc[keep].reset_index(drop=True)
    return out


def check_splits(
    df: pd.DataFrame,
    boundaries: Sequence[float],
    names: Sequence[str],
    *,
    session_col: str = "session",
) -> dict[str, object]:
    """Assign chronological splits by ``t_obs`` and report sessions that cross a boundary.

    ``boundaries`` are the split edges ``b_0 < b_1 < ... < b_k`` (k = ``len(names)``). Rows outside
    ``[b_0, b_k)`` get split ``""``.
    """
    b = np.asarray(boundaries, dtype=float)
    if len(b) != len(names) + 1 or np.any(np.diff(b) <= 0):
        raise ValueError("boundaries must be increasing and one longer than names")
    idx = np.searchsorted(b, df["t_obs"].to_numpy(float), side="right") - 1
    lab = np.array([names[i] if 0 <= i < len(names) else "" for i in idx], dtype=object)
    out: dict[str, object] = {
        "rows_per_split": {n: int((lab == n).sum()) for n in names},
        "rows_outside": int((lab == "").sum()),
    }
    sess = df[session_col].astype(str).to_numpy()
    has = sess != ""
    if has.any():
        tab = pd.DataFrame({"s": sess[has], "split": lab[has]})
        per = tab.groupby("s")["split"].nunique()
        out["sessions"] = len(per)
        out["sessions_crossing_splits"] = int((per > 1).sum())
    return out | {"labels": lab}


def to_windows(
    df: pd.DataFrame,
    width: float,
    *,
    t0: float,
    t1: float,
    probs: Sequence[float] = DEFAULT_PROBS,
    method: str = "exact",
    run_id: str = "",
    timeout_value_s: float | None = None,
) -> WindowSeries:
    """Causal window series of one stream: OK rows bucketed by the time they became observable.

    A window ``[t0 + k*width, t0 + (k+1)*width)`` holds exactly the requests whose latency was
    observable before the window closed, so its quantiles are computable at its end. Errors carry
    no latency and are excluded; timeouts enter at ``timeout_value_s`` when given (a lower bound
    on their latency, as in the CPU testbed) and are excluded otherwise.
    """
    if df["latency_type"].nunique() > 1:
        raise ValueError("a window series must hold a single latency type")
    ok = df["status"].eq("ok")
    lat = df["latency_s"].to_numpy(float)
    t_obs = df["t_obs"].to_numpy(float)
    keep = ok.to_numpy()
    vals = lat.copy()
    if timeout_value_s is not None:
        to = df["status"].eq("timeout").to_numpy()
        vals[to] = timeout_value_s
        keep = keep | to
    return windows_from_requests(
        t_obs[keep], vals[keep], width, t0=t0, t1=t1, probs=probs, method=method, run_id=run_id
    )
