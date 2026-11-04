"""Streaming detector: score model + calibrated threshold + delayed label feedback.

At the end of each window the detector scores it and decides whether to alarm. Labels of earlier
windows arrive ``horizon`` windows late (a window is normal only if no breach follows within the
horizon); the detector derives them itself from the p95 it observes and feeds them to the
calibrator, which is what makes guarantee G3 hold online without any external labels.
"""

from __future__ import annotations

import math
from collections import deque
from collections.abc import Iterator
from dataclasses import dataclass

from sit.calibrate import Calibrator
from sit.models import ScoreModel, ScoreStream
from sit.windows import WindowSeries, WindowSummary

__all__ = ["Decision", "Detector"]


@dataclass(frozen=True)
class Decision:
    index: int
    t_start: float
    score: float
    threshold: float
    alarm: bool
    in_breach: bool


class Detector:
    """Online early-warning detector for one stream.

    Parameters
    ----------
    model:
        A fitted :class:`~sit.models.ScoreModel`.
    calibrator:
        A fitted :class:`~sit.calibrate.Calibrator` (cloned, so one calibrator can seed many
        streams).
    slo, n_min, horizon:
        Define breaches and labels exactly as in ``docs/GUARANTEE.md``.
    """

    def __init__(
        self,
        model: ScoreModel,
        calibrator: Calibrator,
        *,
        slo: float,
        n_min: int,
        horizon: int,
        p_level: float = 0.95,
    ) -> None:
        if horizon < 1:
            raise ValueError("horizon must be at least 1")
        self.model = model
        self.calibrator = calibrator.clone()
        self.slo = float(slo)
        self.n_min = int(n_min)
        self.horizon = int(horizon)
        self.p_level = p_level
        self._stream: ScoreStream = model.stream()
        # (alarm, determined, breach) for the last horizon+1 windows, oldest first.
        self._pending: deque[tuple[bool, bool, bool]] = deque()

    def _status(self, w: WindowSummary) -> tuple[bool, bool]:
        p = w.quantile(self.p_level)
        determined = w.n >= self.n_min and math.isfinite(p)
        return determined, bool(determined and p > self.slo)

    def update(self, w: WindowSummary) -> Decision:
        score = self._stream.update(w)
        alarm = self.calibrator.decide(score)
        determined, breach = self._status(w)
        decision = Decision(
            index=w.index,
            t_start=w.t_start,
            score=score,
            threshold=self.calibrator.threshold,
            alarm=alarm,
            in_breach=breach,
        )
        self._pending.append((alarm, determined, breach))
        if len(self._pending) > self.horizon:
            # The oldest pending window now has its full horizon observed.
            a, d, b = self._pending.popleft()
            horizon_ok = all(dd and not bb for _, dd, bb in self._pending)
            is_normal = d and not b and horizon_ok
            self.calibrator.feedback(a, is_normal)
        return decision

    def run(self, series: WindowSeries) -> Iterator[Decision]:
        for w in series.summaries():
            yield self.update(w)
