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
                pd.testing.assert_frame_equal(fa[name], fb[name])
            assert len(fa["windows"]) == sum(len(r.series) for r in sp.test)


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
