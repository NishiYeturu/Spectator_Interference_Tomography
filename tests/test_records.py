"""The common request-record format and its integrity checks (sit.records)."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from sit.records import check_records, check_splits, clean, to_windows


def _records(n: int = 6, **over: object) -> pd.DataFrame:
    t = np.arange(n, dtype=float)
    lat = np.full(n, 0.5)
    df = pd.DataFrame(
        {
            "request_id": [f"r{i}" for i in range(n)],
            "t_start": t,
            "t_obs": t + lat,
            "latency_s": lat,
            "latency_type": "ttft",
            "service": "m",
            "deployment": "A",
            "status": "ok",
            "origin": "test",
            "session": [f"s{i // 2}" for i in range(n)],
        }
    )
    for k, v in over.items():
        df[k] = v
    return df


def test_clean_table_passes():
    rep = check_records(_records())
    assert rep.ok, rep.fatal
    assert rep.counts["duplicate_request_ids"] == 0
    assert rep.as_dict()["n_rows"] == 6


def test_each_fatal_problem_is_reported():
    assert "missing columns" in check_records(_records().drop(columns=["status"])).fatal[0]
    df = _records()
    df.loc[0, "latency_type"] = "e2e"
    assert any("mixed latency types" in f for f in check_records(df).fatal)
    df = _records()
    df.loc[1, "request_id"] = "r0"
    assert any("duplicate" in f for f in check_records(df).fatal)
    df = _records()
    df.loc[2, "t_obs"] = df.loc[2, "t_start"] - 1.0
    assert any("before they started" in f for f in check_records(df).fatal)
    df = _records()
    df.loc[3, "latency_s"] = -1.0
    assert any("non-finite latency" in f for f in check_records(df).fatal)
    df = _records()
    df.loc[3, "status"] = "weird"
    assert any("unknown status" in f for f in check_records(df).fatal)
    assert any("unknown latency" in f for f in check_records(_records(latency_type="tpot")).fatal)


def test_non_fatal_counts():
    df = _records()
    df.loc[0, "t_start"] = math.nan
    df.loc[1, "latency_s"] = 7200.0
    df.loc[1, "t_obs"] = df.loc[1, "t_start"] + 7200.0
    df.loc[2, "t_obs"] = df.loc[2, "t_obs"] + 3.0  # observed later than start + latency
    df.loc[3, ["status", "latency_s"]] = ["error", math.nan]
    df.loc[4, "status"] = "timeout"
    rep = check_records(df)
    assert rep.ok, rep.fatal
    assert rep.counts["missing_timestamps"] == 1
    assert rep.counts["latency_above_max"] == 1
    assert rep.counts["t_obs_not_start_plus_latency"] == 1
    assert rep.counts["errors"] == 1 and rep.counts["timeouts"] == 1
    assert len(clean(df)) == 5


def test_splits_and_session_crossing():
    df = _records(8)
    out = check_splits(df, [0.0, 4.0, 8.6], ["dev", "test"])
    assert out["rows_per_split"] == {"dev": 4, "test": 4}
    assert out["rows_outside"] == 0
    assert out["sessions"] == 4
    # Session s1 holds r2 (t_obs 2.5) and r3 (t_obs 3.5); a boundary at 3.0 separates them.
    out = check_splits(df, [0.0, 3.0, 8.6], ["dev", "test"])
    assert out["sessions_crossing_splits"] == 1
    with pytest.raises(ValueError):
        check_splits(df, [0.0, 1.0], ["a", "b"])


def test_windows_are_causal_and_typed():
    df = _records(6)
    df.loc[5, "status"] = "timeout"
    w = to_windows(df, 2.0, t0=0.0, t1=6.0)
    # t_obs = 0.5, 1.5 | 2.5, 3.5 | 4.5 (5.5 is a timeout, excluded)
    assert list(w.n) == [2, 2, 1]
    w2 = to_windows(df, 2.0, t0=0.0, t1=6.0, timeout_value_s=120.0)
    assert list(w2.n) == [2, 2, 2]
    assert w2.quantile(0.95)[2] > 100
    bad = _records()
    bad.loc[0, "latency_type"] = "e2e"
    with pytest.raises(ValueError):
        to_windows(bad, 2.0, t0=0.0, t1=6.0)
