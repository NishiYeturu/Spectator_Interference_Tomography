"""Tests of the evaluation harness (experiments/), on tiny synthetic data."""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from experiments.data import WIDTH_S, Run, rcaeval_entry_latency, read_testbed_requests
from experiments.evaluate import (
    Results,
    ScoreCache,
    Splits,
    evaluate,
    fit,
    labels,
    run_test,
    slo_rule,
)
from experiments.registry import ALPHAS, BY_NAME, METHODS, RULES
from experiments.stats import holm, mcnemar_exact, paired_comparisons, wilcoxon_paired
from sit.synthetic import SyntheticConfig, simulate
from sit.windows import windows_from_requests


def test_registry_matches_protocol_budget() -> None:
    names = [m.name for m in METHODS]
    assert len(names) == len(set(names)) == 10
    assert all(1 <= len(m.grid) <= 8 for m in METHODS)
    assert {len(BY_NAME[n].grid) for n in ("sit-forecast", "sit-level", "sit-spread")} == {8}
    assert 0.05 in ALPHAS and "track-chain" in RULES


def _run(seed: int, split: str) -> Run:
    cfg = SyntheticConfig(duration_s=900.0, warmup_s=120.0, rate=6.0, episodes_per_hour=12.0)
    r = simulate(cfg, seed)
    s = windows_from_requests(
        r.t_complete, r.latency, WIDTH_S, t0=120.0, t1=900.0, run_id=f"s{seed}"
    )
    return Run(f"s{seed}", split, "syn", s, [{"start": 0.0, "end": 60.0, "kind": "syn"}])


def test_evaluate_end_to_end_and_label_independence() -> None:
    runs = (
        [_run(i, "train") for i in range(3)]
        + [_run(10, "cal_a"), _run(11, "cal_b")]
        + [_run(20 + i, "test") for i in range(3)]
    )
    sp = Splits.from_runs(runs, {k: k for k in ("train", "cal_a", "cal_b", "test")})
    slo = slo_rule(sp.train, q=0.75)
    methods = [BY_NAME["sit-forecast"], BY_NAME["static"]]
    res = evaluate(methods, sp, slo, (0.05,), ("native", "split", "track", "track-chain"), "t")
    fr = res.frames()
    assert set(fr["runs"]["method"]) == {"sit-forecast", "static"}
    assert len(fr["selection"]) == 9
    # Episodes (ground truth) are identical whatever the detector.
    ep = fr["episodes"]
    assert len(ep) > 0
    sets = {
        m: set(map(tuple, ep[ep["method"] == m][["run_id", "onset", "end"]].values))
        for m in ("sit-forecast", "static")
    }
    assert sets["sit-forecast"] == sets["static"]
    for r in sp.test:
        lab = labels(r.series, slo)
        assert len(lab.classes) == len(r.series)


def test_a_truth_series_scores_the_decisions_and_does_not_steer_them() -> None:
    """The labels-only variant (final review 07): a run's ``label_series`` changes the episodes
    and window classes that score the TEST decisions, and nothing the detectors do."""
    runs = (
        [_run(i, "train") for i in range(3)]
        + [_run(10, "cal_a"), _run(11, "cal_b")]
        + [_run(20 + i, "test") for i in range(3)]
    )
    sp = Splits.from_runs(runs, {k: k for k in ("train", "cal_a", "cal_b", "test")})
    slo = slo_rule(sp.train, q=0.75)
    methods = [BY_NAME["sit-forecast"], BY_NAME["static"]]
    rules = ("split", "track", "track-chain")
    plain = evaluate(methods, sp, slo, (0.05,), rules, "t").frames()
    # the truth: the same requests, three times slower after 500 s, on the same window grid
    cfg = SyntheticConfig(duration_s=900.0, warmup_s=120.0, rate=6.0, episodes_per_hour=12.0)
    truths = {}
    for i, r in enumerate(sp.test):
        sim = simulate(cfg, 20 + i)
        lat = np.where(sim.t_complete > 500.0, sim.latency * 3.0, sim.latency)
        truths[r.run_id] = windows_from_requests(
            sim.t_complete, lat, WIDTH_S, t0=120.0, t1=900.0, run_id=r.run_id
        )
    assert any(
        labels(truths[r.run_id], slo).episodes != labels(r.series, slo).episodes for r in sp.test
    )
    for r in sp.test:
        assert len(truths[r.run_id]) == len(r.series)
        r.label_series = truths[r.run_id]
    swapped = evaluate(methods, sp, slo, (0.05,), rules, "t").frames()
    cols = ["method", "rule", "run_id", "index", "score", "threshold", "alarm"]
    pd.testing.assert_frame_equal(plain["windows"][cols], swapped["windows"][cols])
    win = swapped["windows"]
    for r in sp.test:
        lab = labels(truths[r.run_id], slo)
        mine = win[
            (win["run_id"] == r.run_id) & (win["method"] == "static") & (win["rule"] == "split")
        ]
        assert list(mine["class"]) == [int(c) for c in lab.classes]
        np.testing.assert_array_equal(mine["n_truth"], truths[r.run_id].n)
        ep = swapped["episodes"]
        got = ep[(ep["run_id"] == r.run_id) & (ep["method"] == "static") & (ep["rule"] == "split")]
        assert list(got["onset"]) == [e.onset for e in lab.episodes]
    assert "p95_truth" not in plain["windows"]


def test_score_cache_gives_identical_results() -> None:
    """Replaying cached scores must reproduce re-scoring exactly, for every method and rule."""
    runs = (
        [_run(i, "train") for i in range(3)]
        + [_run(10, "cal_a"), _run(11, "cal_b")]
        + [_run(20 + i, "test") for i in range(2)]
    )
    sp = Splits.from_runs(runs, {k: k for k in ("train", "cal_a", "cal_b", "test")})
    slo = slo_rule(sp.train, q=0.75)
    for method in METHODS:
        model = fit(method, method.grid[0], sp.train, slo, seed=0)
        cache = ScoreCache(model)
        for rule in RULES:
            a, b = Results(), Results()
            run_test(method, model, rule, 0.05, sp, slo, a, 0, True, "t", cache=cache)
            run_test(method, model, rule, 0.05, sp, slo, b, 0, True, "t")
            fa, fb = a.frames(), b.frames()
            for name in ("runs", "episodes", "windows"):
                pd.testing.assert_frame_equal(fa[name], fb[name], check_exact=True)
            assert len(fa["windows"]) == sum(len(r.series) for r in sp.test)
        # The cache was used: CAL-B and both TEST runs were scored once each.
        assert len(cache) == 3, method.name
    other = fit(METHODS[0], METHODS[0].grid[0], sp.train, slo, seed=0)
    with pytest.raises(ValueError, match="different model"):
        run_test(METHODS[0], other, "track", 0.05, sp, slo, Results(), 0, False, "t", cache=cache)


def test_score_cache_end_to_end_and_transfer(monkeypatch: pytest.MonkeyPatch) -> None:
    import experiments.run_eval as re_

    subset = [BY_NAME[m] for m in ("sit-forecast", "static", "holt")]
    monkeypatch.setattr(re_, "METHODS", subset)
    runs = (
        [_run(i, "train") for i in range(3)]
        + [_run(10, "cal_a"), _run(11, "cal_b")]
        + [_run(20 + i, "test") for i in range(2)]
    )
    sp = Splits.from_runs(runs, {k: k for k in ("train", "cal_a", "cal_b", "test")})
    slo = slo_rule(sp.train, q=0.75)
    kw = {"alphas": (0.05, 0.1), "rules": RULES, "tag": "t"}
    a = evaluate(subset, sp, slo, cache_scores=True, **kw)  # type: ignore[arg-type]
    b = evaluate(subset, sp, slo, cache_scores=False, **kw)  # type: ignore[arg-type]
    for name in ("runs", "episodes", "windows", "selection"):
        pd.testing.assert_frame_equal(a.frames()[name], b.frames()[name], check_exact=True)
    # Transfer (H4): features re-expressed for another SLO; the cache must follow the retarget.
    shift = Splits(sp.train, sp.cal_a, [_run(30, "shift_cal")], [_run(31 + i, "x") for i in (0, 1)])
    ra, rb = Results(chosen=a.chosen), Results(chosen=a.chosen)
    re_.retest(ra, shift, slo, (0.05,), "s", target_slo=1.3 * slo, cache_scores=True)
    re_.retest(rb, shift, slo, (0.05,), "s", target_slo=1.3 * slo, cache_scores=False)
    for name in ("runs", "episodes", "windows"):
        pd.testing.assert_frame_equal(ra.frames()[name], rb.frames()[name], check_exact=True)
    assert len(ra.runs) > 0


def test_stats_helpers() -> None:
    mc = mcnemar_exact([True] * 8 + [False] * 2, [False] * 8 + [True] * 2)
    assert mc["only_a"] == 8 and mc["only_b"] == 2
    assert mc["p"] == pytest.approx(0.109375)
    assert mcnemar_exact([True, False], [True, False])["p"] == 1.0
    assert holm([0.01, 0.04, 0.03]) == pytest.approx([0.03, 0.06, 0.06])
    assert wilcoxon_paired([], [])["p"] == 1.0
    assert wilcoxon_paired([1.0, 2.0], [1.0, 2.0])["median_diff"] == 0.0
    w = wilcoxon_paired(list(range(1, 11)), [0.0] * 10)
    assert w["p"] < 0.01


def test_paired_comparisons_shape() -> None:
    rows = []
    for run in ("a", "b", "c"):
        for onset in range(5):
            for m, early in (("x", onset % 2 == 0), ("y", onset % 3 == 0)):
                rows.append(
                    {
                        "method": m,
                        "run_id": run,
                        "onset": onset,
                        "eligible": True,
                        "early": early,
                        "lead_s": 15.0 * (onset + 1) if early else 0.0,
                    }
                )
    out = paired_comparisons(pd.DataFrame(rows), "x", ["y"])
    assert len(out) == 1
    assert out.iloc[0]["n_episodes"] == 15
    assert out.iloc[0]["diff_lo"] <= out.iloc[0]["recall_diff"] <= out.iloc[0]["diff_hi"]


def test_testbed_requests_handles_timeouts_and_errors(tmp_path: Path) -> None:
    (tmp_path / "manifest.json").write_text(
        json.dumps({"run_id": "r", "t_load_start": 0.0, "duration_s": 60.0, "trace": "conv"})
    )
    pd.DataFrame(
        {
            "rid": [0, 1, 2, 3],
            "t_sched": [0.0] * 4,
            "t_send": [1.0, 2.0, 3.0, 4.0],
            "t_first": [1.5, np.nan, np.nan, 130.0],
            "t_done": [2.0, 122.0, 3.5, 140.0],
            "n_in": [8] * 4,
            "n_out_req": [4] * 4,
            "n_out": [4, 0, 0, 2],
            "status": ["ok", "timeout", "error_ConnectError", "timeout"],
            "prompt_ms": [""] * 4,
            "predicted_ms": [""] * 4,
        }
    ).to_csv(tmp_path / "requests.csv", index=False)
    obs, man = read_testbed_requests(tmp_path)
    assert man["n_errors"] == 1 and man["n_timeouts"] == 2
    np.testing.assert_allclose(sorted(obs["ttft"]), [0.5, 120.0, 126.0])
    np.testing.assert_allclose(sorted(obs["t_obs"]), [1.5, 122.0, 130.0])


def test_rcaeval_entry_selection() -> None:
    tr = pd.DataFrame(
        {
            "parentSpanID": [None, "abc", None, None, ""],
            "operationName": ["frontend", "frontend", "GET /x", "POST /y", "grpc.Health/Check"],
            "startTime": [1_000_000, 2_000_000, 3_000_000, 4_000_000, 5_000_000],
            "duration": [500_000, 100, 250_000, 100_000, 10],
        }
    )
    ob = rcaeval_entry_latency(tr, "ob")
    assert list(ob["latency"]) == [0.5]
    tt = rcaeval_entry_latency(tr, "tt")
    np.testing.assert_allclose(tt["latency"], [0.25, 0.1])
    with pytest.raises(ValueError):
        rcaeval_entry_latency(tr, "zz")


def test_retest_reuses_selected_configs_on_new_runs() -> None:
    from experiments.run_eval import retest

    runs = (
        [_run(i, "train") for i in range(3)]
        + [_run(10, "cal_a"), _run(11, "cal_b")]
        + [_run(20 + i, "test") for i in range(2)]
    )
    sp = Splits.from_runs(runs, {k: k for k in ("train", "cal_a", "cal_b", "test")})
    slo = slo_rule(sp.train, q=0.75)
    methods = [BY_NAME["sit-forecast"]]
    res = evaluate(methods, sp, slo, (0.05,), ("track", "track-chain"), "testbed-conv")
    rep = [_run(30 + i, "replication") for i in range(2)]
    n_before = len(res.runs)
    import experiments.run_eval as re_mod

    saved = re_mod.METHODS
    re_mod.METHODS = methods
    try:
        retest(res, Splits(sp.train, sp.cal_a, sp.cal_b, rep), slo, (0.05,), "testbed-replication")
    finally:
        re_mod.METHODS = saved
    new = pd.DataFrame(res.runs[n_before:])
    assert set(new["dataset"]) == {"testbed-replication"}
    assert set(new["run_id"]) == {r.run_id for r in rep}
    # The same selected configuration and calibration data give the same starting threshold.
    first = pd.DataFrame(res.runs[:n_before])
    tau0 = first[(first["rule"] == "track")]["tau_start"].iloc[0]
    assert new[(new["rule"] == "track")]["tau_start"].iloc[0] == pytest.approx(tau0)


def test_exclusion_rule() -> None:
    from experiments.data import exclusion_reason

    s = _run(1, "test").series
    ok = Run("a", "test", "conv", s, extra={"n_requests": 1000, "n_errors": 50})
    bad = Run("b", "test", "conv", s, extra={"n_requests": 1000, "n_errors": 51})
    crash = Run(
        "c",
        "test",
        "conv",
        s,
        extra={"n_requests": 1000, "n_errors": 0, "server_exited_early": True},
    )
    assert exclusion_reason(ok) is None
    assert "errors" in (exclusion_reason(bad) or "")
    assert "server exited" in (exclusion_reason(crash) or "")


def test_native_threshold_override_is_used() -> None:
    from experiments.evaluate import make_calibrator

    runs = [_run(i, "train") for i in range(2)] + [_run(10, "cal_a"), _run(11, "cal_b")]
    sp = Splits.from_runs(runs, {k: k for k in ("train", "cal_a", "cal_b", "test")})
    slo = slo_rule(sp.train, q=0.75)
    method = BY_NAME["sit-spread"]
    from experiments.evaluate import fit

    model = fit(method, method.grid[0], sp.train, slo)
    cal = make_calibrator("native", 0.05, method, model, sp, slo, native_tau=1.234)
    assert cal.threshold == pytest.approx(1.234)


def _designed_series() -> Run:
    """20 windows with known quantiles: 21 evenly spaced latencies per window."""
    base = np.linspace(1.0, 2.0, 21)  # quantile p is 1 + p (linear interpolation)
    plan = {5: ("few", None), 6: ("breach", None), 10: ("widen", None), 11: ("breach", None)}
    plan[12] = ("breach", None)
    plan[4] = ("flat", None)
    t, lat = [], []
    for i in range(20):
        kind = plan.get(i, ("normal", None))[0]
        vals = {
            "normal": base,
            "few": base[:10],  # undetermined (fewer than 20 requests)
            "breach": 2.0 * base,  # p95 3.9 > T = 3
            "widen": np.linspace(1.0, 3.0, 21),  # p95 2.9 (no breach), spread doubled
            "flat": np.full(21, 1.0),  # zero spread
        }[kind]
        t += list(i * WIDTH_S + np.linspace(0.5, 14.5, len(vals)))
        lat += list(vals)
    s = windows_from_requests(np.array(t), np.array(lat), WIDTH_S, t0=0.0, t1=300.0, run_id="d")
    return Run("d", "test", "syn", s)


def test_event_study_profiles_and_summary() -> None:
    import math

    from experiments.event_study import SPREAD_FLOOR, episode_profiles, summarize

    df = episode_profiles([_designed_series()], slo=3.0, before=8, after=2)
    # Episode at onset 6 is ineligible (window 5 is undetermined); only onset 11 remains.
    assert set(df["onset"]) == {11}
    row = df.set_index("k")
    assert sorted(row.index) == list(range(-8, 3))
    # Baseline = normal windows (0, 13, 14, 15): p95 1.95, spread 1.9 - 1.75 = 0.15.
    assert row.loc[-8, "q95"] == pytest.approx(0.0, abs=1e-9)
    assert math.isnan(row.loc[-6, "q95"])  # undetermined window
    assert math.isnan(row.loc[-5, "q95"]) and math.isnan(row.loc[-5, "spread"])  # earlier breach
    assert bool(row.loc[-7, "floored"])  # zero spread is floored, not dropped
    assert row.loc[-7, "spread"] == pytest.approx(math.log(SPREAD_FLOOR))
    assert row.loc[-1, "q95"] == pytest.approx(math.log(2.9 / 1.95))
    assert row.loc[-1, "spread"] == pytest.approx(math.log(0.3 / 0.15))
    assert row.loc[1, "q95"] == pytest.approx(math.log(3.9 / 1.95))
    assert row.loc[2, "q95"] == pytest.approx(0.0, abs=1e-9)
    s = summarize(df, "x").set_index("k")
    assert (s["episodes"] == 1).all()
    assert s.loc[-1, "spread_gt_p95"] == 1 and s.loc[-1, "n_both"] == 1
    assert s.loc[-7, "spread_gt_p95"] == 0 and s.loc[-7, "floored"] == 1
    assert s.loc[-6, "n_both"] == 0


def _injection_series() -> Run:
    """20 windows: normal, except window 9 (spread widened, p95 unchanged) and 10 (breach)."""
    base = np.linspace(1.0, 2.0, 21)  # p75 1.75, p90 1.9, p95 1.95
    mid = np.concatenate([1.0 + np.arange(18) / 40.0, base[18:]])  # p75 1.375, same p90/p95
    t, lat = [], []
    for i in range(20):
        vals = {9: mid, 10: 2.0 * base}.get(i, base)
        t += list(i * WIDTH_S + np.linspace(0.5, 14.5, len(vals)))
        lat += list(vals)
    s = windows_from_requests(np.array(t), np.array(lat), WIDTH_S, t0=0.0, t1=300.0, run_id="i")
    eps = [
        {"start": 8 * WIDTH_S + 5.0, "end": 10 * WIDTH_S},  # clean approach; spread first
        {"start": 11 * WIDTH_S, "end": 12 * WIDTH_S},  # approach includes the breach: skipped
        {"start": 16 * WIDTH_S, "end": 18 * WIDTH_S},  # nothing becomes unusual
    ]
    return Run("i", "test", "syn", s, eps)


def test_injection_aligned_first_crossings() -> None:
    import math

    from experiments.event_study import first_summary, injection_profiles

    prof, first = injection_profiles([_injection_series()], slo=3.0)
    assert list(first["onset"]) == [8, 16]
    f = first.set_index("onset")
    # Window 9 (k = 1): spread 1.9 - 1.375 = 0.525 > its normal 95th percentile 0.15, p95 not
    # above 1.95; window 10 (k = 2): p95 3.9.
    assert f.loc[8, "first_spread"] == 1 and f.loc[8, "first_q95"] == 2
    assert math.isnan(f.loc[16, "first_spread"]) and math.isnan(f.loc[16, "first_q95"])
    row = prof[prof["onset"] == 8].set_index("k")
    assert sorted(row.index) == list(range(-4, 9))
    assert row.loc[1, "q95"] == pytest.approx(0.0, abs=1e-9)
    assert row.loc[1, "spread"] == pytest.approx(math.log(0.525 / 0.15))
    assert row.loc[2, "q95"] == pytest.approx(math.log(3.9 / 1.95))
    assert prof[prof["onset"] == 16]["k"].max() == 3  # the series ends at window 19
    s = first_summary(first, "x")
    assert (s["injections"], s["spread_first"], s["p95_first"]) == (2, 1, 0)
    assert (s["same_window"], s["neither"]) == (0, 1)
    assert s["sign_test_p"] == pytest.approx(1.0)
    assert (s["median_first_q95"], s["median_first_spread"]) == (2.0, 1.0)
    # The breach at window 10 is two windows after the first injection and follows no other.
    assert f.loc[8, "breach_k"] == 2 and math.isnan(f.loc[16, "breach_k"])
    assert (s["both"], s["both_spread_first"], s["median_paired_lag"]) == (1, 1, 1.0)
    assert s["spread_first_p95_never"] == 0
    assert (s["breach"], s["breach_spread_first"], s["breach_p95_first"]) == (1, 1, 0)
    assert s["breach_p95_before_onset"] == 1  # the p95 crossed in the onset window itself
    assert (s["breach_p95_lead_min"], s["breach_p95_lead_max"]) == (0.0, 0.0)


def test_forecast_weights_shares() -> None:
    from experiments.forecast_weights import weights

    train = [_run(i, "train") for i in range(3)]
    cfg = {"ridge": 1.0, "ewma": 0.3}
    df = pd.DataFrame(weights(train, cfg, "x", expected_slo=slo_rule(train)))
    # The coefficients are exactly those of the evaluation's fit (same runs, SLO and config).
    ref = fit(BY_NAME["sit-forecast"], cfg, train, slo_rule(train), seed=0)
    assert dict(zip(df["feature"], df["coef"], strict=True)) == ref.coefficients  # type: ignore[attr-defined]
    assert {f.split("_")[0] for f in df["feature"]} == {"level", "spread"}
    share = float(df["spread_share_sq"].iloc[0])
    expected = sum(c * c for f, c in zip(df["feature"], df["coef"], strict=True) if "spread" in f)
    assert share == pytest.approx(expected / float((df["coef"] ** 2).sum()))
    assert 0.0 <= share <= 1.0
    assert -1.0 <= float(df["corr_level_spread"].iloc[0]) <= 1.0
    assert 0 < int(df["fit_rows"].iloc[0]) <= sum(len(r.series) for r in train)
    with pytest.raises(RuntimeError, match="differs"):
        weights(train, cfg, "x", expected_slo=slo_rule(train) * 1.01)
