"""FreeInference Agentic Trace adapter: gateway-measured TTFT of production agent requests.

Source: Hugging Face dataset ``harvardMadsys/freeinference_agentic_trace`` (Nixon et al. 2026,
CC BY 4.0), revision pinned in ``scripts/data/download_production.py``; only the request columns
SIT needs are fetched (``--tables requests``).

Measurement point (dataset card): the FreeInference gateway. ``start_ms`` is when the gateway
received the request, ``ttft_ms`` the time until the first token arrived from the upstream
provider, ``end_ms`` when the response completed. A monitor at the gateway observes a request's
TTFT at ``start_ms + ttft_ms``, which is ``t_obs``; windows are built on ``t_obs`` only.

Strata are (model, provider) pairs: providers are anonymized letters, so a stratum is one model
served by one upstream provider. Different strata are never pooled into one SLO.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

import numpy as np
import pandas as pd

from experiments.data import N_MIN, REPO, Run

RAW = REPO / "data" / "external" / "freeinference"
REQUESTS = RAW / "requests_sit"
#: The 16 weekly releases, in time order (dataset card).
WEEKS = (
    "2026-05-17_2026-05-23",
    "2026-05-24_2026-05-30",
    "2026-05-31_2026-06-06",
    "2026-06-07_2026-06-13",
    "2026-06-14_2026-06-20",
    "2026-06-21_2026-06-27",
    "2026-06-28_2026-07-04",
    "2026-07-05_2026-07-11",
    "2026-07-12_2026-07-18",
    "2026-07-19_2026-07-25",
    "2026-07-26_2026-08-01",
    "2026-08-02_2026-08-08",
    "2026-08-09_2026-08-15",
    "2026-08-16_2026-08-22",
    "2026-08-23_2026-08-29",
    "2026-08-30_2026-09-05",
)


def read_week(week: str, root: Path = REQUESTS) -> pd.DataFrame:
    path = root / f"{week}.parquet"
    if root == REQUESTS:  # the committed digests cover the default location only
        from experiments.production.provenance import verify

        verify("freeinference", f"requests_sit/{week}.parquet", path)
    return pd.read_parquet(path)


def to_records(raw: pd.DataFrame, week: str) -> pd.DataFrame:
    """Map FreeInference request rows to the common record format (``sit.records``).

    Status: ``ok`` when a first token was recorded (finite, non-negative ``ttft_ms``) on a
    streaming request; ``error`` otherwise. Non-streaming requests carry no separate first-token
    time and are excluded from TTFT streams (counted in the adapter report).
    """
    ttft = pd.to_numeric(raw["ttft_ms"], errors="coerce").to_numpy(float) / 1000.0
    start = pd.to_numeric(raw["start_ms"], errors="coerce").to_numpy(float) / 1000.0
    stream = raw["stream"].fillna(False).astype(bool).to_numpy() if "stream" in raw else None
    ok = np.isfinite(ttft) & (ttft >= 0)
    if stream is not None:
        ok &= stream
    step = raw["step"].astype("Int64").astype(str) if "step" in raw else pd.Series(raw.index)
    out = pd.DataFrame(
        {
            "request_id": week + ":" + raw["session_id"].astype(str) + ":" + step.astype(str),
            "t_start": start,
            "t_obs": np.where(ok, start + np.where(ok, ttft, 0.0), start),
            "latency_s": np.where(ok, ttft, np.nan),
            "latency_type": "ttft",
            "service": raw["model"].astype(str),
            "deployment": raw["provider"].astype(str),
            "status": np.where(ok, "ok", "error"),
            "origin": "freeinference",
            "session": raw["session_id"].astype(str),
        }
    )
    if stream is not None:
        out["stream"] = stream
    return out


def load(weeks: Iterable[str]) -> pd.DataFrame:
    """Records of the given weeks only (the TEST weeks are read once, by the final evaluation)."""
    frames = [to_records(read_week(w), w).assign(week=w) for w in weeks]
    return pd.concat(frames, ignore_index=True)


# --- Design fixed in PROTOCOL_P section 4 -------------------------------------------------------

#: Chronological splits by release week: TRAIN weeks 1-10, CAL-A week 11, CAL-B week 12,
#: TEST weeks 13-16. Sessions never cross a release week (dataset card), so no session spans two
#: splits.
SPLIT_OF_WEEK = {
    w: ("train" if i < 10 else "cal_a" if i == 10 else "cal_b" if i == 11 else "test")
    for i, w in enumerate(WEEKS)
}
DEV_WEEKS = WEEKS[:12]
TEST_WEEKS = WEEKS[12:]
WIDTH_S = 300.0
DAY_S = 86400.0


def week_days(week: str) -> tuple[float, float]:
    """UTC epoch seconds of the first day's start and the last day's end of a release week."""
    first, last = week.split("_")
    t0 = pd.Timestamp(first, tz="UTC").timestamp()
    t1 = pd.Timestamp(last, tz="UTC").timestamp() + DAY_S
    return t0, t1


def in_week(rec: pd.DataFrame) -> np.ndarray:
    """Rows observed inside their own release week's UTC days (stragglers are dropped)."""
    keep = np.zeros(len(rec), dtype=bool)
    for w, idx in rec.groupby("week").indices.items():
        t0, t1 = week_days(str(w))
        t = rec["t_obs"].to_numpy(float)[idx]
        keep[idx] = (t >= t0) & (t < t1)
    return keep


def stratum_runs(
    rec: pd.DataFrame,
    model: str,
    provider: str,
    width: float = WIDTH_S,
    split_of_week: dict[str, str] = SPLIT_OF_WEEK,
) -> list[Run]:
    """One run per UTC day of one (model, provider) stratum, windows of ``width`` seconds.

    Days without any determined window are dropped (they carry no decision and no label).
    """
    from sit.records import to_windows

    g = rec[(rec["service"] == model) & (rec["deployment"] == provider)]
    g = g[in_week(g)]
    runs: list[Run] = []
    day = np.floor(g["t_obs"].to_numpy(float) / DAY_S).astype(np.int64)
    for d in np.unique(day):
        rows = g[day == d]
        t0 = float(d) * DAY_S
        series = to_windows(rows, width, t0=t0, t1=t0 + DAY_S, run_id=f"{model}/{provider}/{d}")
        if not (series.n >= N_MIN).any():
            continue
        week = str(rows["week"].iloc[0])
        runs.append(
            Run(
                run_id=f"{model}/{provider}/{pd.Timestamp(t0, unit='s', tz='UTC').date()}",
                split=split_of_week[week],
                workload=f"{model}/{provider}",
                series=series,
                extra={"t_load_start": t0, "week": week, "n_requests": len(rows)},
            )
        )
    return sorted(runs, key=lambda r: float(r.extra["t_load_start"]))  # type: ignore[arg-type]
