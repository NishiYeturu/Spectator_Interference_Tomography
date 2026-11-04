"""Noisy-neighbor process for the CPU testbed.

Ground truth comes from here: episodes are drawn from a seeded random schedule *before* the run,
and the interferer logs the wall-clock time at which each episode actually starts and ends.

Each episode has a type, a peak intensity in (0, 1], a ramp-up time, a plateau and a ramp-down
time. Intensity is a duty cycle: every 50 ms period, each worker process is busy for
``intensity * 50 ms`` and sleeps for the rest.

- ``cpu``: busy phase runs small in-cache matrix multiplications (compute contention).
- ``membw``: busy phase streams copies of 64 MiB arrays (memory-bandwidth and cache contention,
  which slows memory-bound LLM decoding).
"""

from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import os
import time
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np

PERIOD_S = 0.05


@dataclass(frozen=True)
class Episode:
    kind: str
    start_s: float  # offset from the run's load start
    ramp_s: float
    plateau_s: float
    intensity: float

    @property
    def end_s(self) -> float:
        return self.start_s + 2 * self.ramp_s + self.plateau_s

    def level(self, t: float) -> float:
        if t < self.start_s or t >= self.end_s:
            return 0.0
        x = t - self.start_s
        if self.ramp_s > 0 and x < self.ramp_s:
            return self.intensity * x / self.ramp_s
        if x < self.ramp_s + self.plateau_s:
            return self.intensity
        return self.intensity * (1.0 - (x - self.ramp_s - self.plateau_s) / self.ramp_s)


def make_schedule(
    seed: int,
    duration_s: float,
    warmup_s: float = 150.0,
    mean_gap_s: float = 150.0,
    min_gap_s: float = 90.0,
    tail_s: float = 60.0,
    kinds: tuple[str, ...] = ("cpu", "membw"),
    ramps: tuple[float, ...] = (0.0, 15.0, 30.0, 60.0),
    plateau: tuple[float, float] = (20.0, 90.0),
    intensity: tuple[float, float] = (0.3, 1.0),
) -> list[Episode]:
    """Random episodes separated by exponential quiet gaps (at least ``min_gap_s``)."""
    rng = np.random.default_rng(seed)
    out: list[Episode] = []
    t = warmup_s + float(rng.uniform(0, mean_gap_s))
    while True:
        ep = Episode(
            kind=str(rng.choice(kinds)),
            start_s=round(t, 1),
            ramp_s=float(rng.choice(ramps)),
            plateau_s=round(float(rng.uniform(*plateau)), 1),
            intensity=round(float(rng.uniform(*intensity)), 3),
        )
        if ep.end_s > duration_s - tail_s:
            break
        out.append(ep)
        t = ep.end_s + min_gap_s + float(rng.exponential(mean_gap_s - min_gap_s))
    return out


def _worker(kind: str, shared: mp.Value, stop: mp.Event, seed: int) -> None:  # type: ignore[type-arg]
    rng = np.random.default_rng(seed)
    if kind == "cpu":
        a = rng.standard_normal((96, 96))
        b = rng.standard_normal((96, 96))
    else:
        src = np.ones(8 * 1024 * 1024)  # 64 MiB of float64
        dst = np.empty_like(src)
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    while not stop.is_set():
        level = shared.value
        t0 = time.perf_counter()
        busy = level * PERIOD_S
        while time.perf_counter() - t0 < busy:
            if kind == "cpu":
                a = a @ b
                a /= float(np.abs(a).max()) + 1e-12  # keep values finite
            else:
                np.copyto(dst, src)
                np.copyto(src, dst)
        rest = PERIOD_S - (time.perf_counter() - t0)
        if rest > 0:
            time.sleep(rest)


def run(
    schedule: list[Episode], t_load_start: float, duration_s: float, workers: int, log_path: Path
) -> None:
    """Drive workers through the schedule; log actual episode start/end wall-clock times."""
    stop = mp.Event()
    procs = []
    levels = {k: mp.Value("d", 0.0) for k in ("cpu", "membw")}
    for k in ("cpu", "membw"):
        for i in range(workers):
            p = mp.Process(target=_worker, args=(k, levels[k], stop, 1000 + i), daemon=True)
            p.start()
            procs.append(p)
    active: dict[int, bool] = {}
    with open(log_path, "w") as log:
        while True:
            now = time.time()
            rel = now - t_load_start
            if rel >= duration_s:
                break
            cur = {"cpu": 0.0, "membw": 0.0}
            for i, ep in enumerate(schedule):
                lv = ep.level(rel)
                cur[ep.kind] = max(cur[ep.kind], lv)
                on = lv > 0
                if on != active.get(i, False):
                    log.write(
                        json.dumps(
                            {
                                "event": "start" if on else "end",
                                "episode": i,
                                "wall": now,
                                "rel": rel,
                                **asdict(ep),
                            }
                        )
                        + "\n"
                    )
                    log.flush()
                    active[i] = on
            for k, v in cur.items():
                levels[k].value = v
            time.sleep(0.25)
        for i, on in active.items():
            if on:
                log.write(
                    json.dumps(
                        {
                            "event": "end",
                            "episode": i,
                            "wall": time.time(),
                            "rel": time.time() - t_load_start,
                            **asdict(schedule[i]),
                        }
                    )
                    + "\n"
                )
    stop.set()
    for p in procs:
        p.join(timeout=5)
        if p.is_alive():
            p.terminate()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--schedule", required=True)
    ap.add_argument("--t-load-start", type=float, required=True)
    ap.add_argument("--duration", type=float, required=True)
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--log", required=True)
    a = ap.parse_args()
    sched = [Episode(**e) for e in json.loads(Path(a.schedule).read_text())]
    run(sched, a.t_load_start, a.duration, a.workers, Path(a.log))


if __name__ == "__main__":
    main()
