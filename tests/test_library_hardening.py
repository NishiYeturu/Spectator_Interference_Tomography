"""Library edge cases found by the remediation's reliability audit, each with its regression test."""

from __future__ import annotations

import csv
import math

import numpy as np
import pytest

from sit.calibrate import DelayedQuantileTracker, PACThreshold, SplitConformal
from sit.config import ConfigError, MonitorConfig
from sit.detector import Detector
from sit.io import read_windows_csv
from sit.windows import StreamingWindower, WindowSummary


def test_windower_refuses_a_clock_in_the_wrong_unit() -> None:
    w = StreamingWindower(15.0, t0=0.0)
    w.add(1.0, 0.5)
    with pytest.raises(ValueError, match="right unit"):
        w.add(1.7e12, 0.5)  # milliseconds where seconds are expected
    with pytest.raises(ValueError, match="right unit"):
        w.flush_until(1.7e12)
    assert len(w.flush_until(15.0 * 100)) == 100  # windows 0..99 closed: ordinary use works
    for bad in (math.nan, math.inf):
        with pytest.raises(ValueError, match="finite"):
            w.add(bad, 0.5)
        with pytest.raises(ValueError, match="finite"):
            w.add(16.0 * 100, bad)


class _FailOnce:
    name = "fail-once"

    def stream(self):  # type: ignore[no-untyped-def]
        outer = self

        class S:
            calls = 0

            def update(self, w):  # type: ignore[no-untyped-def]
                S.calls += 1
                if S.calls == 3:
                    raise RuntimeError("telemetry decoder crashed")
                return 0.0

        outer.s = S
        return S()


def _w(i: int) -> WindowSummary:
    return WindowSummary(i, 10.0 * i, 30, (0.95,), (1.0,), 1.0)


def test_a_failed_update_poisons_the_detector_instead_of_corrupting_its_labels() -> None:
    tr = DelayedQuantileTracker(0.05)
    tr.fit(np.linspace(0, 1, 50))
    det = Detector(_FailOnce(), tr, slo=2.0, n_min=20, horizon=2)  # type: ignore[arg-type]
    det.update(_w(0))
    det.update(_w(1))
    with pytest.raises(RuntimeError, match="decoder"):
        det.update(_w(2))
    with pytest.raises(RuntimeError, match="restore"):
        det.update(_w(2))  # no silent continuation with half-updated state
    with pytest.raises(RuntimeError, match="restore"):
        det.update(_w(3))


@pytest.mark.parametrize("cal", [SplitConformal(0.05), PACThreshold(0.05)])
def test_infinite_scores_are_the_most_alarming_and_nan_never_alarms(cal) -> None:  # type: ignore[no-untyped-def]
    cal.fit(np.random.default_rng(0).normal(size=500))
    assert cal.decide(math.inf) and not cal.decide(-math.inf) and not cal.decide(math.nan)
    tr = DelayedQuantileTracker(0.05)
    tr.fit(np.random.default_rng(0).normal(size=500))
    assert tr.decide(math.inf) == cal.decide(math.inf)  # the rules now agree


@pytest.mark.parametrize(
    "kwargs",
    [
        {"levels": None},
        {"levels": (0.5, "x")},
        {"spread": 0.9},
        {"spread": (0.75,)},
        {"spread": ("a", "b")},
        {"p_level": "p95"},
        {"label_delay": True},
    ],
)
def test_badly_typed_configuration_values_are_config_errors(kwargs) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(ConfigError):
        MonitorConfig(width_s=15, slo_s=1.0, **kwargs).validate()


@pytest.mark.parametrize("text", ["not json", "[1, 2]", '{"width_s": 15}'])
def test_bad_configuration_json_is_a_config_error(text: str) -> None:
    with pytest.raises(ConfigError):
        MonitorConfig.from_json(text)


def _windows_file(path, t_starts) -> None:  # type: ignore[no-untyped-def]
    with open(path, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["t_start", "n", "mean", "q0.5", "q0.95"])
        for t in t_starts:
            w.writerow([t, 30, 1.0, 0.8, 1.5])


def test_window_files_with_gaps_are_filled_and_disorder_or_a_wrong_width_refused(tmp_path) -> None:  # type: ignore[no-untyped-def]
    p = tmp_path / "w.csv"
    _windows_file(p, [0.0, 15.0, 30.0, 75.0, 90.0])  # two windows (45 s, 60 s) missing
    s = read_windows_csv(p, 15.0)
    assert len(s) == 7 and s.meta["filled_windows"] == 2
    assert list(s.n) == [30, 30, 30, 0, 0, 30, 30] and np.isnan(s.q[3]).all()
    _windows_file(p, [0.0, 30.0, 15.0])
    with pytest.raises(ValueError, match="increase"):
        read_windows_csv(p, 15.0)
    _windows_file(p, [0.0, 15.0, 30.0])
    with pytest.raises(ValueError, match="width"):
        read_windows_csv(p, 0.001)
    with pytest.raises(ValueError, match="multiples"):
        read_windows_csv(p, 10.0)
    with pytest.raises(ValueError, match="positive"):
        read_windows_csv(p, 0.0)
