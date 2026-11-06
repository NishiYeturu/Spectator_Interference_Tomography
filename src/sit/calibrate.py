"""Alarm-threshold calibration with stated false-alarm guarantees (see ``docs/GUARANTEE.md``).

- :func:`split_conformal_threshold` — G1, marginal finite-sample control under exchangeability.
- :func:`pac_threshold` — G2, training-conditional (Neyman-Pearson umbrella) control, i.i.d.
- :class:`DelayedQuantileTracker` — G3, deterministic long-run control for any score sequence,
  with labels that arrive ``H`` windows late.

Scores are "higher means more alarming"; an alarm is raised when ``score > threshold``.
"""

from __future__ import annotations

import math
from abc import ABC, abstractmethod

import numpy as np
from numpy.typing import ArrayLike, NDArray
from scipy import stats

__all__ = [
    "Calibrator",
    "DelayedQuantileTracker",
    "FixedThreshold",
    "PACThreshold",
    "SplitConformal",
    "conformal_pvalue",
    "pac_rank",
    "pac_threshold",
    "split_conformal_threshold",
    "tracking_bound",
]


def _clean(scores: ArrayLike) -> NDArray[np.float64]:
    """Sorted calibration scores without NaN (a window without a score). Infinite scores are
    kept and rank at the ends: dropping a +inf calibration score while a +inf test score alarms
    would break the split-conformal guarantee (remediation review A8)."""
    s: NDArray[np.float64] = np.asarray(scores, dtype=float).ravel()
    s = s[~np.isnan(s)]
    return np.sort(s)


def split_conformal_threshold(scores: ArrayLike, alpha: float) -> float:
    """Return ``S_(k)`` with ``k = ceil((n+1)(1-alpha))`` (``+inf`` when ``k > n``).

    Under exchangeability of calibration and test normal-window scores,
    ``P(S_test > threshold) <= alpha``.
    """
    if not 0.0 < alpha < 1.0:
        raise ValueError("alpha must be in (0, 1)")
    s = _clean(scores)
    n = len(s)
    k = math.ceil((n + 1) * (1.0 - alpha))
    if k > n or n == 0:
        return math.inf
    return float(s[k - 1])


def pac_rank(n: int, alpha: float, delta: float) -> int | None:
    """Smallest 1-based rank ``k`` with ``P(Binomial(n, 1-alpha) >= k) <= delta`` (None if none)."""
    if not (0.0 < alpha < 1.0 and 0.0 < delta < 1.0):
        raise ValueError("alpha and delta must be in (0, 1)")
    if n <= 0:
        return None
    ks = np.arange(1, n + 1)
    tail = stats.binom.sf(ks - 1, n, 1.0 - alpha)  # P(X >= k)
    ok = np.flatnonzero(tail <= delta)
    return int(ks[ok[0]]) if ok.size else None


def pac_threshold(scores: ArrayLike, alpha: float, delta: float) -> float:
    """Neyman-Pearson umbrella threshold.

    With i.i.d. continuous scores, with probability at least ``1 - delta`` over the calibration
    set, the false-alarm probability of the returned threshold is at most ``alpha``.
    """
    s = _clean(scores)
    k = pac_rank(len(s), alpha, delta)
    return math.inf if k is None else float(s[k - 1])


def conformal_pvalue(score: float, calibration_scores: ArrayLike) -> float:
    """Conservative conformal p-value ``(1 + #{S_i >= score}) / (n + 1)``."""
    s = _clean(calibration_scores)
    return float((1 + np.count_nonzero(s >= score)) / (len(s) + 1))


def tracking_bound(score_range: float, eta: float, horizon: int, num_normal: int) -> float:
    """Theorem 3 bound ``(B/eta + H + 1) / K`` on ``|false-alarm frequency - alpha|``
    (``inf`` when there is no normal window or no step to take)."""
    if num_normal <= 0 or not eta > 0.0:
        return math.inf
    return (score_range / eta + horizon + 1) / num_normal


class Calibrator(ABC):
    """Maps a score to an alarm decision; may learn from delayed labels."""

    def __init__(self, alpha: float) -> None:
        if not 0.0 < alpha < 1.0:
            raise ValueError("alpha must be in (0, 1)")
        self.alpha = float(alpha)

    @property
    @abstractmethod
    def threshold(self) -> float: ...

    @abstractmethod
    def fit(self, normal_scores: ArrayLike) -> None:
        """Set the threshold from calibration scores of normal windows."""

    def decide(self, score: float) -> bool:
        """``score > threshold``; NaN (no score yet) never alarms, ``+inf`` alarms unless the
        threshold is ``+inf`` too (as the tracker, which clips ``+inf`` to the top of its range)."""
        return bool(not math.isnan(score) and score > self.threshold)

    def feedback(self, alarm: bool, is_normal: bool) -> None:  # noqa: B027 - optional hook
        """Receive the delayed label of an earlier decision. Static calibrators ignore it."""

    def clone(self) -> Calibrator:
        import copy

        return copy.deepcopy(self)


class FixedThreshold(Calibrator):
    """A hand-set threshold (the 'uncalibrated' default of a detector)."""

    def __init__(self, threshold: float, alpha: float = 0.05) -> None:
        super().__init__(alpha)
        self._threshold = float(threshold)

    @property
    def threshold(self) -> float:
        return self._threshold

    def fit(self, normal_scores: ArrayLike) -> None:
        return None


class SplitConformal(Calibrator):
    """Guarantee G1."""

    def __init__(self, alpha: float) -> None:
        super().__init__(alpha)
        self._threshold = math.inf

    @property
    def threshold(self) -> float:
        return self._threshold

    def fit(self, normal_scores: ArrayLike) -> None:
        self._threshold = split_conformal_threshold(normal_scores, self.alpha)


class PACThreshold(Calibrator):
    """Guarantee G2."""

    def __init__(self, alpha: float, delta: float = 0.1) -> None:
        super().__init__(alpha)
        self.delta = float(delta)
        self._threshold = math.inf

    @property
    def threshold(self) -> float:
        return self._threshold

    def fit(self, normal_scores: ArrayLike) -> None:
        self._threshold = pac_threshold(normal_scores, self.alpha, self.delta)


class DelayedQuantileTracker(Calibrator):
    """Guarantee G3: online threshold tracking with delayed labels.

    Scores are clipped to ``[lo, hi]`` (fixed from calibration data, ``B = hi - lo``). After each
    delayed label of a *normal* window, ``tau <- tau + eta * (alarm - alpha)`` with
    ``eta = eta_frac * B``. The initial threshold is the split-conformal threshold, clipped to
    ``[lo, hi]``.
    """

    def __init__(self, alpha: float, eta_frac: float = 0.02, margin: float = 0.5) -> None:
        super().__init__(alpha)
        if eta_frac <= 0:
            raise ValueError("eta_frac must be positive")
        self.eta_frac = float(eta_frac)
        self.margin = float(margin)
        self.lo = 0.0
        self.hi = 1.0
        self._tau = 1.0
        self.updates = 0

    @property
    def threshold(self) -> float:
        return self._tau

    @property
    def score_range(self) -> float:
        return self.hi - self.lo

    @property
    def eta(self) -> float:
        return self.eta_frac * self.score_range

    def fit(self, normal_scores: ArrayLike) -> None:
        s = _clean(normal_scores)
        fin = s[np.isfinite(s)]
        if len(fin) == 0:
            raise ValueError("need at least one finite calibration score")
        lo, hi = float(fin[0]), float(fin[-1])
        # A floor relative to the scores' magnitude: with an absolute floor, equal calibration
        # scores of size 1e4 or more leave steps of eta * alpha near one ulp of tau, and the
        # tracker stalls (remediation review A3). For scores below 1 in size it is 1e-9 as before.
        span = max(hi - lo, 1e-9 * max(1.0, abs(lo), abs(hi)))
        self.lo = lo - self.margin * span
        self.hi = hi + self.margin * span
        start = split_conformal_threshold(s, self.alpha)
        self._tau = min(max(start, self.lo), self.hi)
        self.updates = 0

    def clip(self, score: float) -> float:
        """Clip into ``[lo, hi]``: NaN (no score yet) maps to ``lo``, ``+inf`` to ``hi``.

        Any mapping into the range keeps the guarantee; NaN maps to the least alarming value so a
        window without a score cannot alarm unless the threshold has fallen below every score.
        """
        if math.isnan(score):
            return self.lo
        return min(max(score, self.lo), self.hi)

    def decide(self, score: float) -> bool:
        return self.clip(score) > self._tau

    def feedback(self, alarm: bool, is_normal: bool) -> None:
        if is_normal:
            self._tau += self.eta * ((1.0 if alarm else 0.0) - self.alpha)
            self.updates += 1
