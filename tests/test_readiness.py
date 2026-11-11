"""The readiness diagnostic: when a calibrator cannot alarm, and for how long."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest

from sit.calibrate import DelayedQuantileTracker, SplitConformal
from sit.readiness import assess_bundle, assess_calibrator, count_scores, min_calibration_scores

E1_BUNDLE = (
    Path(__file__).resolve().parents[1] / "results" / "experiments" / "e1" / "detector.bundle"
)


@pytest.mark.parametrize(("alpha", "n"), [(0.05, 19), (0.1, 9), (0.01, 99), (0.2, 4), (0.5, 1)])
def test_min_calibration_scores_is_the_first_finite_rank(alpha: float, n: int) -> None:
    assert min_calibration_scores(alpha) == n
    assert math.ceil((n + 1) * (1 - alpha)) <= n
    assert n == 1 or math.ceil(n * (1 - alpha)) > n - 1


def test_min_calibration_scores_rejects_bad_alpha() -> None:
    with pytest.raises(ValueError):
        min_calibration_scores(0.0)


def test_count_scores_matches_the_threshold_rule() -> None:
    short = count_scores(np.arange(18.0), 0.05)
    assert (short.finite, short.needed, short.enough) == (18, 19, False)
    assert short.threshold == math.inf
    ok = count_scores(np.arange(19.0), 0.05)
    assert ok.enough and ok.threshold == 18.0
    mixed = count_scores([0.1, np.nan, np.inf, 0.2], 0.4)
    assert (mixed.total, mixed.nan, mixed.infinite, mixed.finite) == (4, 1, 1, 2)
    # infinities are ranked, NaN is dropped: three ranked scores, two are needed at alpha = 0.4
    assert mixed.needed == 2 and mixed.enough


def test_split_conformal_with_too_few_scores_cannot_alarm() -> None:
    cal = SplitConformal(0.05)
    cal.fit(np.arange(10.0))
    r = assess_calibrator(cal)
    assert not r.can_alarm and r.problems
    cal.fit(np.arange(40.0))
    assert assess_calibrator(cal).can_alarm


def test_tracker_at_its_ceiling_cannot_alarm_even_on_infinity() -> None:
    tr = DelayedQuantileTracker(alpha=0.05)
    tr.fit(np.linspace(0.0, 1.0, 10))  # fewer than 19 scores: the start threshold is clipped to hi
    r = assess_calibrator(tr)
    assert r.at_ceiling and not r.can_alarm
    assert not tr.decide(math.inf)
    # each delayed normal label lowers tau by eta * alpha; count them until the largest
    # calibration score would alarm
    assert r.normal_labels_to_reach_calibration_max is not None
    for _ in range(r.normal_labels_to_reach_calibration_max):
        assert not tr.decide(1.0)
        tr.feedback(False, True)
    assert tr.decide(1.0 + 1e-6)


def test_tracker_with_enough_scores_can_alarm() -> None:
    tr = DelayedQuantileTracker(alpha=0.05)
    tr.fit(np.linspace(0.0, 1.0, 200))
    r = assess_calibrator(tr)
    assert r.can_alarm and not r.at_ceiling and not r.problems
    assert r.normal_labels_to_reach_calibration_max is None


def test_e1_bundle_started_at_the_ceiling() -> None:
    """E1 as run: tau == hi, so the SIT arm could not alarm at start-up (docs/STATE.md)."""
    r = assess_bundle(E1_BUNDLE)
    assert r.kind == "DelayedQuantileTracker"
    assert r.at_ceiling and not r.can_alarm
    # range 0.6364..., eta_frac 0.02, alpha 0.05: 0.000636 per normal label, 250 labels to reach
    # the largest calibration score
    assert r.normal_labels_to_reach_calibration_max == 250
