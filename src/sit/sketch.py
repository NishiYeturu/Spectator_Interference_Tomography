"""Relative-error quantile sketch (DDSketch) with a bounded number of buckets.

A value ``x > 0`` goes to bucket ``i = ceil(log_gamma(x))`` with ``gamma = (1 + eps) / (1 - eps)``,
so every value in bucket ``i`` lies in ``(gamma**(i-1), gamma**i]``. Answering a quantile query
with the bucket's representative ``2 * gamma**i / (gamma + 1)`` returns a value within relative
error ``eps`` of the true order statistic (Masson, Rim and Lee, PVLDB 2019).

Memory is bounded by ``max_buckets``. When the bound is exceeded the *lowest* buckets are merged,
which keeps upper quantiles (the ones SLOs care about) accurate. The relative-error guarantee then
holds for every quantile whose rank lies above the merged mass; :meth:`DDSketch.is_exact_for`
reports whether it still holds for a given ``q``.

Quantile convention: ``quantile(q)`` estimates the order statistic of zero-based rank
``floor(q * (n - 1))``, the lower empirical quantile used in the DDSketch paper.
"""

from __future__ import annotations

import math
from collections.abc import Iterable

import numpy as np
from numpy.typing import ArrayLike

__all__ = ["DDSketch"]


class DDSketch:
    """Mergeable quantile sketch with relative accuracy ``eps`` and bounded memory."""

    __slots__ = (
        "_bins",
        "_collapse_max",
        "_count",
        "_gamma",
        "_log_gamma",
        "_max",
        "_min",
        "_zero_count",
        "eps",
        "max_buckets",
    )

    def __init__(self, eps: float = 0.01, max_buckets: int = 2048) -> None:
        if not 0.0 < eps < 1.0:
            raise ValueError("eps must be in (0, 1)")
        if max_buckets < 2:
            raise ValueError("max_buckets must be at least 2")
        self.eps = float(eps)
        self.max_buckets = int(max_buckets)
        self._gamma = (1.0 + eps) / (1.0 - eps)
        self._log_gamma = math.log(self._gamma)
        self._bins: dict[int, int] = {}
        self._zero_count = 0
        self._count = 0
        self._collapse_max: int | None = None
        self._min = math.inf
        self._max = -math.inf

    # ------------------------------------------------------------------ insertion
    def _index(self, x: float) -> int:
        return math.ceil(math.log(x) / self._log_gamma)

    def add(self, x: float, count: int = 1) -> None:
        """Add ``count`` copies of the non-negative value ``x``."""
        if count <= 0:
            return
        if not math.isfinite(x) or x < 0.0:
            raise ValueError(f"values must be finite and non-negative, got {x!r}")
        if x == 0.0:
            self._zero_count += count
        else:
            i = self._index(x)
            self._bins[i] = self._bins.get(i, 0) + count
            if len(self._bins) > self.max_buckets:
                self._collapse()
        self._count += count
        self._min = min(self._min, x)
        self._max = max(self._max, x)

    def add_many(self, values: ArrayLike) -> None:
        """Add every value of an array (vectorised bucketing)."""
        arr = np.asarray(values, dtype=float).ravel()
        if arr.size == 0:
            return
        if not np.all(np.isfinite(arr)) or np.any(arr < 0.0):
            raise ValueError("values must be finite and non-negative")
        zeros = int(np.count_nonzero(arr == 0.0))
        pos = arr[arr > 0.0]
        if pos.size:
            idx = np.ceil(np.log(pos) / self._log_gamma).astype(np.int64)
            uniq, cnt = np.unique(idx, return_counts=True)
            for i, c in zip(uniq.tolist(), cnt.tolist(), strict=True):
                self._bins[i] = self._bins.get(i, 0) + c
            while len(self._bins) > self.max_buckets:
                self._collapse()
        self._zero_count += zeros
        self._count += int(arr.size)
        self._min = min(self._min, float(arr.min()))
        self._max = max(self._max, float(arr.max()))

    def _collapse(self) -> None:
        """Merge the lowest buckets until at most ``max_buckets`` remain."""
        keys = sorted(self._bins)
        excess = len(keys) - self.max_buckets
        if excess <= 0:
            return
        target = keys[excess]
        moved = 0
        for k in keys[:excess]:
            moved += self._bins.pop(k)
        self._bins[target] += moved
        # Buckets above every collapse target only ever hold values in their own range.
        if self._collapse_max is None or target > self._collapse_max:
            self._collapse_max = target

    def merge(self, other: DDSketch) -> None:
        """Merge another sketch with the same ``eps`` into this one."""
        if not math.isclose(self.eps, other.eps):
            raise ValueError("cannot merge sketches with different eps")
        for i, c in other._bins.items():
            self._bins[i] = self._bins.get(i, 0) + c
        while len(self._bins) > self.max_buckets:
            self._collapse()
        self._zero_count += other._zero_count
        self._count += other._count
        if other._collapse_max is not None and (
            self._collapse_max is None or other._collapse_max > self._collapse_max
        ):
            self._collapse_max = other._collapse_max
        self._min = min(self._min, other._min)
        self._max = max(self._max, other._max)

    # ------------------------------------------------------------------ queries
    @property
    def count(self) -> int:
        return self._count

    @property
    def num_buckets(self) -> int:
        return len(self._bins) + (1 if self._zero_count else 0)

    def _bucket_of_rank(self, rank: int) -> int | None:
        """Index of the bucket holding the value of zero-based ``rank`` (None: zero bucket)."""
        if rank < self._zero_count:
            return None
        seen = self._zero_count
        for i in sorted(self._bins):
            seen += self._bins[i]
            if seen > rank:
                return i
        raise AssertionError("rank exceeds count")  # pragma: no cover

    def is_exact_for(self, q: float) -> bool:
        """True if the relative-error guarantee holds for quantile ``q``.

        It can fail only for ranks that land in a bucket that absorbed collapsed mass.
        """
        if self._count == 0:
            return False
        if self._collapse_max is None:
            return True
        bucket = self._bucket_of_rank(math.floor(q * (self._count - 1)))
        return bucket is None or bucket > self._collapse_max

    def quantile(self, q: float) -> float:
        """Estimate the order statistic of zero-based rank ``floor(q * (n - 1))``."""
        if not 0.0 <= q <= 1.0:
            raise ValueError("q must be in [0, 1]")
        if self._count == 0:
            return math.nan
        bucket = self._bucket_of_rank(math.floor(q * (self._count - 1)))
        if bucket is None:
            return 0.0
        value = 2.0 * self._gamma**bucket / (self._gamma + 1.0)
        # Clamping to the observed range never increases the error.
        return min(max(value, self._min), self._max)

    def quantiles(self, qs: Iterable[float]) -> list[float]:
        """Estimate several quantiles in one pass."""
        return [self.quantile(q) for q in qs]
