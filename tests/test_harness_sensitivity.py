"""Tests of the post-hoc harness-activity marking (experiments/harness_sensitivity.py)."""

from pathlib import Path

import numpy as np
import pandas as pd

from experiments.data import TESTBED_WARMUP_S, WIDTH_S
from experiments.harness_sensitivity import DEFERRED, drained_at, overlap_mask, parse_log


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
    m = overlap_mask(10_000.0, 5, [(0.0, 100.0), (1e9, 1e9 + 1.0)], margin=60.0)
    assert not m.any()
