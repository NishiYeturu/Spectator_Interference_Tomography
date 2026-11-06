"""Day-level inference (experiments/production/day_level.py) and the one-year trace's adapter
(experiments/production/chutes.py): known answers, validity of the bounds, day placement."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from experiments.production import chutes
from experiments.production.day_level import analyse, betting_upper, day_shares


def _episodes(rows: list[tuple[str, int, bool, bool]]) -> pd.DataFrame:
    """Per-episode rows for SIT-forecast and SIT-level: (run_id, onset, forecast early, level early)."""
    out = []
    for run_id, onset, f, lv in rows:
        for method, early in (("sit-forecast", f), ("sit-level", lv)):
            out.append({"dataset": run_id.split("/")[0], "method": method, "rule": "track",
                        "alpha": 0.05, "seed": 0, "run_id": run_id, "onset": onset,
                        "eligible": True, "early": early})  # fmt: skip
    return pd.DataFrame(out)


def test_day_shares_pool_strata_within_a_day_and_sort_days_in_time_order():
    ep = _episodes([
        ("a/day330", 1, True, False), ("b/day330", 7, False, False),
        ("a/day325", 3, False, True), ("a/day325", 9, True, True),
    ])  # fmt: skip
    d = day_shares(ep)
    assert list(d["day"]) == ["day325", "day330"]
    assert list(d["n"]) == [2, 2]
    assert list(d["only_forecast"]) == [0, 1] and list(d["only_level"]) == [1, 0]
    assert list(d["p"]) == [0.0, 0.5] and list(d["q"]) == [0.5, 0.0]


def test_the_day_bounds_on_all_quiet_days_and_after_one_only_forecast_day():
    rows = [(f"a/day{324 + i}", 1, False, False) for i in range(43)]
    res = analyse(_episodes(rows))
    assert res["days"] == 43 and res["days_with_only_forecast"] == 0
    # with every share zero the fixed bet of 0.95 comes close to the best possible bound,
    # 1 - 0.05^(1/43) = 0.067 (Clopper-Pearson with no success)
    assert 1 - 0.05 ** (1 / 43) <= res["theta_upper95"] < 0.08
    assert res["no_meaningful_gain_on_a_new_day"]
    assert res["upper95_day_any_only_forecast"] == pytest.approx(1 - 0.05 ** (1 / 43))
    assert res["theta_upper95_plugin"] > 0.10  # the plug-in bets are too cautious for 43 days
    rows[5] = ("a/day329", 1, True, False)
    res = analyse(_episodes(rows))
    assert res["days_with_only_forecast"] == 1 and res["theta_hat"] == pytest.approx(1 / 43)
    assert res["theta_upper95"] > 0.10  # a whole day detected by SIT-forecast alone is a lot
    assert res["upper95_day_any_only_forecast"] > 0.10
    assert res["days_forecast_wins"] == 1 and res["days_level_wins"] == 0


def test_the_betting_bound_is_above_the_mean_and_never_below_the_all_zero_minimum():
    assert betting_upper(np.zeros(42)) >= 1 - 0.05 ** (1 / 42)  # no valid bound is lower
    x = np.r_[np.zeros(30), np.full(12, 0.5)]
    assert betting_upper(x) > x.mean()
    assert betting_upper(np.ones(10)) == 1.0
    with pytest.raises(ValueError):
        betting_upper(np.array([0.2, 1.5]))


@pytest.mark.parametrize("bet", ["plugin", 0.95])
@pytest.mark.parametrize("p", [0.05, 0.1, 0.3])
def test_the_betting_bound_covers_the_mean_of_bounded_day_shares(p, bet):
    rng = np.random.default_rng(int(p * 100))
    reps, below = 150, 0
    for _ in range(reps):
        # day shares with mean p: a share of eligible episodes that are discordant, varied by day
        k = rng.integers(1, 12, size=42)
        x = rng.binomial(k, rng.beta(2 * p / (1 - p), 2, size=42)) / k
        below += betting_upper(x, grid=401, bet=bet) < p
    assert below / reps <= 0.05 + 3 * np.sqrt(0.05 * 0.95 / reps)


def test_split_of_day_and_its_bounds():
    assert chutes.split_of_day(282) == "train" and chutes.split_of_day(309) == "train"
    assert chutes.split_of_day(310) == "cal_a" and chutes.split_of_day(317) == "cal_b"
    assert chutes.split_of_day(323) == "cal_b" and chutes.split_of_day(324) == "test"
    assert chutes.split_of_day(366) == "test"
    for bad in (281, 367):
        with pytest.raises(ValueError):
            chutes.split_of_day(bad)


def test_records_place_a_request_where_its_ttft_was_observed(tmp_path, monkeypatch):
    raw = pd.DataFrame({"t_start": [324 * 86400.0 - 1.0, 324 * 86400.0 + 10.0, 324 * 86400.0 + 20.0],
                        "ttft": [2.0, np.nan, -1.0]})  # fmt: skip
    rec = chutes.to_records(raw, "cu-x")
    assert list(rec["status"]) == ["ok", "error", "error"]
    assert rec["t_obs"].iloc[0] == pytest.approx(324 * 86400.0 + 1.0)  # observed on day 324
    assert np.isnan(rec["latency_s"].iloc[1])


def test_stratum_runs_build_one_run_per_day_from_the_extract(tmp_path, monkeypatch):
    monkeypatch.setattr(chutes, "EXTRACT", tmp_path)
    rng = np.random.default_rng(0)
    for d in (322, 324):
        t = d * 86400.0 + np.sort(rng.uniform(0, 86400.0, 30_000))
        (tmp_path / "cu-x").mkdir(exist_ok=True)
        pd.DataFrame(
            {"t_start": t, "ttft": rng.exponential(1.0, t.size).astype(np.float32)}
        ).to_parquet(tmp_path / "cu-x" / f"day{d:03d}-s40.parquet", index=False)
    runs = chutes.stratum_runs("cu-x", range(320, 326), width=300.0)
    assert [r.run_id for r in runs] == ["cu-x/day322", "cu-x/day324"]
    assert [r.split for r in runs] == ["cal_b", "test"]
    assert all(len(r.series) == 288 for r in runs)
