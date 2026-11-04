"""The table generator on a tiny labeled-synthetic results folder (same schema as run_eval)."""

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from experiments.data import WIDTH_S, Run
from experiments.evaluate import Splits, evaluate, slo_rule
from experiments.make_tables import Numbers, _harness, build, h1_bound, pooled
from experiments.registry import BY_NAME
from experiments.run_eval import save
from sit.synthetic import SyntheticConfig, simulate
from sit.windows import windows_from_requests


def _run(seed: int, split: str) -> Run:
    cfg = SyntheticConfig(duration_s=900.0, warmup_s=120.0, rate=6.0, episodes_per_hour=12.0)
    r = simulate(cfg, seed)
    s = windows_from_requests(
        r.t_complete, r.latency, WIDTH_S, t0=120.0, t1=900.0, run_id=f"syn-{seed}"
    )
    eps = [
        {"start": e.start_s - 120.0, "end": e.end_s - 120.0, "kind": "synthetic"}
        for e in r.episodes
    ]
    return Run(f"syn-{seed}", split, "conv", s, eps, extra={"n_requests": len(r.latency)})


@pytest.fixture(scope="module")
def results(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("results")
    layout = [("train", range(3)), ("cal_a", [10]), ("cal_b", [11]), ("test", range(20, 23))]
    runs = [_run(seed, split) for split, seeds in layout for seed in seeds]
    sp = Splits.from_runs(runs, {k: k for k, _ in layout})
    slo = slo_rule(sp.train, q=0.75)
    methods = [BY_NAME[m] for m in ("sit-forecast", "sit-level", "static")]
    res = evaluate(
        methods, sp, slo, (0.05, 0.1), ("native", "split", "track", "track-chain"), "testbed-conv"
    )
    meta = {
        "slo_conv_s": slo,
        "chosen": res.chosen,
        "splits": {
            k: [r.run_id for r in getattr(sp, k)] for k in ("train", "cal_a", "cal_b", "test")
        },
        "run_summary": [
            {
                "run_id": r.run_id,
                "split": r.split,
                "workload": r.workload,
                "windows": len(r.series),
                "requests": r.extra["n_requests"],
                "timeouts": 0,
                "errors": 0,
                "injected_episodes": len(r.episodes),
            }
            for r in runs
        ],
    }
    save(res, root / "testbed", meta)
    return root


def test_build_writes_tables_and_numbers(results: Path, tmp_path: Path) -> None:
    gen = tmp_path / "gen"
    nums = build(results, gen)
    for name in (
        "tab_main.tex",
        "tab_rules_fa.tex",
        "tab_h1.tex",
        "tab_runs.tex",
        "tab_summary.tex",
        "tab_first_episode.tex",
        "numbers.tex",
    ):
        assert (gen / name).exists(), name
    text = (gen / "numbers.tex").read_text()
    assert r"\newcommand{\TBConvSITForecastTrackRecall}" in text
    assert r"\newcommand{\TBNumRuns}{8}" in text
    assert r"\newcommand{\TBConvTrackFAMin}" in text and r"\TBConvChainMaxDevAll}" in text
    assert not [(n, v) for n, v, _ in nums.rows if "nan" in v.lower()]  # no literal NaN
    summary = (gen / "tab_summary.tex").read_text()
    assert r"\textbf{" in summary and "Testbed TEST" in summary
    names = [n for n, _, _ in nums.rows]
    assert len(names) == len(set(names))
    assert (results / "summary" / "numbers.csv").exists()


def test_pooled_matches_raw_sums(results: Path) -> None:
    runs = pd.read_csv(results / "testbed" / "runs.csv")
    ep = pd.read_csv(results / "testbed" / "episodes.csv")
    pool = pooled(runs, ep)
    sub = runs[
        (runs["method"] == "sit-forecast")
        & (runs["rule"] == "track")
        & np.isclose(runs["alpha"], 0.05)
    ]
    row = pool[
        (pool["method"] == "sit-forecast")
        & (pool["rule"] == "track")
        & np.isclose(pool["alpha"], 0.05)
    ].iloc[0]
    assert row["fa_rate"] == pytest.approx(sub["fa_count"].sum() / sub["n_normal"].sum())
    if sub["n_eligible"].sum():
        assert row["recall"] == pytest.approx(sub["early_detected"].sum() / sub["n_eligible"].sum())
        assert row["recall_lo"] <= row["recall"] <= row["recall_hi"]
    assert row["fa_lo"] <= row["fa_rate"] <= row["fa_hi"]


def test_theorem3_holds_in_every_tracking_cell(results: Path) -> None:
    # The bound is deterministic: it must hold on any data, synthetic or real.
    h1 = h1_bound(pd.read_csv(results / "testbed" / "runs.csv"))
    assert len(h1) > 0
    assert h1["holds"].all()
    assert set(h1["unit"][h1["rule"] == "track-chain"]) == {"chain"}


def test_numbers_rejects_bad_or_duplicate_macros() -> None:
    n = Numbers()
    n.add("Fine", "1", "x")
    with pytest.raises(ValueError):
        n.add("Fine", "2", "x")
    with pytest.raises(ValueError):
        n.add("Bad1", "1", "x")


def test_figures_render_from_results(results: Path, tmp_path: Path) -> None:
    from experiments.make_figures import build as build_figures
    from experiments.make_tables import build as build_tables

    build_tables(results, tmp_path / "gen")
    made = build_figures(results, tmp_path / "figs")
    for name in ("fig_tradeoff", "fig_calibration", "fig_rolling_fa"):
        assert name in made
        assert (tmp_path / "figs" / f"{name}.pdf").stat().st_size > 1000


def test_auroc_matches_definition(results: Path, tmp_path: Path) -> None:
    from experiments.make_tables import _auc

    assert _auc(np.array([2.0, 3.0]), np.array([0.0, 1.0])) == 1.0
    assert _auc(np.array([0.0]), np.array([1.0])) == 0.0
    assert _auc(np.array([1.0, 1.0]), np.array([1.0])) == 0.5
    rng = np.random.default_rng(0)
    pos, neg = rng.normal(1, 1, 300), rng.normal(0, 1, 400)
    brute = np.mean([(p > n) + 0.5 * (p == n) for p in pos for n in neg])
    assert _auc(pos, neg) == pytest.approx(brute)
    build(results, tmp_path / "gen")
    au = pd.read_csv(results / "summary" / "auroc.csv")
    assert set(au["method"]) >= {"sit-forecast", "sit-level"}
    assert ((au["auroc_lo"] <= au["auroc"]) & (au["auroc"] <= au["auroc_hi"])).all()


def test_harness_train_macros(tmp_path: Path) -> None:
    (tmp_path / "testbed").mkdir()
    pd.DataFrame(
        {
            "run_id": ["a", "b", "c"],
            "windows": [70, 70, 70],
            "marked": [32, 16, 0],
            "marked_in_injected": [20, 0, 0],
            "slo_all_s": [13.49, 13.49, 13.49],
            "slo_unmarked_s": [5.697, 5.697, 5.697],
            "slo_unmarked_outside_s": [9.1, 9.1, 9.1],
        }
    ).to_csv(tmp_path / "testbed" / "harness_train.csv", index=False)
    nums = Numbers()
    _harness(tmp_path, tmp_path, nums)
    got = {n: v for n, v, _ in nums.rows}
    assert got == {
        "HarnessTrainMarked": "48",
        "HarnessTrainWindows": "210",
        "HarnessTrainRunsMarked": "2",
        "HarnessTrainRuns": "3",
        "TBSLOHarnessFree": "5.70",
        "TBSLOHarnessFreeOutside": "9.10",
        "HarnessTrainMarkedInjected": "20",
    }


def test_event_study_figure_and_macros(tmp_path: Path) -> None:
    from experiments.make_figures import fig_event_study, style
    from experiments.make_tables import _event_study

    rows = []
    for run in ("a", "b"):
        for k in range(-8, 3):
            rows.append(
                {
                    "run_id": run,
                    "onset": 20,
                    "k": k,
                    "q50": 0.1 * k,
                    "q75": 0.1 * k,
                    "q90": 0.2 * k,
                    "q95": 0.3 * k,
                    "spread": 0.2 * k,
                    "floored": False,
                }
            )
    df = pd.DataFrame(rows)
    (tmp_path / "testbed").mkdir()
    df.to_csv(tmp_path / "testbed" / "event_study.csv", index=False)
    df.to_csv(tmp_path / "testbed" / "injection_study.csv", index=False)  # second row
    style()
    assert fig_event_study(tmp_path, tmp_path)
    assert (tmp_path / "fig_event_study.pdf").stat().st_size > 1000
    from experiments.event_study import summarize

    (tmp_path / "summary").mkdir()
    summarize(df, "testbed-pooled").to_csv(tmp_path / "summary" / "event_study.csv", index=False)
    nums = Numbers()
    _event_study(tmp_path, nums)
    got = {n: v for n, v, _ in nums.rows}
    assert got["TBPoolEvEpisodes"] == "2"
    assert got["TBPoolEvPRatioMOne"] == f"{np.exp(-0.3):.2f}"
    assert got["TBPoolEvSpreadFasterNMOne"] == "2/2"  # -0.2 > -0.3 in both episodes


def test_slo_sensitivity_with_harness_free_column(results: Path, tmp_path: Path) -> None:
    import json
    import shutil

    from experiments.make_tables import _slo_sensitivity

    root = tmp_path / "res"
    (root / "summary").mkdir(parents=True)
    variants = {
        "testbed": {},
        "testbed-slo80": {"slo_quantile": 0.8},
        "testbed-harnessfree": {"slo_source": "harness_train.csv slo_unmarked_s"},
    }
    for name, extra in variants.items():
        shutil.copytree(results / "testbed", root / name)
        meta = json.loads((root / name / "meta.json").read_text())
        (root / name / "meta.json").write_text(json.dumps({**meta, **extra}))
    nums = Numbers()
    _slo_sensitivity(root, tmp_path, nums)
    df = pd.read_csv(root / "summary" / "slo_sensitivity.csv")
    assert list(dict.fromkeys(df["setting"])) == ["q0.9", "q0.8", "harness-free"]
    tex = (tmp_path / "tab_slo_sensitivity.tex").read_text()
    # Columns in table order (0.8, primary, harness-free), the post-hoc one marked.
    head = tex[tex.index(r"\toprule") :]  # the caption also says "(primary)"
    assert (
        head.index("$q = 0.8$") < head.index("(primary)") < head.index("harness-free$^\\ddagger$")
    )
    assert "deviation D7" in tex and "Eligible episodes, TEST" in tex
    # Both tracker variants get a panel, each with its H2 row.
    assert head.index("restarted at each run") < head.index("carried across runs")
    assert head.count("H2 McNemar $p$") == 2 and "Eligible episodes, CAL-A" in head
    got = {n: v for n, v, _ in nums.rows}
    # The copies hold the same results, so every setting reports the same numbers.
    for word in ("Eighty", "Ninety", "HarnessFree"):
        assert got[f"TBSLO{word}Eligible"] == got["TBSLONinetyEligible"]
        assert got[f"TBSLO{word}SITForecastRecall"] == got["TBSLONinetySITForecastRecall"]
        assert got[f"TBSLO{word}StaticChainRecall"] == got["TBSLONinetyStaticChainRecall"]
        assert f"TBSLO{word}TrackVsSITLevelP" in got
        assert f"TBSLO{word}ChainVsSITLevelOnlyRef" in got
        assert f"TBSLO{word}CalAEligible" in got
    assert int(got["TBSLOStaticMaxGapTrack"]) >= 0 and int(got["TBSLOStaticMaxGapChain"]) >= 0
    h2 = df[(df["setting"] == "q0.9") & (df["method"] == "H2") & (df["rule"] == "track")]
    assert got["TBSLONinetyTrackVsSITLevelOnlyRef"] == str(int(h2["h2_only_ref"].iloc[0]))


def test_harness_free_slo_reads_one_value(tmp_path: Path) -> None:
    from experiments.run_eval import harness_free_slo

    p = tmp_path / "harness_train.csv"
    pd.DataFrame({"run_id": ["a", "b"], "slo_unmarked_s": [5.697, 5.697]}).to_csv(p, index=False)
    assert harness_free_slo(p) == pytest.approx(5.697)
    pd.DataFrame({"run_id": ["a", "b"], "slo_unmarked_s": [5.0, 6.0]}).to_csv(p, index=False)
    with pytest.raises(ValueError, match="one slo_unmarked_s"):
        harness_free_slo(p)
    with pytest.raises(SystemExit):
        harness_free_slo(tmp_path / "missing.csv")


def test_injection_study_macros(tmp_path: Path) -> None:
    from experiments.make_tables import _injection_study

    (tmp_path / "summary").mkdir()
    pd.DataFrame(
        [
            {
                "dataset": "rcaeval-ob",
                "injections": 28,
                "spread_first": 4,
                "p95_first": 9,
                "same_window": 10,
                "neither": 5,
                "sign_test_p": 0.2668,
                "median_first_q95": 1.0,
                "median_first_spread": 2.0,
            }
        ]
    ).to_csv(tmp_path / "summary" / "injection_first.csv", index=False)
    nums = Numbers()
    _injection_study(tmp_path, nums)
    got = {n: v for n, v, _ in nums.rows}
    assert got["RCOBInjN"] == "28" and got["RCOBInjSpreadFirst"] == "4"
    assert got["RCOBInjPFirst"] == "9" and got["RCOBInjSame"] == "10"
    assert got["RCOBInjNeither"] == "5" and got["RCOBInjSignP"] == "0.267"
    assert got["RCOBInjPMedK"] == "1.0" and got["RCOBInjSpreadMedK"] == "2.0"


def test_injection_measure_macros() -> None:
    from experiments.make_tables import _injection_measure_macros

    rows = []
    for i in range(3):
        rows.append(
            {
                "dataset": "rcaeval-tt",
                "method": "static",
                "rule": "track",
                "alpha": 0.05,
                "run_id": f"c{i}",
                "alarm_after": i < 2,
                "delay_s": 15.0 * (i + 1) if i < 2 else None,
                "pre_alarm_rate": 0.1 * i,
            }
        )
    nums = Numbers()
    _injection_measure_macros(nums, pd.DataFrame(rows))
    got = {n: v for n, v, _ in nums.rows}
    assert got == {
        "RCTTStaticInjAlarmed": "2/3",
        "RCTTStaticInjDelay": "22",
        "RCTTStaticInjPreRate": "10.0",
    }


def _paired_row(other: str, only_a: int, only_b: int) -> dict[str, object]:
    return {
        "other": other,
        "mcnemar_only_a": only_a,
        "mcnemar_only_b": only_b,
        "recall_diff": (only_a - only_b) / 6,
        "diff_lo": -0.1,
        "diff_hi": 0.2,
        "mcnemar_p": 1.0,
        "mcnemar_p_holm": 1.0,
        "lead_median_diff_s": 0.0,
        "lead_n_both": 6,
    }


def test_paired_table_prints_no_difference_without_discordant_episodes() -> None:
    from experiments.make_tables import table_paired

    df = pd.DataFrame([_paired_row("sit-level", 0, 0), _paired_row("static", 1, 0)])
    tex = table_paired(df, "tab:x", "caption")
    level = next(line for line in tex.splitlines() if line.startswith("SIT-level"))
    static = next(line for line in tex.splitlines() if line.startswith("Static"))
    assert " & -- & " in level and "[" not in level  # no degenerate "+0.0 [+0.0, +0.0]"
    assert "+16.7 [-10.0, +20.0]" in static


def test_selection_ties_and_lead_order() -> None:
    from experiments.make_tables import lead_order, selection_ties

    sel = pd.DataFrame(
        {
            "dataset": ["d"] * 4,
            "method": ["a", "a", "b", "b"],
            "recall": [0.0, 0.0, 0.0, 0.0],
            "eligible": [0, 0, 0, 0],
            "lead_median": [0.0, 0.0, 0.0, 0.0],
            "fa": [5, 5, 5, 1],  # b's second configuration raises fewer false alarms
        }
    )
    assert selection_ties(sel, "d") == (0, 1, 2)
    ep = pd.DataFrame(
        [
            {
                "dataset": "d",
                "rule": "track",
                "alpha": 0.05,
                "seed": 0,
                "run_id": run,
                "onset": 10,
                "eligible": True,
                "early": True,
                "method": m,
                "lead_s": lead,
            }
            for run, m, lead in (
                ("r1", "sit-forecast", 15.0),
                ("r1", "sit-level", 30.0),
                ("r2", "sit-forecast", 45.0),
                ("r2", "sit-level", 45.0),
            )
        ]
    )
    assert lead_order(ep, "d", "track") == (0, 1, 1)
    assert lead_order(ep, "d", "track-chain") is None
