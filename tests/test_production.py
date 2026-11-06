"""Production-trace adapter and analyses on synthetic stand-ins (no external data needed)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from experiments.production import analyze
from experiments.production import freeinference as fi
from sit.records import check_records

WEEK = "2026-08-09_2026-08-15"


def _raw(n: int = 1200, seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    t0 = pd.Timestamp("2026-08-09", tz="UTC").timestamp() * 1000
    start = t0 + np.sort(rng.uniform(0, 2 * 86400e3, n))
    start[0] = t0 - 3600e3  # a straggler from the day before the week
    return pd.DataFrame(
        {
            "session_id": [f"s{i % 7}" for i in range(n)],
            "step": np.arange(n),
            "start_ms": start.astype(np.int64),
            "end_ms": (start + 5000).astype(np.int64),
            "ttft_ms": np.where(np.arange(n) == 5, np.nan, rng.uniform(100, 3000, n)),
            "model": "m",
            "provider": "A",
            "stream": True,
        }
    )


def test_records_are_valid_and_causal():
    rec = fi.to_records(_raw(), WEEK)
    rep = check_records(rec)
    assert rep.ok, rep.fatal
    assert rep.counts["errors"] == 1  # the missing TTFT
    ok = rec["status"] == "ok"
    assert np.allclose(rec.loc[ok, "t_obs"], rec.loc[ok, "t_start"] + rec.loc[ok, "latency_s"])
    assert rec["request_id"].is_unique


def test_day_runs_drop_stragglers_and_use_the_week_split():
    rec = fi.to_records(_raw(), WEEK).assign(week=WEEK)
    assert int((~fi.in_week(rec)).sum()) == 1
    runs = fi.stratum_runs(rec, "m", "A", width=3600.0)
    assert [r.split for r in runs] == ["test", "test"]
    assert all(len(r.series) == 24 for r in runs)
    total = sum(int(r.series.n.sum()) for r in runs)
    assert total == int((rec["status"] == "ok").sum()) - 1  # the straggler is not windowed


def test_equivalence_bound_and_first_episode():
    rows = []
    for run in range(3):
        for onset in (5, 9):
            for method, early in (("sit-forecast", onset == 5), ("sit-level", False)):
                rows.append(
                    {"run_id": f"d{run}", "onset": onset, "method": method, "eligible": True,
                     "early": early, "rule": "track", "alpha": 0.05, "seed": 0}
                )  # fmt: skip
    ep = pd.DataFrame(rows)
    eq = analyze.equivalence(ep)
    assert eq["n"] == 6 and eq["only_forecast"] == 3 and eq["only_level"] == 0
    assert eq["upper95_p_only_forecast"] > 0.5 and not eq["equivalence_shown"]
    first = analyze.first_per_run(ep[ep["method"] == "sit-forecast"])
    assert sorted(first["onset"].unique()) == [5]
    assert analyze.cp_upper(0, 29) < 0.10 < analyze.cp_upper(0, 28)
