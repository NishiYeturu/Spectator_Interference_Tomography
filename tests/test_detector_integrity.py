"""Detector state integrity (review C, findings C7 and C19).

C7: a window the detector cannot apply in full (a quantile level missing) used to be applied
part-way and leave the detector broken, and ``save`` then wrote the broken detector over the last
good checkpoint. C19: ``save`` from another thread during ``update`` could capture half an update,
and the restored detector never re-converged to the uninterrupted one.
"""

from __future__ import annotations

import hashlib
import json
import pickle
import sys
import threading
from pathlib import Path

import numpy as np
import pytest

from sit.calibrate import DelayedQuantileTracker
from sit.checkpoint import CheckpointError, load, save
from sit.detector import Detector
from sit.features import FeatureConfig
from sit.models import ScoreModel, ScoreStream, SpreadEWMA
from sit.windows import WindowSummary

P = (0.5, 0.75, 0.9, 0.95, 0.99)


def _w(i: int, probs: tuple[float, ...] = P, scale: float = 1.0) -> WindowSummary:
    q = tuple(0.1 * scale * (k + 1) * (1 + 0.01 * (i % 7)) for k in range(len(probs)))
    return WindowSummary(i, 15.0 * i, 40, probs, q, 0.2)


def _fresh(slo: float = 1.0, horizon: int = 2) -> Detector:
    tr = DelayedQuantileTracker(0.05)
    tr.fit(np.linspace(-1.0, 1.0, 200))
    return Detector(SpreadEWMA(FeatureConfig(slo=slo, n_min=20)), tr, slo=slo, n_min=20,
                    horizon=horizon)  # fmt: skip


@pytest.mark.parametrize(
    "bad",
    [
        _w(5, probs=(0.5, 0.75, 0.9, 0.99)),  # no p95: the labels and the model need it
        _w(5, probs=(0.5, 0.9, 0.95, 0.99)),  # no p75: the model's spread needs it
        WindowSummary(5, 75.0, 40, P, (0.1, 0.2), 0.2),  # fewer quantiles than levels
        WindowSummary(5, 75.0, "40", P, (0.1, 0.2, 0.3, 0.4, 0.5), 0.2),  # type: ignore[arg-type]
    ],
)
def test_a_window_the_detector_cannot_apply_is_refused_before_any_change(
    bad: WindowSummary,
) -> None:
    det, ref = _fresh(), _fresh()
    for i in range(5):
        assert det.update(_w(i)) == ref.update(_w(i))
    before = pickle.dumps(det)
    with pytest.raises(ValueError, match="refused"):
        det.update(bad)
    assert pickle.dumps(det) == before and getattr(det, "_broken", None) is None
    for i in range(5, 12):  # the stream goes on exactly as if the bad window never came
        assert det.update(_w(i)) == ref.update(_w(i))


class _ExplodingStream(ScoreStream):
    def update(self, w: WindowSummary) -> float:
        if w.index == 3:
            raise RuntimeError("telemetry decoder crashed")
        return 0.0


class _Exploding(ScoreModel):
    name = "exploding"

    def stream(self) -> ScoreStream:
        return _ExplodingStream()


def test_save_refuses_a_broken_detector_and_keeps_the_last_good_checkpoint(tmp_path: Path) -> None:
    tr = DelayedQuantileTracker(0.05)
    tr.fit(np.linspace(-1.0, 1.0, 200))
    det = Detector(_Exploding(), tr, slo=1.0, n_min=20, horizon=2)
    for i in range(3):
        det.update(_w(i))
    path = tmp_path / "stream.ckpt"
    save(det, path)
    good = path.read_bytes()
    with pytest.raises(RuntimeError, match="decoder"):
        det.update(_w(3))  # fails part-way: the detector is broken
    with pytest.raises(CheckpointError, match="broken"):
        save(det, path)
    assert path.read_bytes() == good
    assert [p.name for p in tmp_path.iterdir()] == ["stream.ckpt"]  # no temporary file left


def test_load_refuses_a_broken_detector_an_older_version_saved(tmp_path: Path) -> None:
    det = _fresh()
    for i in range(4):
        det.update(_w(i))
    det._broken = "KeyError: 'quantile level 0.95 not tracked'"  # what older versions could save
    payload = pickle.dumps(det, protocol=5)
    header = {"format": "sit-checkpoint", "version": 2, "sit": "0.1.0",
              "sha256": hashlib.sha256(payload).hexdigest()}  # fmt: skip
    path = tmp_path / "old.ckpt"
    path.write_bytes(json.dumps(header).encode() + b"\n" + payload)
    with pytest.raises(CheckpointError, match="broken"):
        load(path)
    del det._broken
    path.write_bytes(json.dumps(header | {"sha256": hashlib.sha256(
        pickle.dumps(det, protocol=5)).hexdigest()}).encode() + b"\n" + pickle.dumps(det, protocol=5))  # fmt: skip
    assert load(path).update(_w(4)).index == 4  # an intact one still loads


def test_checkpoints_saved_from_another_thread_continue_bit_for_bit(tmp_path: Path) -> None:
    # C19: save() pickles under the detector's lock, which update() holds.
    rng = np.random.default_rng(0)
    windows: list[WindowSummary] = []

    def make(i: int) -> WindowSummary:
        base = 0.5 * (2.0 if i % 50 == 25 else 1.0)  # an isolated breach every 50 windows
        q = tuple(base * (1 + 0.25 * k) * (1 + 0.05 * rng.random()) for k in range(len(P)))
        return WindowSummary(i, 15.0 * i, 40, P, q, base)

    det, stop, restored = _fresh(slo=1.2, horizon=4), threading.Event(), []

    def saver() -> None:
        k = 0
        while not stop.is_set() and len(restored) < 150:
            p = tmp_path / f"snap{k % 2}.ckpt"
            k += 1
            save(det, p)
            restored.append(load(p))

    old = sys.getswitchinterval()
    sys.setswitchinterval(1e-5)  # switch threads often, so saves land inside updates
    try:
        th = threading.Thread(target=saver)
        th.start()
        # Update until the saver has taken enough checkpoints, however fast this machine is (a
        # fixed 20,000 windows left only 7 on one CI runner), within a generous cap.
        i = 0
        while (i < 20_000 or len(restored) < 20) and i < 400_000:
            w = make(i)
            windows.append(w)
            det.update(w)
            i += 1
        stop.set()
        th.join()
    finally:
        sys.setswitchinterval(old)
    ref_det = _fresh(slo=1.2, horizon=4)
    ref = [ref_det.update(w) for w in windows]
    assert len(restored) >= 20
    torn = []
    for snap in restored:
        k = snap._last_index
        nxt = 0 if k is None else k + 1
        st = snap.stats
        consistent = (st.windows == nxt and len(snap._pending) == min(nxt, 4)
                      and snap.calibrator.updates == st.feedback_normal)  # fmt: skip
        if nxt < len(windows):
            d, r = snap.update(windows[nxt]), ref[nxt]
            consistent = consistent and (d.score, d.threshold, d.alarm) == (r.score, r.threshold,
                                                                            r.alarm)  # fmt: skip
        if not consistent:
            torn.append(k)
    assert torn == []
