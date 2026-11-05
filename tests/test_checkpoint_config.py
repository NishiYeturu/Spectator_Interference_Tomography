"""Checkpoint/restore with deterministic replay, monitoring counters, and configuration checks."""

from __future__ import annotations

import datetime
import hashlib
import json
import pickle

import numpy as np
import pytest

from sit.calibrate import DelayedQuantileTracker
from sit.checkpoint import CheckpointError, load, save
from sit.config import ConfigError, MonitorConfig
from sit.detector import Detector
from sit.features import FeatureConfig
from sit.labels import WindowClass, breach_indicator, window_classes
from sit.models import SITForecast
from sit.synthetic import SyntheticConfig, simulate
from sit.windows import windows_from_requests


def _series(seed: int):
    run = simulate(SyntheticConfig(duration_s=1200.0, warmup_s=120.0), seed)
    return windows_from_requests(run.t_complete, run.latency, 10.0, t0=120.0, t1=1200.0)


@pytest.fixture(scope="module")
def fitted():
    train = [_series(s) for s in (1, 2)]
    slo = float(np.nanquantile(np.concatenate([s.quantile(0.95) for s in train]), 0.9))
    model = SITForecast(FeatureConfig(slo=slo, n_min=10), horizon=4, ridge_lambda=1.0)
    model.fit(train)
    cal = _series(3)
    b, d = breach_indicator(cal.quantile(0.95), cal.n, slo, 10)
    sc = model.score_series(cal)[window_classes(b, d, 4) == WindowClass.NORMAL]
    tr = DelayedQuantileTracker(0.05)
    tr.fit(sc)
    return model, tr, slo


def _decisions(det, series, start=0):
    return [(d.score, d.threshold, d.alarm) for d in list(det.run(series))[start:]]


def test_restore_continues_bit_for_bit(fitted, tmp_path):
    model, tr, slo = fitted
    test = _series(4)
    whole = Detector(model, tr, slo=slo, n_min=10, horizon=4)
    ref = _decisions(whole, test)
    k = len(test) // 2
    a = Detector(model, tr, slo=slo, n_min=10, horizon=4)
    first = [
        (d.score, d.threshold, d.alarm) for d in (a.update(w) for w in list(test.summaries())[:k])
    ]
    digest = save(a, tmp_path / "s.ckpt")
    assert len(digest) == 64
    b = load(tmp_path / "s.ckpt")
    rest = [
        (d.score, d.threshold, d.alarm) for d in (b.update(w) for w in list(test.summaries())[k:])
    ]
    assert first + rest == ref
    assert b.stats.windows == len(test) == whole.stats.windows
    assert b.stats.as_dict() == whole.stats.as_dict()


def test_counters_are_consistent(fitted):
    model, tr, slo = fitted
    test = _series(5)
    det = Detector(model, tr, slo=slo, n_min=10, horizon=4)
    alarms = sum(d.alarm for d in det.run(test))
    st = det.stats
    assert st.windows == len(test) and st.alarms == alarms
    assert st.feedback_normal + st.feedback_other == len(test) - 4
    assert 0 <= st.false_alarms_applied <= st.feedback_normal
    assert st.alerts_opened <= st.alarms


def test_corrupt_or_foreign_checkpoints_are_refused(fitted, tmp_path):
    model, tr, slo = fitted
    det = Detector(model, tr, slo=slo, n_min=10, horizon=4)
    p = tmp_path / "s.ckpt"
    save(det, p)
    raw = bytearray(p.read_bytes())
    raw[-10] ^= 0xFF
    p.write_bytes(bytes(raw))
    with pytest.raises(CheckpointError, match="SHA-256"):
        load(p)
    (tmp_path / "x.ckpt").write_bytes(b"not a checkpoint")
    with pytest.raises(CheckpointError):
        load(tmp_path / "x.ckpt")
    payload = pickle.dumps({"when": datetime.date(2020, 1, 1)})
    head = {"format": "sit-checkpoint", "version": 1, "sha256": hashlib.sha256(payload).hexdigest()}
    (tmp_path / "y.ckpt").write_bytes(json.dumps(head).encode() + b"\n" + payload)
    with pytest.raises(CheckpointError, match="not allowed"):
        load(tmp_path / "y.ckpt")


def test_config_reports_every_problem():
    MonitorConfig(width_s=15, slo_s=1.6).validate()
    bad = MonitorConfig(width_s=0, slo_s=float("nan"), horizon=0, n_min=0, alpha=1.0,
                        eta_frac=0.0, margin=-1.0, levels=(0.9, 0.5), label_delay=-1)  # fmt: skip
    with pytest.raises(ConfigError) as e:
        bad.validate()
    joined = " ".join(e.value.problems)
    for word in ("width_s", "slo_s", "alpha", "eta_frac", "margin", "horizon", "n_min", "levels",
                 "label_delay"):  # fmt: skip
        assert word in joined
    with pytest.raises(ConfigError, match="not tracked"):
        MonitorConfig(width_s=15, slo_s=1.0, levels=(0.5, 0.75, 0.9)).validate()
    # A label delay shorter than a valid horizon would read the future.
    with pytest.raises(ConfigError, match="label_delay"):
        MonitorConfig(width_s=15, slo_s=1.0, horizon=4, label_delay=2).validate()
    MonitorConfig(width_s=15, slo_s=1.0, horizon=4, label_delay=12).validate()


def test_config_json_is_strict():
    cfg = MonitorConfig(width_s=300, slo_s=47.9, label_delay=6)
    assert MonitorConfig.from_json(cfg.to_json()) == cfg
    with pytest.raises(ConfigError, match="unknown key"):
        MonitorConfig.from_json(json.dumps({"width_s": 1, "slo_s": 1, "alpha_typo": 0.1}))
    with pytest.raises(ConfigError):
        MonitorConfig.from_json(json.dumps({"width_s": 1}))
