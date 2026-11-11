"""Statistics used in the reports: intervals, paired tests, multiplicity."""

from __future__ import annotations

import math

import numpy as np
from scipy import stats

__all__ = ["holm", "mcnemar_exact", "paired_diff_ci", "ratio_ci", "wilson"]


def wilson(successes: float, n: int, conf: float = 0.95) -> tuple[float, float]:
    """Wilson score interval for a binomial proportion."""
    if n <= 0:
        return (0.0, 1.0)
    z = stats.norm.ppf(0.5 + conf / 2)
    p = successes / n
    den = 1 + z * z / n
    mid = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return (max(0.0, mid - half), min(1.0, mid + half))


def mcnemar_exact(a: np.ndarray, b: np.ndarray) -> float:
    """Two-sided exact McNemar p-value for paired binary outcomes."""
    a, b = np.asarray(a) > 0.5, np.asarray(b) > 0.5
    n01, n10 = int((~a & b).sum()), int((a & ~b).sum())
    n = n01 + n10
    if n == 0:
        return 1.0
    return float(min(1.0, 2 * stats.binom.cdf(min(n01, n10), n, 0.5)))


def holm(pvalues: list[float]) -> list[float]:
    """Holm step-down adjusted p-values, in the input order."""
    m = len(pvalues)
    order = np.argsort(pvalues)
    adj = np.empty(m)
    running = 0.0
    for rank, i in enumerate(order):
        running = max(running, (m - rank) * pvalues[i])
        adj[i] = min(1.0, running)
    return adj.tolist()


def paired_diff_ci(
    a: np.ndarray, b: np.ndarray, rng: np.random.Generator, n_boot: int = 4000, conf: float = 0.95
) -> tuple[float, float, float]:
    """Mean of ``a - b`` over paired episodes with a percentile bootstrap interval."""
    d = np.asarray(a, dtype=float) - np.asarray(b, dtype=float)
    idx = rng.integers(0, len(d), size=(n_boot, len(d)))
    boots = d[idx].mean(axis=1)
    lo, hi = np.quantile(boots, [(1 - conf) / 2, 0.5 + conf / 2])
    return float(d.mean()), float(lo), float(hi)


def ratio_ci(
    num: np.ndarray, den: np.ndarray, rng: np.random.Generator, n_boot: int = 4000, conf: float = 0.95
) -> tuple[float, float, float]:
    """``sum(num) / sum(den)`` over episodes, with an episode-level bootstrap interval.

    Used for per-step rates (false triggers per eligible normal step, requests per step): steps
    within an episode are dependent, so episodes are the resampling unit.
    """
    num, den = np.asarray(num, dtype=float), np.asarray(den, dtype=float)
    total = den.sum()
    if total <= 0:
        return (math.nan, math.nan, math.nan)
    idx = rng.integers(0, len(num), size=(n_boot, len(num)))
    dn = den[idx].sum(axis=1)
    boots = num[idx].sum(axis=1) / np.where(dn > 0, dn, np.nan)
    lo, hi = np.nanquantile(boots, [(1 - conf) / 2, 0.5 + conf / 2])
    return float(num.sum() / total), float(lo), float(hi)
