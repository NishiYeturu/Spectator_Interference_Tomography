"""Tests of the post-hoc harness-activity marking (experiments/harness_sensitivity.py)."""

import json
from pathlib import Path

import numpy as np
import pandas as pd

from experiments.data import TESTBED_WARMUP_S, WIDTH_S, load_campaign
from experiments.evaluate import slo_rule
from experiments.harness_sensitivity import (
    DEFERRED,
    drained_at,
    overlap_mask,
    parse_log,
    train_check,
)


def test_parse_log_pairs_and_dangling_start(tmp_path: Path) -> None:
    log = tmp_path / "harness_activity.log"
    log.write_text(
        "--- gap after chunk 1 begins 5.0\n"
        "start 10.0 pytest\nend 12.5 rc=0\n"
        "start 20.0 (approximate) mypy, not wrapped\nend 30.0 rc=0\n"
        "start 40.0 make tmlr\nstart 50.0 pytest\nend 51.0 rc=0\n"
        "start 60.0 left running\n"
    )
    assert parse_log(log) == [
        (10.0, 12.5),
        (20.0, 30.0),
        (40.0, 50.0),
        (50.0, 51.0),
        (60.0, 3660.0),
    ]


def test_overlap_mask_margin_only() -> None:
    t_load = 1000.0
    t0 = t_load + TESTBED_WARMUP_S
    # One interval inside window 2; with a 20 s margin it reaches into window 4.
    a = t0 + 2 * WIDTH_S + 1.0
    m = overlap_mask(t_load, 10, [(a, a + 5.0)], margin=20.0)
    assert m.tolist() == [False, False, True, True, False, False, False, False, False, False]
    m = overlap_mask(t_load, 10, [(a, a + 5.0)], margin=35.0)
    assert m[2:5].all() and not m[5:].any() and not m[:2].any()


def test_overlap_mask_extends_until_queue_drains() -> None:
    t_load = 0.0
    t0 = t_load + TESTBED_WARMUP_S
    a, b = t0 + 10.0, t0 + 20.0
    t = np.arange(0.0, t0 + 300.0, 1.0)
    deferred = np.where((t >= a) & (t < t0 + 100.0), 50.0, 0.0)  # backlog drains at t0 + 100
    sysmon = pd.DataFrame({"t": t, DEFERRED: deferred})
    assert drained_at(sysmon, b) == t0 + 100.0
    assert drained_at(None, b) == b
    m = overlap_mask(t_load, 12, [(a, b)], margin=10.0, sysmon=sysmon)
    # Windows 0..6 cover [t0, t0 + 105): all overlap [a, t0 + 100).
    assert m[:7].all() and not m[7:].any()
    # Without the server gauge only the margin applies.
    m2 = overlap_mask(t_load, 12, [(a, b)], margin=10.0, sysmon=None)
    assert m2[:2].all() and not m2[2:].any()


def test_overlap_mask_ignores_intervals_outside_the_run() -> None:
    t_load = 10_000.0
    t = np.arange(0.0, t_load + 400.0, 1.0)
    never = pd.DataFrame({"t": t, DEFERRED: np.full(len(t), 9.0)})  # queue never drains
    ivs = [(0.0, 100.0), (1e9, 1e9 + 1.0)]
    # Without the skip, the queue that never drains would mark every window.
    assert not overlap_mask(t_load, 5, ivs, margin=60.0, sysmon=never).any()
    # An interval that ended before the run started only reaches as far as its margin.
    a, b = t_load - 50.0, t_load - 10.0
    # b + margin = t0 + 20 s: windows [t0, t0 + 15) and [t0 + 15, t0 + 30) are reached.
    m = overlap_mask(t_load, 5, [(a, b)], margin=TESTBED_WARMUP_S + 30.0, sysmon=never)
    assert m.tolist() == [True, True, False, False, False]


def test_drained_at_ignores_missing_readings() -> None:
    t = np.arange(0.0, 10.0, 1.0)
    empty = pd.DataFrame({"t": t, DEFERRED: [np.nan] * 10})
    assert drained_at(empty, 3.0) == 3.0  # nothing known after t
    gauge = [np.nan, 5.0, np.nan, 4.0, np.nan, np.nan, 0.0, np.nan, 2.0, np.nan]
    assert drained_at(pd.DataFrame({"t": t, DEFERRED: gauge}), 2.0) == 6.0
    never = [np.nan, 5.0, np.nan, 4.0, 3.0, np.nan, 2.0, 1.0, np.nan, np.nan]
    assert drained_at(pd.DataFrame({"t": t, DEFERRED: never}), 2.0) == 7.0  # last reading


def _write_run(root: Path, rid: str, t_load: float, seed: int) -> None:
    rng = np.random.default_rng(seed)
    d = root / rid
    d.mkdir(parents=True)
    dur = TESTBED_WARMUP_S + 40 * WIDTH_S
    t_send = np.sort(rng.uniform(t_load, t_load + dur, 2400))
    ttft = rng.lognormal(-1.0, 0.6, len(t_send))
    ttft[(t_send > t_load + 300) & (t_send < t_load + 360)] *= 30  # one slow stretch
    pd.DataFrame(
        {
            "rid": np.arange(len(t_send)),
            "t_sched": t_send,
            "t_send": t_send,
            "t_first": t_send + ttft,
            "t_done": t_send + ttft + 0.1,
            "n_in": 8,
            "n_out_req": 4,
            "n_out": 4,
            "status": "ok",
            "prompt_ms": "",
            "predicted_ms": "",
        }
    ).to_csv(d / "requests.csv", index=False)
    (d / "manifest.json").write_text(
        json.dumps({"run_id": rid, "t_load_start": t_load, "duration_s": dur, "trace": "conv"})
    )


def test_train_check_matches_the_slo_rule(tmp_path: Path) -> None:
    runs = [("r1", "train", 1000.0), ("r2", "train", 5000.0), ("r3", "test", 9000.0)]
    for i, (rid, _, t_load) in enumerate(runs):
        _write_run(tmp_path, rid, t_load, i)
    (tmp_path / "campaign.json").write_text(
        json.dumps({"runs": [{"run_id": r, "split": s} for r, s, _ in runs]})
    )
    (tmp_path / "r3" / "manifest.json").write_text("not json")  # TEST runs are never read
    expected = slo_rule(load_campaign(tmp_path, splits={"train"}))
    none = train_check([], 60.0, root=tmp_path)
    assert list(none["run_id"]) == ["r1", "r2"]
    assert (none["marked"] == 0).all()
    assert none["slo_all_s"].iloc[0] == expected
    assert none["slo_unmarked_s"].iloc[0] == expected
    assert none["slo_unmarked_outside_s"].iloc[0] == expected
    t0 = 1000.0 + TESTBED_WARMUP_S
    some = train_check([(t0 + 100.0, t0 + 200.0)], 30.0, root=tmp_path)
    assert some.set_index("run_id").loc["r1", "marked"] > 0
    assert some.set_index("run_id").loc["r2", "marked"] == 0
    # No injected episodes are logged, so both variants remove the same windows.
    assert some["slo_unmarked_s"].iloc[0] == some["slo_unmarked_outside_s"].iloc[0]
