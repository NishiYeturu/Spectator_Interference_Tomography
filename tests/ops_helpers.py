"""Shared fixtures for the operations-platform tests: synthetic lifecycle workloads, a fitted
detector, and a deliberately simple reference model of the engine's counting rules."""

from __future__ import annotations

import math
import random
from collections.abc import Iterable, Sequence
from typing import Any

import numpy as np

from sit.ops.engine import Engine, EngineConfig, WindowRecord
from sit.ops.events import Event, Phase

Input = tuple[str, Any]  # ("events", [Event, ...]) or ("tick", now)

T0 = 1_700_000_000.0
TERMINALS = (Phase.COMPLETED, Phase.COMPLETED, Phase.COMPLETED, Phase.FAILED, Phase.TIMED_OUT,
             Phase.CANCELLED, Phase.REJECTED)  # fmt: skip


def workload(seed: int, n: int = 80, streams: Sequence[str] = ("chat/a", "chat/b"),
             span_s: float = 400.0, max_delay_s: float = 12.0, p_drop_terminal: float = 0.05,
             p_drop_phase: float = 0.1, p_dup: float = 0.1, tick_s: float = 2.0,
             slow_from: float | None = None) -> list[Input]:  # fmt: skip
    """Requests on a few streams, delivered with random delays (so out of order), with some lost
    phases, some lost terminal events and exact duplicates; clock ticks interleaved."""
    rng = random.Random(seed)
    deliveries: list[tuple[float, int, Event]] = []
    k = 0
    for i in range(n):
        s = rng.choice(list(streams))
        t_arr = T0 + rng.uniform(0, span_s)
        slow = slow_from is not None and t_arr - T0 > slow_from
        ttft = rng.lognormvariate(-1.0, 0.5) * (6 if slow else 1)
        e2e = ttft + rng.uniform(0.0, 3.0)
        term = rng.choice(TERMINALS)
        rid = f"r{i}"
        evs = [Event(s, rid, Phase.ARRIVED, t_arr, streaming=True),
               Event(s, rid, Phase.ADMITTED, t_arr + 0.001),
               Event(s, rid, Phase.STARTED, t_arr + 0.002)]  # fmt: skip
        if term in (Phase.COMPLETED, Phase.TIMED_OUT):
            evs.append(Event(s, rid, Phase.FIRST_TOKEN, t_arr + ttft))
        if rng.random() > p_drop_terminal:
            if term is Phase.REJECTED:
                evs = evs[:1]
                evs.append(Event(s, rid, Phase.REJECTED, t_arr + 0.001))
            else:
                err = "client" if term is Phase.FAILED and rng.random() < 0.2 else None
                if term is not Phase.FAILED:
                    err = None
                elif err is None:
                    err = "server"
                evs.append(Event(s, rid, term, t_arr + e2e,
                                 output_tokens=rng.randint(1, 64) if term is Phase.COMPLETED else None,
                                 error_class=err))  # fmt: skip
        evs = [e for j, e in enumerate(evs) if j == 0 or j == len(evs) - 1
               or rng.random() > p_drop_phase]  # fmt: skip
        for e in evs:
            delivery = e.t + rng.uniform(0, max_delay_s)
            deliveries.append((delivery, k, e))
            k += 1
            if rng.random() < p_dup:
                deliveries.append((delivery + rng.uniform(0, 2 * max_delay_s), k, e))
                k += 1
    deliveries.sort()
    out: list[Input] = []
    next_tick = T0
    batch: list[Event] = []
    for delivery, _, e in deliveries:
        while delivery >= next_tick:
            if batch:
                out.append(("events", batch))
                batch = []
            out.append(("tick", next_tick))
            next_tick += tick_s
        batch.append(e)
    if batch:
        out.append(("events", batch))
    end = deliveries[-1][0] if deliveries else T0
    t = next_tick
    while t < end + 400:
        out.append(("tick", t))
        t += tick_s
    return out


def run(engine: Engine, inputs: Iterable[Input]) -> list[Any]:
    out: list[Any] = []
    for kind, data in inputs:
        if kind == "events":
            engine.ingest(data)
        else:
            out.extend(engine.advance(data))
    return out


def windows(outputs: Iterable[Any]) -> list[WindowRecord]:
    return [o for o in outputs if isinstance(o, WindowRecord)]


def reference_counts(
    inputs: Sequence[Input], cfg: EngineConfig
) -> dict[tuple[str, int], dict[str, int]]:
    """Per (stream, window) outcome counts under the engine's rules, computed the obvious way:
    remember every terminal event that was not late when it arrived (first one per request wins),
    expire requests without one at the window of (earliest event time + timeout), never in a
    window already closed when that event arrived, and assign each request to one window. A
    request whose terminal event arrives late is retired: it is never reported missing, and its
    later events change nothing (final review 06)."""
    w, lat, timeout = cfg.width_s, cfg.allowed_lateness_s, cfg.request_timeout_s

    def win(t: float) -> int:
        return math.floor((t - cfg.t0) / w)

    closed_before: int | None = None  # windows < closed_before are closed
    first_seen: dict[tuple[str, str], tuple[float, int]] = {}
    terminal: dict[tuple[str, str], Event] = {}
    expired: set[tuple[str, str]] = set()
    retired_late: set[tuple[str, str]] = set()
    counts: dict[tuple[str, int], dict[str, int]] = {}

    def close_through(k_target: int) -> None:
        nonlocal closed_before
        assert closed_before is not None
        while closed_before < k_target:
            k = closed_before
            for key, (_, k_exp) in list(first_seen.items()):
                if (k_exp == k and key not in terminal and key not in expired
                        and key not in retired_late):  # fmt: skip
                    expired.add(key)
                    c = counts.setdefault((key[0], k), {})
                    c["missing"] = c.get("missing", 0) + 1
            closed_before += 1

    for kind, data in inputs:
        if kind == "tick":
            if closed_before is None:
                closed_before = win(data - lat)
            close_through(win(data - lat))
            continue
        for e in data:
            if closed_before is None:
                closed_before = win(e.t - lat)
            key = (e.stream, e.request_id)
            if key in expired or key in retired_late:
                continue
            if key not in first_seen:
                if e.phase.terminal and win(e.t) < closed_before:
                    retired_late.add(key)  # late, and never seen: its later events change nothing
                    continue
                if win(e.t + timeout) < closed_before:
                    continue  # its timeout passed before it was first seen
                first_seen[key] = (e.t, max(win(e.t + timeout), closed_before))
            elif key not in terminal and e.t < first_seen[key][0]:
                # an earlier event delivered later: the expiry follows the earliest event
                k_new = max(win(e.t + timeout), closed_before)
                first_seen[key] = (e.t, min(k_new, first_seen[key][1]))
            if e.phase.terminal and key not in terminal:
                if win(e.t) < closed_before:
                    retired_late.add(key)  # late: retired, never reported missing
                    continue
                terminal[key] = e
                out = e.outcome
                assert out is not None
                c = counts.setdefault((e.stream, win(e.t)), {})
                c[out.value] = c.get(out.value, 0) + 1
    return counts


def fitted_detector():  # type: ignore[no-untyped-def]
    from sit.calibrate import DelayedQuantileTracker
    from sit.detector import Detector
    from sit.features import FeatureConfig
    from sit.labels import WindowClass, breach_indicator, window_classes
    from sit.models import SITForecast
    from sit.synthetic import SyntheticConfig, simulate
    from sit.windows import windows_from_requests

    def series(seed: int):  # type: ignore[no-untyped-def]
        r = simulate(SyntheticConfig(duration_s=1200.0, warmup_s=120.0), seed)
        return windows_from_requests(r.t_complete, r.latency, 10.0, t0=120.0, t1=1200.0)

    train = [series(s) for s in (1, 2)]
    slo = float(np.nanquantile(np.concatenate([s.quantile(0.95) for s in train]), 0.9))
    model = SITForecast(FeatureConfig(slo=slo, n_min=3), horizon=3, ridge_lambda=1.0)
    model.fit(train)
    cal = series(3)
    b, d = breach_indicator(cal.quantile(0.95), cal.n, slo, 3)
    sc = model.score_series(cal)[window_classes(b, d, 3) == WindowClass.NORMAL]
    tr = DelayedQuantileTracker(0.1)
    tr.fit(sc)
    return Detector(model, tr, slo=slo, n_min=3, horizon=3)
