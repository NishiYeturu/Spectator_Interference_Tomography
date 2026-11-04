"""Labeled synthetic latency streams (for tests and stress experiments only).

A ``k``-server FIFO queue (``k`` concurrent serving slots) receives non-homogeneous Poisson
arrivals with a slow periodic load swing. Service times are log-normal and are slowed by
noisy-neighbor *interference episodes* (ramp up, plateau, ramp down) with known start times and
intensities, plus an optional slow drift. Every number produced from this module must be labeled
**synthetic**; it is never headline evidence.
"""

from __future__ import annotations

import heapq
import math
from dataclasses import dataclass, field

import numpy as np
from numpy.typing import NDArray

__all__ = ["InterferenceEpisode", "SyntheticConfig", "SyntheticRun", "simulate"]

FloatArray = NDArray[np.float64]


@dataclass(frozen=True)
class InterferenceEpisode:
    start_s: float
    ramp_s: float
    plateau_s: float
    intensity: float

    @property
    def end_s(self) -> float:
        return self.start_s + 2 * self.ramp_s + self.plateau_s

    def level(self, t: FloatArray) -> FloatArray:
        """Intensity profile at times ``t`` (trapezoid)."""
        up = self.start_s + self.ramp_s
        down = up + self.plateau_s
        out = np.zeros_like(t, dtype=float)
        if self.ramp_s > 0:
            rising = (t >= self.start_s) & (t < up)
            out[rising] = (t[rising] - self.start_s) / self.ramp_s
            falling = (t >= down) & (t < self.end_s)
            out[falling] = 1.0 - (t[falling] - down) / self.ramp_s
        out[(t >= up) & (t < down)] = 1.0
        return self.intensity * out


@dataclass(frozen=True)
class SyntheticConfig:
    duration_s: float = 1800.0
    rate: float = 6.0
    servers: int = 4
    service_mean_s: float = 0.5
    service_cv: float = 0.6
    load_amp: float = 0.15
    load_period_s: float = 900.0
    warmup_s: float = 240.0
    episodes_per_hour: float = 8.0
    min_gap_s: float = 120.0
    ramp_s: tuple[float, float] = (0.0, 120.0)
    plateau_s: tuple[float, float] = (60.0, 180.0)
    intensity: tuple[float, float] = (0.3, 1.0)
    slowdown_per_intensity: float = 0.8
    drift_per_hour: float = 0.0


@dataclass(frozen=True)
class SyntheticRun:
    t_arrival: FloatArray
    t_complete: FloatArray
    latency: FloatArray
    episodes: list[InterferenceEpisode] = field(default_factory=list)
    config: SyntheticConfig = field(default_factory=SyntheticConfig)

    def interference(self, t: FloatArray) -> FloatArray:
        total = np.zeros_like(t, dtype=float)
        for ep in self.episodes:
            total = np.maximum(total, ep.level(t))
        return total


def _schedule(cfg: SyntheticConfig, rng: np.random.Generator) -> list[InterferenceEpisode]:
    eps: list[InterferenceEpisode] = []
    expected = cfg.episodes_per_hour * (cfg.duration_s - cfg.warmup_s) / 3600.0
    n = int(rng.poisson(max(expected, 0.0)))
    t = cfg.warmup_s
    for _ in range(n):
        ramp = float(rng.uniform(*cfg.ramp_s))
        plateau = float(rng.uniform(*cfg.plateau_s))
        start = t + float(rng.exponential(3600.0 / max(cfg.episodes_per_hour, 1e-9)))
        ep = InterferenceEpisode(start, ramp, plateau, float(rng.uniform(*cfg.intensity)))
        if ep.end_s > cfg.duration_s:
            break
        eps.append(ep)
        t = ep.end_s + cfg.min_gap_s
    return eps


def simulate(cfg: SyntheticConfig, seed: int) -> SyntheticRun:
    """Simulate one run. Deterministic given ``seed``."""
    rng = np.random.default_rng(seed)
    episodes = _schedule(cfg, rng)
    # Non-homogeneous Poisson arrivals by thinning.
    lam_max = cfg.rate * (1.0 + abs(cfg.load_amp))
    n_cand = int(rng.poisson(lam_max * cfg.duration_s))
    cand = np.sort(rng.uniform(0.0, cfg.duration_s, n_cand))
    lam = cfg.rate * (1.0 + cfg.load_amp * np.sin(2 * math.pi * cand / cfg.load_period_s))
    arrivals = cand[rng.uniform(0.0, lam_max, n_cand) < lam]
    # Log-normal service times with the requested mean and coefficient of variation.
    sigma2 = math.log(1.0 + cfg.service_cv**2)
    mu = math.log(cfg.service_mean_s) - sigma2 / 2.0
    base = rng.lognormal(mu, math.sqrt(sigma2), arrivals.size)
    run = SyntheticRun(arrivals, arrivals, arrivals, episodes, cfg)
    slow = 1.0 + cfg.slowdown_per_intensity * run.interference(arrivals)
    drift = 1.0 + cfg.drift_per_hour * arrivals / 3600.0
    service = base * slow * drift
    free = [0.0] * cfg.servers
    heapq.heapify(free)
    complete = np.empty_like(arrivals)
    for i, (ta, s) in enumerate(zip(arrivals.tolist(), service.tolist(), strict=True)):
        start = max(ta, heapq.heappop(free))
        done = start + s
        complete[i] = done
        heapq.heappush(free, done)
    return SyntheticRun(arrivals, complete, complete - arrivals, episodes, cfg)
