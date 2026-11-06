"""BurstGPT adapter (Mode A): measured end-to-end latency of production LLM service requests.

Source: GitHub release ``v2.0`` of ``HPMLL/BurstGPT`` (Wang et al., KDD 2025; CC BY 4.0). Only
``BurstGPT_3.csv`` (110 consecutive days) carries ``Elapsed time``: "the full duration from
submitting the inference request to getting the complete final response (all tokens
included)", which "is not the same as TTFT". It is recorded in whole seconds (59% of rows are
0, mostly short responses). ``Timestamp`` is the submission time in seconds from the trace's
day 0, "calibrated to local time". A request's latency becomes observable at completion,
``Timestamp + Elapsed time``, which places it in a window. Rows with zero response tokens are
the trace's failures (status ``error``, no latency).

Strata are (model, log type): ``ChatGPT`` or ``GPT-4``, ``API log`` or ``Conversation log``.
"""

from __future__ import annotations

from collections.abc import Iterable

import numpy as np
import pandas as pd

from experiments.data import N_MIN, REPO, Run
from sit.records import to_windows

RAW = REPO / "data" / "external" / "burstgpt" / "BurstGPT_3.csv"
DAY_S = 86400.0
WIDTH_S = 300.0
N_DAYS = 110
#: Chronological splits by day of the trace: TRAIN 0-54, CAL-A 55-65, CAL-B 66-76, TEST 77-109.
SPLITS = (("train", 0, 55), ("cal_a", 55, 66), ("cal_b", 66, 77), ("test", 77, N_DAYS))
DEV_DAYS = range(0, 77)
TEST_DAYS = range(77, N_DAYS)


def split_of_day(day: int) -> str:
    for name, lo, hi in SPLITS:
        if lo <= day < hi:
            return name
    raise ValueError(f"day {day} outside the trace")


def read(days: Iterable[int] | None = None) -> pd.DataFrame:
    """Raw rows, optionally restricted to the given trace days (by submission time)."""
    from experiments.production.provenance import verify

    verify("burstgpt", RAW.name, RAW)
    df = pd.read_csv(RAW)
    t0 = float(df["Timestamp"].min())
    df["day"] = ((df["Timestamp"] - t0) // DAY_S).astype(int)
    df.attrs["t0"] = t0
    if days is not None:
        df = df[df["day"].isin(set(days))]
    return df


def to_records(raw: pd.DataFrame) -> pd.DataFrame:
    ok = raw["Response tokens"].to_numpy() > 0
    start = raw["Timestamp"].to_numpy(float)
    lat = raw["Elapsed time"].to_numpy(float)
    return pd.DataFrame(
        {
            "request_id": "burstgpt3:" + raw.index.astype(str),
            "t_start": start,
            "t_obs": start + np.where(ok, lat, 0.0),
            "latency_s": np.where(ok, lat, np.nan),
            "latency_type": "e2e",
            "service": raw["Model"].astype(str).to_numpy(),
            "deployment": raw["Log Type"].astype(str).to_numpy(),
            "status": np.where(ok, "ok", "error"),
            "origin": "burstgpt-v2.0",
            "session": raw["Session ID"].fillna("").astype(str).to_numpy(),
            "day": raw["day"].to_numpy(),
        }
    )


def stratum_runs(
    rec: pd.DataFrame, t0: float, model: str, log_type: str, width: float = WIDTH_S
) -> list[Run]:
    """One run per trace day (by completion time) of one (model, log type) stratum."""
    g = rec[(rec["service"] == model) & (rec["deployment"] == log_type)]
    day_obs = np.floor((g["t_obs"].to_numpy(float) - t0) / DAY_S).astype(np.int64)
    runs: list[Run] = []
    for d in np.unique(day_obs):
        if d < 0 or d >= N_DAYS:
            continue
        rows = g[day_obs == d]
        # A request submitted the day before and completed after midnight stays in its own split.
        rows = rows[rows["day"].map(split_of_day) == split_of_day(int(d))]
        start = t0 + float(d) * DAY_S
        series = to_windows(
            rows, width, t0=start, t1=start + DAY_S, run_id=f"{model}/{log_type}/{d}"
        )
        if not (series.n >= N_MIN).any():
            continue
        runs.append(
            Run(
                run_id=f"{model}/{log_type}/day{int(d):03d}",
                split=split_of_day(int(d)),
                workload=f"{model}/{log_type}",
                series=series,
                extra={"t_load_start": start, "day": int(d), "n_requests": len(rows)},
            )
        )
    return runs
