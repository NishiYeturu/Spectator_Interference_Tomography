"""Windowing under threads and bad timestamps (review C, findings C20 and C21)."""

from __future__ import annotations

import math
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pytest

from sit.cli import main as cli_main
from sit.io import read_windows_csv
from sit.sketch import DDSketch
from sit.windows import StreamingWindower, windows_from_requests


def test_adders_and_a_flusher_on_different_threads_lose_no_request() -> None:
    # C20: add() was a read-modify-write of the open window, and flush_until popped windows that
    # an add() then re-opened: requests vanished, sketches were corrupted, threads crashed.
    sw = StreamingWindower(1.0, t0=0.0)
    clock, done, emitted, errors = [0.0], threading.Event(), [], []
    per_thread, threads_n = 30_000, 3

    def guarded(f):  # type: ignore[no-untyped-def]
        def run(*a):  # type: ignore[no-untyped-def]
            try:
                f(*a)
            except BaseException as e:  # reported by the assertion below
                errors.append(repr(e))

        return run

    @guarded
    def adder(seed: int) -> None:
        for i in range(per_thread):
            sw.add(clock[0] + 0.001 * ((i * 7 + seed) % 500), 0.05 + 0.001 * (i % 100))

    @guarded
    def flusher() -> None:
        while not done.is_set():
            clock[0] += 0.5
            emitted.extend(w.n for w in sw.flush_until(clock[0]))

    old = sys.getswitchinterval()
    sys.setswitchinterval(1e-5)
    try:
        f = threading.Thread(target=flusher)
        adders = [threading.Thread(target=adder, args=(s,)) for s in range(threads_n)]
        f.start()
        for t in adders:
            t.start()
        for t in adders:
            t.join()
        done.set()
        f.join()
    finally:
        sys.setswitchinterval(old)
    emitted.extend(w.n for w in sw.flush_until(clock[0] + 10.0))
    assert errors == []
    assert sum(emitted) + sw.dropped_late == per_thread * threads_n
    assert [k for k in sw._open if k < sw._next_emit] == []


def test_a_flush_that_raises_leaves_every_window_in_place(monkeypatch: pytest.MonkeyPatch) -> None:
    # C20: windows popped before the exception were lost with it.
    sw = StreamingWindower(1.0, t0=0.0)
    for t in (0.5, 1.5, 1.6, 2.5):
        sw.add(t, 0.1 * t)
    bad = sw._open[1][0]
    real = DDSketch.quantiles

    def failing(self: DDSketch, qs):  # type: ignore[no-untyped-def]
        if self is bad:
            raise RuntimeError("sketch failure")
        return real(self, qs)

    monkeypatch.setattr(DDSketch, "quantiles", failing)
    with pytest.raises(RuntimeError, match="sketch failure"):
        sw.flush_until(3.0)
    assert sw._next_emit == 0 and sorted(sw._open) == [0, 1, 2]
    monkeypatch.setattr(DDSketch, "quantiles", real)
    assert [(w.index, w.n) for w in sw.flush_until(3.0)] == [(0, 1), (1, 2), (2, 1)]


def test_a_windower_still_pickles_and_round_trips() -> None:
    import pickle

    sw = StreamingWindower(15.0, t0=0.0)
    sw.add(1.0, 0.2)
    back = pickle.loads(pickle.dumps(sw))
    back.add(2.0, 0.4)
    (w,) = back.flush_until(15.0)
    assert w.n == 2 and w.mean == pytest.approx(0.3)


@pytest.mark.parametrize("width", [math.inf, math.nan, 0.0, -15.0])
def test_windows_from_requests_refuses_a_width_that_is_not_positive_and_finite(
    width: float,
) -> None:
    # C21: width=inf gave one window starting at NaN.
    with pytest.raises(ValueError, match="width"):
        windows_from_requests([1.0, 2.0], [0.1, 0.2], width)


def test_one_wrong_timestamp_is_refused_before_allocating_windows(tmp_path: Path) -> None:
    # C21: a 0 among epoch times made ~1.2e8 windows (912 MiB for one array).
    t = time.perf_counter()
    with pytest.raises(ValueError, match=r"max_windows.*earliest completion time is 0\.0"):
        windows_from_requests([1793900000.0, 1793900003.5, 0.0], [0.21, 0.25, 0.30], 15.0)
    with pytest.raises(ValueError, match="max_windows"):  # explicit t0 / t1 are bounded too
        windows_from_requests([1.0], [0.1], 15.0, t0=0.0, t1=1.7e12)
    with pytest.raises(ValueError, match="finite"):
        windows_from_requests([1.0, math.nan], [0.1, 0.2], 15.0)
    assert time.perf_counter() - t < 1.0
    s = windows_from_requests([0.0, 100.0], [0.1, 0.2], 1.0, max_windows=101)  # at the bound: ok
    assert len(s) == 101
    req = tmp_path / "requests.csv"  # the command line goes through the same bound
    req.write_text("t_complete,latency\n1793900000.0,0.21\n1793900003.5,0.25\n0,0.30\n")
    with pytest.raises(ValueError, match="max_windows"):
        cli_main(["windows", "--input", str(req), "--width", "15", "--out", str(tmp_path / "w")])


def test_filling_the_gaps_of_a_window_file_is_bounded(tmp_path: Path) -> None:
    # C21: one far-off row made read_windows_csv "fill" ~1.2e8 missing windows.
    win = tmp_path / "windows.csv"
    win.write_text("t_start,n,mean,q0.5,q0.95\n1793900000.0,30,0.2,0.2,0.3\n"
                   "1793900015.0,30,0.2,0.2,0.3\n3587800010.0,30,0.2,0.2,0.3\n")  # fmt: skip
    with pytest.raises(ValueError, match=r"rows 2 and 3 .* more than max_windows"):
        read_windows_csv(win, 15.0)
    win.write_text("t_start,n,mean,q0.5,q0.95\n0.0,30,0.2,0.2,0.3\n15.0,30,0.2,0.2,0.3\n"
                   "60.0,30,0.2,0.2,0.3\n")  # fmt: skip
    s = read_windows_csv(win, 15.0)  # ordinary gaps are still filled
    assert len(s) == 5 and s.meta["filled_windows"] == 2
    assert np.isnan(s.q[2]).all() and list(s.n) == [30, 30, 0, 0, 30]
