"""Exact rolling counts over fixed lookbacks, burn rates, and error-budget accounting.

Counts are integers kept in a ring buffer of per-window entries, so every running sum is exact
(no floating-point drift however long the monitor runs) and each window costs O(number of
lookbacks). A lookback of ``L`` windows covers the last ``L`` closed windows; while fewer have
closed it covers what there is, as Prometheus's ``rate`` does over a young series.

The ring buffers dominate a stream's memory (a 3-day lookback is 4,320 entries per counter at
60 s windows, for each SLO), so entries are stored in the narrowest unsigned type that holds them:
``uint16`` until a window's count exceeds 65,535, then ``uint32``, then ``int64``. The sums stay
Python integers, so this changes memory, not results (``docs/platform/BENCHMARKS.md``: about a
quarter of the int64 size).
"""

from __future__ import annotations

import functools
import math
from collections.abc import Sequence
from fractions import Fraction

import numpy as np

from sit.ops.slo import BurnRule, SLOSpec

__all__ = ["BudgetTracker", "BurnEvaluation", "RollingCounts", "SLOState"]

#: largest value each storage type of the ring buffers holds (keyed by numpy's dtype string)
_MAX = {np.dtype(np.uint16).str: 0xFFFF, np.dtype(np.uint32).str: 0xFFFFFFFF,
        np.dtype(np.int64).str: 2**63 - 1}  # fmt: skip


class RollingCounts:
    """Per-window ``(valid, bad)`` counts with running sums over several lookbacks (in windows)."""

    __slots__ = ("_bad", "_cap", "_lookbacks", "_pos", "_sum_bad", "_sum_valid", "_valid", "pushed")

    def __init__(self, lookbacks: Sequence[int]) -> None:
        lbs = sorted({int(x) for x in lookbacks})
        if not lbs or lbs[0] < 1:
            raise ValueError("lookbacks must be positive window counts")
        self._lookbacks = tuple(lbs)
        self._cap = lbs[-1]
        self._valid = np.zeros(self._cap, dtype=np.uint16)
        self._bad = np.zeros(self._cap, dtype=np.uint16)
        self._pos = 0
        self.pushed = 0
        self._sum_valid = dict.fromkeys(lbs, 0)
        self._sum_bad = dict.fromkeys(lbs, 0)

    @property
    def lookbacks(self) -> tuple[int, ...]:
        return self._lookbacks

    def push(self, valid: int, bad: int) -> None:
        if valid < 0 or bad < 0 or bad > valid:
            raise ValueError(f"need 0 <= bad <= valid, got valid={valid}, bad={bad}")
        for lb in self._lookbacks:
            if self.pushed >= lb:  # the entry pushed lb windows ago leaves this lookback
                j = (self._pos - lb) % self._cap
                self._sum_valid[lb] -= int(self._valid[j])
                self._sum_bad[lb] -= int(self._bad[j])
            self._sum_valid[lb] += valid
            self._sum_bad[lb] += bad
        if valid > _MAX.get(self._valid.dtype.str, 0):  # widen before the value would wrap
            wide = np.uint32 if valid <= 0xFFFFFFFF else np.int64
            self._valid = self._valid.astype(wide)
            self._bad = self._bad.astype(wide)
        self._valid[self._pos] = valid
        self._bad[self._pos] = bad
        self._pos = (self._pos + 1) % self._cap
        self.pushed += 1

    def totals(self, lookback: int) -> tuple[int, int]:
        """``(valid, bad)`` over the last ``lookback`` windows (one of the configured ones)."""
        return self._sum_valid[lookback], self._sum_bad[lookback]

    def nbytes(self) -> int:
        return int(self._valid.nbytes + self._bad.nbytes)


class BudgetTracker:
    """Error budget over the SLO period, in buckets of ``bucket_windows`` windows.

    The period's start moves in whole buckets, so the budget is computed over between
    ``period`` and ``period + 1 bucket`` of history (documented approximation; the default
    bucket is one hour, against a 28-day period)."""

    __slots__ = ("_bucket", "_counts", "_fill_bad", "_fill_valid", "_fill_windows")

    def __init__(self, period_windows: int, bucket_windows: int) -> None:
        nb = max(1, math.ceil(period_windows / max(1, bucket_windows)))
        self._bucket = max(1, int(bucket_windows))
        self._counts = RollingCounts([nb])
        self._fill_valid = self._fill_bad = self._fill_windows = 0

    def push(self, valid: int, bad: int) -> None:
        self._fill_valid += valid
        self._fill_bad += bad
        self._fill_windows += 1
        if self._fill_windows == self._bucket:
            self._counts.push(self._fill_valid, self._fill_bad)
            self._fill_valid = self._fill_bad = self._fill_windows = 0

    def totals(self) -> tuple[int, int]:
        v, b = self._counts.totals(self._counts.lookbacks[0])
        return v + self._fill_valid, b + self._fill_bad

    def consumed(self, budget: float) -> float | None:
        """Share of the period's error budget spent (1.0 = all of it), or None without data."""
        v, b = self.totals()
        if v == 0:
            return None
        return (b / v) / budget

    def nbytes(self) -> int:
        return self._counts.nbytes()


class BurnEvaluation:
    """The outcome of evaluating one burn-rate rule at one window."""

    __slots__ = ("burn_long", "burn_short", "firing", "rule", "valid_long", "valid_short")

    def __init__(self, rule: BurnRule, burn_long: float | None, burn_short: float | None,
                 valid_long: int, valid_short: int, firing: bool) -> None:  # fmt: skip
        self.rule = rule
        self.burn_long = burn_long
        self.burn_short = burn_short
        self.valid_long = valid_long
        self.valid_short = valid_short
        self.firing = firing


@functools.lru_cache(maxsize=1024)
def _threshold(burn_rate: float, objective: float) -> tuple[int, int]:
    """``burn_rate * (1 - objective)`` as an exact fraction of the configured decimals."""
    f = Fraction(repr(burn_rate)) * (1 - Fraction(repr(objective)))
    return f.numerator, f.denominator


class SLOState:
    """Everything one stream keeps for one SLO: rolling counts for every burn-rate lookback and
    the period's budget. ``push`` takes one closed window's counts."""

    __slots__ = ("_lb", "budget", "counts", "last", "missing_total", "spec", "width_s")

    def __init__(self, spec: SLOSpec, width_s: float, budget_bucket_s: float = 3600.0) -> None:
        self.spec = spec
        self.width_s = float(width_s)
        lbs: dict[float, int] = {}
        for r in spec.rules:
            for secs in (r.long_s, r.short_s):
                n = secs / width_s
                if abs(n - round(n)) > 1e-9 or round(n) < 1:
                    raise ValueError(
                        f"SLO {spec.name!r}: burn-rate window {secs:g}s is not a whole number of "
                        f"{width_s:g}s monitoring windows"
                    )
                lbs[secs] = round(n)
        self._lb = lbs
        self.counts = RollingCounts(sorted(set(lbs.values())))
        self.budget = BudgetTracker(
            max(1, round(spec.period_s / width_s)), max(1, round(budget_bucket_s / width_s))
        )
        self.last: tuple[int, int, int] = (0, 0, 0)  #: last window's (valid, bad, missing)
        self.missing_total = 0

    def push(self, good: int, bad: int, missing: int) -> None:
        """One closed window: ``missing`` requests are counted as bad when the SLO says so."""
        if self.spec.counts_missing_as_bad():
            bad += missing
        valid = good + bad
        self.counts.push(valid, bad)
        self.budget.push(valid, bad)
        self.last = (valid, bad, missing)
        self.missing_total += missing

    def burn(self, seconds: float) -> tuple[float | None, int]:
        valid, bad = self.counts.totals(self._lb[seconds])
        if valid == 0:
            return None, 0
        return (bad / valid) / self.spec.budget, valid

    def _over(self, seconds: float, num: int, den: int) -> bool:
        """Exactly whether the burn over ``seconds`` exceeds the rule's rate: bad/valid/(1-o) > t
        is bad * den > num * valid with num/den = t * (1 - o) as exact fractions of the decimal
        configuration values (float division fired a rate-1 rule at exactly the budget, e.g.
        10% bad against a 90% objective gave 1.0000000000000002: review 05)."""
        valid, bad = self.counts.totals(self._lb[seconds])
        return valid > 0 and bad * den > num * valid

    def evaluate(self) -> list[BurnEvaluation]:
        out = []
        for r in self.spec.rules:
            bl, vl = self.burn(r.long_s)
            bs, vs = self.burn(r.short_s)
            num, den = _threshold(r.burn_rate, self.spec.objective)
            firing = (
                bl is not None
                and bs is not None
                and vl >= self.spec.min_events
                and self._over(r.long_s, num, den)
                and self._over(r.short_s, num, den)
            )
            out.append(BurnEvaluation(r, bl, bs, vl, vs, firing))
        return out

    def budget_consumed(self) -> float | None:
        return self.budget.consumed(self.spec.budget)

    def nbytes(self) -> int:
        return self.counts.nbytes() + self.budget.nbytes()
