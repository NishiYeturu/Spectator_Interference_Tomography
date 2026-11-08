"""A noisy neighbour for drills and experiments: duty-cycled CPU or memory-bandwidth load that
ramps up after the process starts.

    sit noise --mode membw --ramp 240 --intensity 1.0

Every ``period`` (50 ms) the process is busy for ``level * period`` and sleeps for the rest, where
``level`` rises linearly from 0 to ``intensity`` over the first ``ramp`` seconds. ``cpu`` does
small in-cache matrix products (compute contention); ``membw`` streams copies of arrays larger
than the last-level cache (memory-bandwidth and cache contention, which slows memory-bound LLM
decoding). This is the interferer design of the paper's CPU testbed
(``scripts/cpu_testbed/interferer.py``) packaged for a container: scaling the ``batch-cpu``
Deployment up starts a ramp, scaling it to zero (the ``pause-batch-tier`` action) ends it.
"""

from __future__ import annotations

import logging
import signal
import time

import numpy as np

__all__ = ["level_at", "run"]

log = logging.getLogger("sit.ops.noise")


def level_at(t: float, ramp_s: float, intensity: float) -> float:
    """Duty cycle ``t`` seconds after start."""
    if t <= 0:
        return 0.0
    if ramp_s <= 0 or t >= ramp_s:
        return intensity
    return intensity * t / ramp_s


def run(mode: str = "membw", ramp_s: float = 240.0, intensity: float = 1.0,
        period_s: float = 0.05, size_mib: int = 64, duration_s: float | None = None) -> int:  # fmt: skip
    if mode not in ("cpu", "membw"):
        raise ValueError("mode must be 'cpu' or 'membw'")
    if not 0.0 < intensity <= 1.0:
        raise ValueError("intensity must be in (0, 1]")
    stop = False

    def _stop(*_: object) -> None:
        nonlocal stop
        stop = True

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    if mode == "membw":
        a = np.ones(size_mib * 2**20 // 8)
        b = np.empty_like(a)
    else:
        m = np.random.default_rng(0).random((96, 96))
    start = time.monotonic()
    last_log = -60.0
    while not stop:
        t = time.monotonic() - start
        if duration_s is not None and t >= duration_s:
            break
        level = level_at(t, ramp_s, intensity)
        if t - last_log >= 30.0:
            log.info("t=%.0fs level=%.2f", t, level)
            last_log = t
        busy_until = time.monotonic() + level * period_s
        while time.monotonic() < busy_until:
            if mode == "membw":
                np.copyto(b, a)
            else:
                m = m @ m
                m /= np.abs(m).max() or 1.0
        rest = period_s - level * period_s
        if rest > 0:
            time.sleep(rest)
    return 0
