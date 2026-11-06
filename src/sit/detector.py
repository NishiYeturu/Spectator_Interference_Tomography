"""Streaming detector: score model + calibrated threshold + delayed label feedback.

At the end of each window the detector scores it and decides whether to alarm. Labels of earlier
windows arrive ``horizon`` windows late (a window is normal only if no breach follows within the
horizon); the detector derives them itself from the p95 it observes and feeds them to the
calibrator, which is what makes guarantee G3 hold online without any external labels.

Windows must arrive in order and without gaps (``StreamingWindower`` emits empty windows for
silent periods): a window out of order or after a gap would attach a delayed label to the wrong
alarm, so it raises ``ValueError`` instead. A window that lacks a quantile level the detector or
its model needs is refused the same way. Every refusal happens before anything changes, so the
detector goes on with the next good window. A restored detector continues from the window after
the last one it saw.

Threads: :meth:`Detector.update` holds the detector's lock, and :meth:`Detector.snapshot` (what
:func:`sit.checkpoint.save` writes) pickles under the same lock, so a checkpoint taken from
another thread is never half an update. Other reads from another thread (``stats``, the
calibrator's threshold) may see a window half-applied.
"""

from __future__ import annotations

import logging
import math
import numbers
import pickle
import threading
from collections import deque
from collections.abc import Iterator
from dataclasses import asdict, dataclass

from sit.calibrate import Calibrator
from sit.models import ScoreModel, ScoreStream
from sit.windows import WindowSeries, WindowSummary

__all__ = ["BrokenDetectorError", "Decision", "Detector", "DetectorStats"]

log = logging.getLogger("sit.detector")


class BrokenDetectorError(RuntimeError):
    """An earlier update failed part-way, so the detector's state is undefined."""


@dataclass(frozen=True)
class Decision:
    index: int
    t_start: float
    score: float
    threshold: float
    alarm: bool
    in_breach: bool


@dataclass
class DetectorStats:
    """Counters for monitoring the monitor (exported by :meth:`Detector.stats`)."""

    windows: int = 0
    undetermined: int = 0
    in_breach: int = 0
    nonfinite_scores: int = 0
    alarms: int = 0
    alerts_opened: int = 0  #: alarm after a non-alarm window: the start of an alert
    feedback_normal: int = 0  #: delayed labels that updated the calibrator
    feedback_other: int = 0  #: delayed labels of non-normal windows (no update)
    false_alarms_applied: int = 0  #: alarmed windows later labelled normal

    def as_dict(self) -> dict[str, int]:
        return asdict(self)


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
        self._stats = DetectorStats()
        self._last_alarm = False
        self._last_index: int | None = None
        self._lock = threading.RLock()

    # The lock is not part of the state: checkpoints stay readable by older versions, and a
    # detector restored from an older checkpoint gets a fresh lock.
    def __getstate__(self) -> dict[str, object]:
        state = self.__dict__.copy()
        state.pop("_lock", None)
        return state

    def __setstate__(self, state: dict[str, object]) -> None:
        self.__dict__.update(state)
        self._lock = threading.RLock()

    def _mutex(self) -> threading.RLock:
        lock = self.__dict__.get("_lock")
        if lock is None:
            lock = self.__dict__.setdefault("_lock", threading.RLock())
        return lock  # type: ignore[no-any-return]

    @property
    def stats(self) -> DetectorStats:
        return self._stats

    def snapshot(self) -> bytes:
        """The pickled detector, taken under its lock (never half an update). Refuses a broken
        detector, whose state is undefined."""
        with self._mutex():
            self._refuse_if_broken()
            return pickle.dumps(self, protocol=5)

    def _refuse_if_broken(self) -> None:
        broken = getattr(self, "_broken", None)
        if broken is not None:
            raise BrokenDetectorError(
                f"an earlier update failed ({broken}); the detector's state is undefined: restore "
                "it from a checkpoint or start a new one"
            )

    def _check_window(self, w: WindowSummary) -> None:
        """Refuse, before anything changes, a window this detector cannot apply in full."""
        last = getattr(self, "_last_index", None)
        if last is not None and w.index != last + 1:
            raise ValueError(
                f"window {w.index} after window {last}: windows must be consecutive (feed empty "
                "windows for silent periods; start a new detector after a gap you cannot fill)"
            )
        if len(w.q) != len(w.probs):
            raise ValueError(
                f"window {w.index} has {len(w.q)} quantiles for {len(w.probs)} levels (refused; "
                "nothing was changed)"
            )
        real = numbers.Real
        if not (
            isinstance(w.n, real) and all(type(v) is float or isinstance(v, real) for v in w.q)
        ):
            raise ValueError(
                f"window {w.index}: its count and quantiles must be numbers, got n={w.n!r}, "
                f"q={w.q!r} (refused; nothing was changed)"
            )
        levels = getattr(self.model, "required_levels", None)  # duck-typed models may lack it
        need = [self.p_level, *((levels() if callable(levels) else None) or ())]
        missing = sorted({p for p in need if p not in w.probs})
        if missing:
            raise ValueError(
                f"window {w.index} lacks quantile level(s) {missing} that the detector or its "
                f"model needs (it has {w.probs}; refused, nothing was changed)"
            )

    def _status(self, w: WindowSummary) -> tuple[bool, bool]:
        p = w.quantile(self.p_level)
        determined = w.n >= self.n_min and math.isfinite(p)
        return determined, bool(determined and p > self.slo)

    def update(self, w: WindowSummary) -> Decision:
        with self._mutex():
            self._refuse_if_broken()
            self._check_window(w)
            try:
                decision = self._update(w)
            except BaseException as e:  # state may be half-updated: refuse to go on silently
                self._broken = f"{type(e).__name__}: {e}"
                raise
            self._last_index = w.index
            return decision

    def _update(self, w: WindowSummary) -> Decision:
        determined, breach = self._status(w)  # computed before the stream changes
        score = self._stream.update(w)
        alarm = self.calibrator.decide(score)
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
            st = self._stats
            if is_normal:
                st.feedback_normal += 1
                st.false_alarms_applied += int(a)
            else:
                st.feedback_other += 1
        self._count(decision, determined, score)
        return decision

    def _count(self, d: Decision, determined: bool, score: float) -> None:
        st = self._stats
        st.windows += 1
        st.undetermined += int(not determined)
        st.in_breach += int(d.in_breach)
        st.nonfinite_scores += int(not math.isfinite(score))
        st.alarms += int(d.alarm)
        if d.alarm and not self._last_alarm:
            st.alerts_opened += 1
            if log.isEnabledFor(logging.INFO):
                log.info("alert opened at window %d (score %.4g > %.4g)", d.index, d.score,
                         d.threshold)  # fmt: skip
        elif self._last_alarm and not d.alarm and log.isEnabledFor(logging.INFO):
            log.info("alert closed at window %d", d.index)
        self._last_alarm = d.alarm

    def run(self, series: WindowSeries) -> Iterator[Decision]:
        for w in series.summaries():
            yield self.update(w)
