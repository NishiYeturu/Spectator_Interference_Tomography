"""Calibration readiness: can this calibrator raise an alarm at all, and how soon?

A diagnostic only. It reads a fitted calibrator (or a saved bundle) and reports conditions under
which no score can alarm. It changes no algorithm and no saved result; the experiment E1 is
reported as it was run (``docs/PROTOCOL_E1.md``).

Two facts make a calibrator silent at start-up:

- The split-conformal rank ``k = ceil((n + 1)(1 - alpha))`` exceeds ``n`` when there are fewer
  than :func:`min_calibration_scores` usable scores, so the threshold is ``+inf``.
- :class:`~sit.calibrate.DelayedQuantileTracker` starts from that threshold clipped to the top of
  its range ``hi`` and decides with ``clip(score) > tau``. With ``tau == hi`` nothing alarms, not
  even ``+inf``, until delayed labels of normal windows have lowered ``tau``; each one lowers it
  by ``eta * alpha`` only.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from numpy.typing import ArrayLike

from sit.calibrate import Calibrator, DelayedQuantileTracker, split_conformal_threshold

__all__ = [
    "Readiness",
    "ScoreCount",
    "assess_bundle",
    "assess_calibrator",
    "count_scores",
    "min_calibration_scores",
]


def min_calibration_scores(alpha: float) -> int:
    """Smallest ``n`` for which the split-conformal threshold is one of the scores, that is
    ``ceil((n + 1)(1 - alpha)) <= n`` (19 at ``alpha = 0.05``, 99 at ``alpha = 0.01``)."""
    if not 0.0 < alpha < 1.0:
        raise ValueError("alpha must be in (0, 1)")
    n = max(1, math.ceil((1.0 - alpha) / alpha) - 1)
    while math.ceil((n + 1) * (1.0 - alpha)) > n:
        n += 1
    return n


@dataclass(frozen=True)
class ScoreCount:
    """How many calibration scores are usable, and the threshold they give."""

    total: int
    nan: int
    infinite: int
    finite: int
    needed: int
    threshold: float

    @property
    def enough(self) -> bool:
        """True when the ranked scores (NaN dropped, infinities kept) reach the needed count."""
        return self.total - self.nan >= self.needed


def count_scores(scores: ArrayLike, alpha: float) -> ScoreCount:
    """Count usable calibration scores the way :mod:`sit.calibrate` ranks them."""
    s = np.asarray(scores, dtype=float).ravel()
    nan = int(np.isnan(s).sum())
    inf = int(np.isinf(s).sum())
    return ScoreCount(
        total=int(s.size),
        nan=nan,
        infinite=inf,
        finite=int(s.size) - nan - inf,
        needed=min_calibration_scores(alpha),
        threshold=split_conformal_threshold(s, alpha),
    )


@dataclass(frozen=True)
class Readiness:
    """Whether a calibrator can alarm now, and what stands in the way."""

    kind: str
    alpha: float
    threshold: float
    can_alarm: bool
    #: tracker only: the threshold sits at the top of the clipping range
    at_ceiling: bool
    #: tracker only: delayed normal labels without an alarm needed before a score equal to the
    #: largest calibration score would alarm (None when not a tracker or the range is unknown)
    normal_labels_to_reach_calibration_max: int | None
    problems: tuple[str, ...]


def assess_calibrator(calibrator: Calibrator) -> Readiness:
    """Report whether ``calibrator`` can alarm in its current state."""
    tau = calibrator.threshold
    name = type(calibrator).__name__
    if isinstance(calibrator, DelayedQuantileTracker):
        at_ceiling = tau >= calibrator.hi
        labels: int | None = None
        problems: list[str] = []
        step = calibrator.eta * calibrator.alpha
        # fit() sets lo = min - margin * span and hi = max + margin * span.
        span = calibrator.score_range / (1.0 + 2.0 * calibrator.margin)
        calibration_max = calibrator.hi - calibrator.margin * span
        if step > 0.0 and tau > calibration_max:
            labels = math.ceil((tau - calibration_max) / step - 1e-9)
        if at_ceiling:
            problems.append(
                "threshold is at the top of the clipping range: no score can alarm until delayed "
                "labels of normal windows lower it"
            )
        return Readiness(
            name, calibrator.alpha, tau, not at_ceiling, at_ceiling, labels, tuple(problems)
        )
    can = math.isfinite(tau) or tau == -math.inf
    problems_static = (
        () if can else ("threshold is +inf: too few calibration scores for this alpha",)
    )
    return Readiness(name, calibrator.alpha, tau, can, False, None, problems_static)


def assess_bundle(path: str | Path) -> Readiness:
    """Report the readiness of the calibrator saved in a detector bundle."""
    from sit.io import load_bundle

    _, calibrator, _ = load_bundle(path)
    return assess_calibrator(calibrator)
