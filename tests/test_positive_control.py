"""The positive control's plant moves the body of pre-breach windows and nothing else (review E-W1)."""

from __future__ import annotations

import numpy as np
import pytest

from experiments.positive_control import plant
from sit.windows import windows_from_requests

WIDTH = 15.0


def _windows(t: np.ndarray, v: np.ndarray, n_win: int):  # type: ignore[no-untyped-def]
    return windows_from_requests(t, v, WIDTH, t0=0.0, t1=n_win * WIDTH, run_id="r")


def test_the_plant_keeps_every_count_and_p95_and_widens_the_spread_before_onsets() -> None:
    rng = np.random.default_rng(0)
    n_win, per = 40, 37
    t = np.concatenate([w * WIDTH + np.sort(rng.uniform(0, WIDTH, per)) for w in range(n_win)])
    v = rng.lognormal(0.0, 0.5, size=len(t))
    k = np.floor(t / WIDTH).astype(np.int64)
    onsets = [10, 25]
    before = _windows(t, v, n_win)
    planted = [o - j for o in onsets for j in range(1, 5)]
    others = np.setdiff1d(np.arange(n_win), planted)
    spread0 = before.quantile(0.9) - before.quantile(0.75)
    for mode, deltas in (("widen", (0.25, 1.0)), ("stretch", (0.25, 1.0, 5.0))):
        for delta in deltas:
            after = _windows(t, plant(v, k, onsets, delta, mode), n_win)
            assert np.array_equal(before.n, after.n)
            assert np.array_equal(before.quantile(0.95), after.quantile(0.95))
            spread1 = after.quantile(0.9) - after.quantile(0.75)
            assert np.array_equal(spread1[others], spread0[others])
            if mode == "widen":  # p75 exact, p90 and so the spread up in every planted window
                assert np.array_equal(before.quantile(0.75), after.quantile(0.75))
                assert np.all(spread1[planted] > spread0[planted])


def test_no_plant_changes_nothing_and_widening_is_a_fraction_of_the_gap() -> None:
    v = np.arange(1.0, 101.0)
    k = np.repeat(np.arange(5), 20)
    assert np.array_equal(plant(v, k, [3], 0.0), v)
    with pytest.raises(ValueError):
        plant(v, k, [3], 1.5, "widen")
