"""Threshold calibration for a refresh trigger.

The split-conformal rule and the tracking rule are ported from the Foreshock study
(``sit.calibrate`` in ayaan-kk/SIT-2, Apache-2.0, same author), where they calibrate alarm
thresholds for tail-latency early warning. Scores are "higher means more alarming"; a trigger
fires when ``score > threshold``.
"""

from __future__ import annotations

import math

import numpy as np
from numpy.typing import ArrayLike

__all__ = ["one_per_episode", "split_conformal_threshold", "tracking_bound"]


def split_conformal_threshold(scores: ArrayLike, alpha: float) -> float:
    """``S_(k)`` with ``k = ceil((n + 1)(1 - alpha))``; ``+inf`` when ``k > n``.

    If calibration scores and a test score are exchangeable, ``P(test > threshold) <= alpha``.
    NaN scores are dropped; infinite scores are ranked.
    """
    if not 0.0 < alpha < 1.0:
        raise ValueError("alpha must be in (0, 1)")
    s = np.asarray(scores, dtype=float).ravel()
    s = np.sort(s[~np.isnan(s)])
    n = len(s)
    k = math.ceil((n + 1) * (1.0 - alpha))
    if n == 0 or k > n:
        return math.inf
    return float(s[k - 1])


def tracking_bound(score_range: float, eta: float, pending: int, num_normal: int) -> float:
    """Bound on ``|false-trigger frequency - alpha|`` after ``num_normal`` normal labels for the
    rule ``tau <- tau + eta * (trigger - alpha)``, scores in a range of width ``score_range``,
    with at most ``pending`` labels outstanding at any time: ``(B / eta + pending + 1) / K``."""
    if num_normal <= 0 or not eta > 0.0:
        return math.inf
    return (score_range / eta + pending + 1) / num_normal


def one_per_episode(
    scores: np.ndarray, usable: np.ndarray, rng: np.random.Generator
) -> np.ndarray:
    """One score per episode, drawn uniformly from that episode's usable steps.

    ``scores`` and ``usable`` are ``[T, B]``. Steps within an episode are dependent; one draw per
    episode gives calibration scores that are exchangeable across episodes. Episodes without a
    usable step are skipped.
    """
    out = []
    for b in range(scores.shape[1]):
        idx = np.flatnonzero(usable[:, b])
        if idx.size:
            out.append(scores[rng.choice(idx), b])
    return np.asarray(out, dtype=float)
