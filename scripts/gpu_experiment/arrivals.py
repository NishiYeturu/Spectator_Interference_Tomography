"""Arrival processes and request plans for the GPU study: one source and one rate profile per cell.

A cell's arrivals combine two independent choices, so each characterization cell changes one
factor at a time:

- **source**, whose inter-arrival pattern and token counts are replayed:
  ``azure-2023-conv`` (the Azure LLM inference trace the CPU testbed replays) or
  ``burstgpt-v2.0-file3`` (production arrivals, BurstGPT Mode B, ``replay_plan.py``).
- **profile**, the mean request rate over time as a multiple of the engine's measured capacity C:
  ``steady`` (``C * utilization``), ``sinusoid``
  (``C * (utilization + amplitude * sin(2 pi t / period_s))``) or ``step`` (``C * utilization[i]``
  for ``steps_s[i]`` seconds, in order).

The source's arrivals are drawn with the run's mean rate and then time-changed so that the expected
number of arrivals by time t is the profile's cumulative rate Lambda(t): the k-th arrival at
operational time u_k in [0, 1) is sent at Lambda^{-1}(u_k Lambda(D)), where D is the run's duration.
The source's burstiness is therefore kept in operational time, and a steady profile leaves the
arrivals unchanged. A plan depends only on the cell, the capacity and the seed, never on anything
measured during a run, so the arrivals cannot depend on the detector's outcomes.

Malformed or unknown configurations raise ``ValueError``; nothing falls back to a default.
"""

from __future__ import annotations

import json
import math
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]

SOURCES = ("azure-2023-conv", "burstgpt-v2.0-file3")
PROFILES = ("steady", "sinusoid", "step")
#: Engine-side limits on request sizes (tokens); capped requests are counted in the plan record.
CAPS = {"n_in": 4096, "n_out": 1024}
#: Keys a cell may carry; anything else is a typo and is refused.
CELL_KEYS = {
    "run_id", "block", "engine", "model", "cell", "split", "seed", "duration_s", "source",
    "profile", "utilization", "amplitude", "period_s", "steps_s", "prompt_scale", "output_scale",
    "max_in", "max_out", "max_num_seqs", "mem_fraction_scale", "interference", "time_scale",
    "lifecycle", "fake_engine", "replay_start_day",
}  # fmt: skip


@dataclass(frozen=True)
class Profile:
    """The planned mean arrival rate over a run, in units of the engine's capacity."""

    kind: str
    utilization: tuple[float, ...]
    duration_s: float
    amplitude: float = 0.0
    period_s: float = 0.0
    steps_s: tuple[float, ...] = ()

    def _edges(self) -> np.ndarray:
        return np.concatenate([[0.0], np.cumsum(self.steps_s)])

    def rate(self, t: np.ndarray | float, capacity: float) -> np.ndarray:
        """Planned arrivals per second at time(s) ``t`` (seconds after the load start)."""
        t = np.asarray(t, dtype=float)
        if self.kind == "steady":
            return np.full_like(t, capacity * self.utilization[0])
        if self.kind == "sinusoid":
            u = self.utilization[0] + self.amplitude * np.sin(2 * np.pi * t / self.period_s)
            return capacity * u
        idx = np.clip(np.searchsorted(self._edges(), t, side="right") - 1, 0, len(self.steps_s) - 1)
        return capacity * np.asarray(self.utilization)[idx]

    def cumulative(self, t: np.ndarray | float, capacity: float) -> np.ndarray:
        """Expected number of arrivals in ``[0, t]`` (Lambda)."""
        t = np.asarray(t, dtype=float)
        if self.kind == "steady":
            return capacity * self.utilization[0] * t
        if self.kind == "sinusoid":
            w = 2 * np.pi / self.period_s
            return capacity * (self.utilization[0] * t + self.amplitude / w * (1 - np.cos(w * t)))
        edges = self._edges()
        u = np.asarray(self.utilization)
        lam_edges = np.concatenate([[0.0], np.cumsum(u * np.diff(edges))]) * capacity
        return np.interp(t, edges, lam_edges)  # exact: Lambda is piecewise linear

    def inverse(self, y: np.ndarray, capacity: float) -> np.ndarray:
        """Lambda^{-1}(y) for y in [0, Lambda(D)]; exact for steady and step profiles, and refined
        by Newton steps to round-off for the sinusoid (the rate is bounded away from zero)."""
        y = np.asarray(y, dtype=float)
        if self.kind == "steady":
            return y / (capacity * self.utilization[0])
        if self.kind == "step":
            edges = self._edges()
            return np.interp(y, self.cumulative(edges, capacity), edges)
        grid = np.linspace(0.0, self.duration_s, max(int(self.duration_s * 20), 2001))
        t = np.interp(y, self.cumulative(grid, capacity), grid)
        for _ in range(4):
            t = t - (self.cumulative(t, capacity) - y) / self.rate(t, capacity)
        return np.clip(t, 0.0, self.duration_s)

    def as_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"kind": self.kind, "utilization": list(self.utilization)}
        if self.kind == "sinusoid":
            d.update(amplitude=self.amplitude, period_s=self.period_s)
        if self.kind == "step":
            d["steps_s"] = list(self.steps_s)
        return d


def _num(cell: dict[str, Any], key: str) -> float:
    v = cell.get(key)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)):
        raise ValueError(
            f"cell {cell.get('cell', '?')!r}: {key} must be a finite number, got {v!r}"
        )
    return float(v)


def profile_from_cell(cell: dict[str, Any]) -> Profile:
    """The cell's rate profile, after checking every field it needs (``ValueError`` otherwise)."""
    unknown = set(cell) - CELL_KEYS
    if unknown:
        raise ValueError(f"cell {cell.get('cell', '?')!r}: unknown keys {sorted(unknown)}")
    kind = cell.get("profile")
    if kind not in PROFILES:
        raise ValueError(f"cell {cell.get('cell', '?')!r}: profile must be one of {PROFILES}")
    if cell.get("source") not in SOURCES:
        raise ValueError(f"cell {cell.get('cell', '?')!r}: source must be one of {SOURCES}")
    dur = _num(cell, "duration_s")
    if dur <= 0:
        raise ValueError("duration_s must be positive")
    util = cell.get("utilization")
    if kind == "step":
        steps = cell.get("steps_s")
        if not isinstance(util, list) or not isinstance(steps, list) or len(util) != len(steps):
            raise ValueError("a step profile needs utilization and steps_s lists of equal length")
        if not util or any(isinstance(x, bool) or not isinstance(x, (int, float)) for x in util):
            raise ValueError("step utilizations must be numbers")
        if any(float(x) <= 0 for x in util) or any(float(s) <= 0 for s in steps):
            raise ValueError("step utilizations and durations must be positive")
        if not math.isclose(float(sum(steps)), dur, rel_tol=0, abs_tol=1e-9):
            raise ValueError(f"steps_s sum to {sum(steps)} s, not the run's {dur} s")
        return Profile("step", tuple(float(x) for x in util), dur, steps_s=tuple(map(float, steps)))
    if isinstance(util, list):
        raise ValueError(f"a {kind} profile needs one utilization, got a list (use profile 'step')")
    u = _num(cell, "utilization")
    if u <= 0:
        raise ValueError("utilization must be positive")
    if kind == "steady":
        for k in ("amplitude", "period_s", "steps_s"):
            if k in cell:
                raise ValueError(f"a steady profile takes no {k}")
        return Profile("steady", (u,), dur)
    a, p = _num(cell, "amplitude"), _num(cell, "period_s")
    if not 0 < a < u:
        raise ValueError("a sinusoid needs 0 < amplitude < utilization (the rate stays positive)")
    if p <= 0 or not math.isclose(dur / p, round(dur / p), abs_tol=1e-9):
        raise ValueError("a sinusoid's duration must be a whole number of periods (exact mean)")
    return Profile("sinusoid", (u,), dur, amplitude=a, period_s=p)


def _base_azure(n: int, dur: float, seed: int) -> tuple[np.ndarray, np.ndarray, np.ndarray, dict]:
    sys.path.insert(0, str(HERE.parent / "cpu_testbed"))
    from workload import build_requests

    reqs = build_requests("conv", dur, n / dur, seed, 1.0, 1, 10**9, 1, 10**9)  # no clipping here
    u = np.array([r.t_offset for r in reqs]) / dur
    info = {"segment": "seeded start in the 2023 conversation trace, uniformly rescaled"}
    return u, np.array([r.n_in for r in reqs]), np.array([r.n_out for r in reqs]), info


def _base_burstgpt(
    n: int, dur: float, seed: int, csv_path: Path | None, start_day: float | None
) -> tuple[np.ndarray, np.ndarray, np.ndarray, dict]:
    import pandas as pd

    sys.path.insert(0, str(HERE))
    from replay_plan import build

    path = csv_path or Path(
        os.environ.get(
            "SIT_BURSTGPT_CSV", str(REPO / "data" / "external" / "burstgpt" / "BurstGPT_3.csv")
        )
    )
    df = pd.read_csv(path, usecols=["Timestamp", "Model", "Request tokens", "Response tokens"])
    if start_day is None:
        start_day = 77 + seed % 33  # a TEST-period day of the observational study
    plan, tr = build(
        df.sort_values("Timestamp", kind="stable"), start_day, dur, n / dur, 10**9, 10**9
    )
    tr = {**tr, "csv": path.name, "start_day": start_day}
    u = np.array([p["t_offset"] for p in plan]) / dur
    return u, np.array([p["n_in"] for p in plan]), np.array([p["n_out"] for p in plan]), tr


def build_plan(
    cell: dict[str, Any], capacity_rps: float, burstgpt_csv: Path | None = None
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The cell's request plan (time order) and a record of how it was made."""
    if not (isinstance(capacity_rps, (int, float)) and capacity_rps > 0):
        raise ValueError("capacity_rps must be positive")
    prof = profile_from_cell(cell)
    dur, seed = prof.duration_s, int(cell["seed"])
    expected = float(prof.cumulative(dur, capacity_rps))
    n = max(round(expected), 1)
    if cell["source"] == "azure-2023-conv":
        u, n_in, n_out, info = _base_azure(n, dur, seed)
    else:
        day = cell.get("replay_start_day")
        u, n_in, n_out, info = _base_burstgpt(n, dur, seed, burstgpt_csv, day)
    if len(u) != n or np.any(np.diff(u) < 0) or u[0] < 0 or u[-1] >= 1:
        raise RuntimeError("base arrivals are not n ordered operational times in [0, 1)")
    t = u * dur if prof.kind == "steady" else prof.inverse(u * expected, capacity_rps)
    s_in, s_out = float(cell.get("prompt_scale", 1.0)), float(cell.get("output_scale", 1.0))
    if s_in <= 0 or s_out <= 0:
        raise ValueError("prompt_scale and output_scale must be positive")
    max_in = int(cell.get("max_in", CAPS["n_in"]))
    max_out = int(cell.get("max_out", CAPS["n_out"]))
    raw_in = np.rint(n_in * s_in)
    raw_out = np.rint(n_out * s_out)
    plan = [
        {"rid": k, "t_offset": float(t[k]), "n_in": int(min(max(raw_in[k], 1), max_in)),
         "n_out": int(min(max(raw_out[k], 1), max_out))}
        for k in range(n)
    ]  # fmt: skip
    record = {
        "duration_s": dur,
        "source": cell["source"],
        "source_segment": info,
        "profile": prof.as_dict(),
        "capacity_rps": capacity_rps,
        "mean_rate_rps": expected / dur,
        "expected_requests": expected,
        "requests": n,
        "time_change": "identity" if prof.kind == "steady" else "Lambda^{-1}(u * Lambda(D))",
        "seed": seed,
        "prompt_scale": s_in,
        "output_scale": s_out,
        "caps": {"n_in": max_in, "n_out": max_out},
        "capped_in": int((raw_in > max_in).sum()),
        "capped_out": int((raw_out > max_out).sum()),
        "floored_to_one": int(((raw_in < 1) | (raw_out < 1)).sum()),
    }
    return plan, record


def offered_load(
    plan: list[dict[str, Any]], prof: Profile, capacity_rps: float, width_s: float
) -> list[dict[str, float]]:
    """Planned and target arrivals per window (written beside the plan as ``offered_load.csv``)."""
    edges = np.arange(0.0, prof.duration_s + 1e-9, width_s)
    if edges[-1] < prof.duration_s:
        edges = np.append(edges, prof.duration_s)
    t = np.array([p["t_offset"] for p in plan])
    tin = np.array([p["n_in"] for p in plan])
    tout = np.array([p["n_out"] for p in plan])
    lam = prof.cumulative(edges, capacity_rps)
    rows = []
    for i in range(len(edges) - 1):
        m = (t >= edges[i]) & (t < edges[i + 1])
        rows.append(
            {
                "t_start_s": float(edges[i]),
                "t_end_s": float(edges[i + 1]),
                "target_requests": float(lam[i + 1] - lam[i]),
                "planned_requests": int(m.sum()),
                "planned_in_tokens": int(tin[m].sum()),
                "planned_out_tokens": int(tout[m].sum()),
            }
        )
    return rows


def save_plan(
    plan: list[dict[str, Any]],
    record: dict[str, Any],
    cell: dict[str, Any],
    out_dir: Path,
    window_s: float,
) -> None:
    """``requests_plan.jsonl``, ``plan_record.json`` and ``offered_load.csv`` in ``out_dir``."""
    import csv

    (out_dir / "requests_plan.jsonl").write_text("\n".join(json.dumps(r) for r in plan) + "\n")
    (out_dir / "plan_record.json").write_text(json.dumps(record, indent=1))
    rows = offered_load(plan, profile_from_cell(cell), float(record["capacity_rps"]), window_s)
    with open(out_dir / "offered_load.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
