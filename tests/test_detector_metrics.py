import math

import numpy as np
import pytest

from sit.calibrate import Calibrator, DelayedQuantileTracker, FixedThreshold, SplitConformal
from sit.detector import Detector
from sit.features import FeatureConfig
from sit.labels import WindowClass, breach_indicator, episodes, window_classes
from sit.metrics import evaluate_alarms, f1, wilson_interval
from sit.models import SITForecast
from sit.synthetic import SyntheticConfig, simulate
from sit.windows import WindowSeries, windows_from_requests


class _Recorder(Calibrator):
    """Records the delayed labels the detector feeds back."""

    def __init__(self) -> None:
        super().__init__(0.1)
        self.labels: list[bool] = []

    @property
    def threshold(self) -> float:
        return 0.0

    def fit(self, normal_scores: object) -> None:
        return None

    def feedback(self, alarm: bool, is_normal: bool) -> None:
        self.labels.append(is_normal)


def _series(seed: int) -> WindowSeries:
    run = simulate(SyntheticConfig(duration_s=1200.0), seed)
    return windows_from_requests(run.t_complete, run.latency, 10.0, t0=0.0, t1=1200.0)


def _fitted(slo: float) -> SITForecast:
    m = SITForecast(FeatureConfig(slo=slo), horizon=6)
    m.fit([_series(s) for s in (1, 2)])
    return m


def test_detector_feedback_labels_match_ground_truth() -> None:
    s = _series(3)
    slo = float(np.nanquantile(s.quantile(0.95), 0.85))
    det = Detector(_fitted(slo), _Recorder(), slo=slo, n_min=20, horizon=6)
    list(det.run(s))
    rec = det.calibrator
    assert isinstance(rec, _Recorder)
    b, d = breach_indicator(s.quantile(0.95), s.n, slo, 20)
    cls = window_classes(b, d, 6)
    expected = [c == WindowClass.NORMAL for c in cls[: len(s) - 6]]
    assert rec.labels == expected


def test_detector_decisions_follow_calibrator_and_bound() -> None:
    s = _series(4)
    slo = float(np.nanquantile(s.quantile(0.95), 0.85))
    model = _fitted(slo)
    split = SplitConformal(0.1)
    split.fit(model.score_series(_series(5)))
    det = Detector(model, split, slo=slo, n_min=20, horizon=6)
    decisions = list(det.run(s))
    for dcs in decisions:
        assert dcs.alarm == (math.isfinite(dcs.score) and dcs.score > dcs.threshold)
    tr = DelayedQuantileTracker(0.1)
    tr.fit(model.score_series(_series(6)))
    det2 = Detector(model, tr, slo=slo, n_min=20, horizon=6)
    list(det2.run(s))
    assert det2.calibrator.threshold != tr.threshold  # the clone adapted, the original did not
    with pytest.raises(ValueError):
        Detector(model, tr, slo=slo, n_min=20, horizon=0)


def _labels(p95: list[float], horizon: int) -> tuple[np.ndarray, list]:
    arr = np.asarray(p95, dtype=float)
    b, d = breach_indicator(arr, np.full(len(arr), 50), slo=2.0, n_min=20)
    return window_classes(b, d, horizon), episodes(b, d, horizon)


P95 = [1, 1, 1, 1, 1, 1, 5, 5, 1, 1, 1, 1, 1, 1, 1, 1, 5, 1, 1, 1, 1]


def test_metrics_always_and_never_alarm() -> None:
    cls, eps = _labels(P95, 3)
    m_all, _ = evaluate_alarms(np.ones(len(P95), dtype=bool), cls, eps, 3, 10.0)
    assert m_all.early_recall == 1.0
    n_pre = int((cls == WindowClass.PRE_BREACH).sum())
    n_norm = int((cls == WindowClass.NORMAL).sum())
    assert m_all.precision == pytest.approx(n_pre / (n_pre + n_norm))
    assert m_all.fa_rate == 1.0
    assert m_all.lead_median_s == 30.0
    assert m_all.alarms_pre_breach == n_pre
    assert m_all.alarms_evaluable == n_pre + n_norm
    m_none, res = evaluate_alarms(np.zeros(len(P95), dtype=bool), cls, eps, 3, 10.0)
    assert m_none.early_recall == 0.0 and m_none.fa_count == 0 and m_none.fa_rate == 0.0
    assert math.isnan(m_none.precision) and math.isnan(m_none.lead_median_s)
    assert all(r.late_delay_windows == -1 for r in res)


def test_f1_of_one_requires_alarms_only_on_pre_breach_windows() -> None:
    """Guards the v1 failure mode where an ablation scored a perfect F1 it could not earn."""
    cls, eps = _labels(P95, 3)
    oracle = cls == WindowClass.PRE_BREACH
    m, _ = evaluate_alarms(oracle, cls, eps, 3, 10.0)
    assert m.f1 == 1.0 and m.fa_count == 0
    noisy = oracle.copy()
    noisy[0] = True  # one alarm on a normal window
    m2, _ = evaluate_alarms(noisy, cls, eps, 3, 10.0)
    assert m2.f1 < 1.0
    late = cls == WindowClass.IN_BREACH
    m3, res3 = evaluate_alarms(late, cls, eps, 3, 10.0)
    assert m3.early_recall == 0.0 and m3.late_detected == m3.n_eligible
    assert all(r.late_delay_windows == 0 for r in res3)


def test_metrics_validation_and_helpers() -> None:
    cls, eps = _labels(P95, 3)
    with pytest.raises(ValueError):
        evaluate_alarms(np.ones(3, dtype=bool), cls, eps, 3, 10.0)
    lo, hi = wilson_interval(5, 100)
    assert 0.0 <= lo < 0.05 < hi <= 1.0
    assert lo <= hi
    assert all(math.isnan(v) for v in wilson_interval(0, 0))
    assert f1(0.0, 0.0) == 0.0
    assert math.isnan(f1(math.nan, 0.5))
    assert f1(0.5, 0.5) == pytest.approx(0.5)
    empty_cls = np.full(4, WindowClass.UNLABELED)
    m, _ = evaluate_alarms(np.zeros(4, dtype=bool), empty_cls, [], 3, 10.0)
    assert math.isnan(m.fa_rate) and math.isnan(m.early_recall) and math.isnan(m.fa_per_hour)
    assert m.as_dict()["n_windows"] == 4


def test_wilson_interval_ordering_property() -> None:
    """Interval bounds are ordered and contain the point estimate (v1 CI-inversion bug class)."""
    for n in (1, 5, 37, 1000):
        for k in range(0, n + 1, max(1, n // 7)):
            lo, hi = wilson_interval(k, n)
            assert 0.0 <= lo <= k / n <= hi <= 1.0


def test_fixed_threshold_detector_runs() -> None:
    s = _series(7)
    slo = float(np.nanquantile(s.quantile(0.95), 0.85))
    det = Detector(_fitted(slo), FixedThreshold(0.0), slo=slo, n_min=20, horizon=6)
    alarms = np.array([d.alarm for d in det.run(s)])
    assert alarms.dtype == bool and alarms.any()
