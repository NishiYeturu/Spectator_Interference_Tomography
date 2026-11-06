"""Causal edges of the streaming path: window boundaries, late and missing telemetry, delayed labels
arriving out of order, and the quantile definition a sketch estimates (audit F08 and the extra
adversarial audit)."""

from __future__ import annotations

import math

import numpy as np
import pytest

from sit.calibrate import DelayedQuantileTracker
from sit.detector import Detector
from sit.labels import WindowClass, breach_indicator, window_classes
from sit.sketch import DDSketch
from sit.windows import StreamingWindower, WindowSummary, windows_from_requests


def test_requests_on_a_window_boundary_belong_to_the_later_window():
    s = windows_from_requests(
        [0.0, 9.999, 10.0, 19.999], [1.0, 2.0, 3.0, 4.0], 10.0, t0=0.0, t1=20.0
    )
    assert list(s.n) == [2, 2]
    assert s.quantile(0.5)[1] == pytest.approx(3.5)
    # A request completing exactly at t1 is outside the series (windows are half-open).
    s2 = windows_from_requests([0.0, 20.0], [1.0, 9.0], 10.0, t0=0.0, t1=20.0)
    assert list(s2.n) == [1, 0]


def test_streaming_windower_never_changes_a_closed_window():
    w = StreamingWindower(10.0, t0=0.0)
    for t in (1.0, 2.0, 3.0):
        w.add(t, 1.0)
    first = w.flush_until(10.0)  # window 0 closes at t = 10
    assert [x.n for x in first] == [3]
    w.add(9.5, 100.0)  # its telemetry arrives late: dropped and counted, never back-filled
    assert w.dropped_late == 1
    w.add(12.0, 2.0)
    later = w.flush_until(30.0)
    assert [x.index for x in later] == [1, 2] and [x.n for x in later] == [1, 0]
    assert math.isnan(later[1].quantile(0.95))  # a silent window is emitted, empty


def test_late_telemetry_biases_counts_down_and_is_visible():
    rng = np.random.default_rng(0)
    w = StreamingWindower(10.0, t0=0.0)
    emitted = []
    events = sorted((t + rng.exponential(2.0), t, 1.0 + t % 3) for t in rng.uniform(0, 100, 500))
    for arrival, t_complete, lat in events:  # telemetry arrives with a random delay
        emitted += w.flush_until(arrival)
        w.add(t_complete, lat)
    emitted += w.flush_until(200.0)
    assert sum(x.n for x in emitted) + w.dropped_late == 500 and w.dropped_late > 0


def test_missing_windows_are_undetermined_and_never_normal():
    p95 = np.array([1.0, np.nan, 1.0, 1.0, 1.0, 1.0, 1.0])
    n = np.array([30, 0, 30, 30, 30, 30, 30])
    b, d = breach_indicator(p95, n, slo=2.0, n_min=20)
    cls = window_classes(b, d, horizon=2)
    assert cls[1] == WindowClass.UNDETERMINED
    assert cls[0] == WindowClass.UNLABELED  # an undetermined window inside its horizon
    assert cls[2] == WindowClass.NORMAL


class _Const:
    """A score stream that returns a fixed score (only the label logic is under test)."""

    name = "const"

    def stream(self):  # type: ignore[no-untyped-def]
        class S:
            def update(self, w):  # type: ignore[no-untyped-def]
                return 0.0

        return S()


def _w(i: int, n: int = 30, p95: float = 1.0) -> WindowSummary:
    return WindowSummary(i, 10.0 * i, n, (0.95,), (p95,), p95)


def _detector() -> Detector:
    tr = DelayedQuantileTracker(0.05)
    tr.fit(np.linspace(0, 1, 200))
    return Detector(_Const(), tr, slo=2.0, n_min=20, horizon=2)  # type: ignore[arg-type]


def test_missing_telemetry_never_updates_the_threshold_as_normal():
    det = _detector()
    for i, (n, p) in enumerate([(30, 1.0), (0, math.nan), (30, 1.0), (30, 1.0), (30, 1.0)]):
        det.update(_w(i, n, p))
    # Windows 0 and 1 have their labels (window 0's horizon holds the empty window 1).
    assert det.stats.feedback_normal + det.stats.feedback_other == 3
    assert det.stats.undetermined == 1 and det.stats.feedback_other >= 2


@pytest.mark.parametrize("order", [[0, 1, 1], [0, 2], [3, 2]])
def test_windows_out_of_order_or_after_a_gap_are_refused(order: list[int]):
    det = _detector()
    det.update(_w(order[0]))
    with pytest.raises(ValueError, match="consecutive"):
        for i in order[1:]:
            det.update(_w(i))


def test_a_detector_may_start_at_any_window():
    det = _detector()
    for i in range(100, 105):
        det.update(_w(i))
    with pytest.raises(ValueError):
        det.update(_w(107))  # restored detectors are covered in test_checkpoint_config.py


def test_lower_definition_is_what_the_sketch_estimates():
    rng = np.random.default_rng(3)
    for n in (20, 33, 57, 200):
        vals = rng.lognormal(0, 1, n)
        lower = windows_from_requests(np.full(n, 0.5), vals, 1.0, t0=0, t1=1, method="lower")
        exact = windows_from_requests(np.full(n, 0.5), vals, 1.0, t0=0, t1=1)
        sk = DDSketch(0.01)
        sk.add_many(vals)
        lo, ex = lower.quantile(0.95)[0], exact.quantile(0.95)[0]
        assert lo <= ex  # the order statistic never exceeds the interpolated value
        assert abs(sk.quantile(0.95) / lo - 1) <= 0.01 + 1e-12  # the sketch's guarantee is vs lo
