"""Was the planned treatment delivered? Sends per window against the plan (treatment fidelity).

An open-loop load generator can fall behind its schedule when its host is busy (for example at
overload, with many streams open on one event loop), and then a run does not apply the load its
cell names. Every run's manifest records this check (``run_cell.py``); a run whose sends miss the
plan in more than 5% of its windows, or that did not send every planned request, is marked
``treatment_not_realized`` and excluded by the loader like any other excluded run, to be re-run
with the same seed (``experiments/data.py``, ``docs/PROTOCOL_GPU_PILOT.md``).

A window's sends are "within tolerance" when they differ from the planned count by at most
``max(2, 5%)`` of it. The per-phase rates of step and sinusoid profiles are reported as well.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

import numpy as np

FIDELITY_MIN = 0.95  #: share of windows within tolerance for the treatment to count as delivered


def treatment_fidelity(run_dir: Path, t0: float) -> dict[str, Any]:
    """Compare the sends recorded in ``requests.csv`` with ``offered_load.csv`` and the profile in
    ``plan_record.json`` of one run folder; ``t0`` is the run's load start (wall clock)."""
    planned = list(csv.DictReader((run_dir / "offered_load.csv").open()))
    rows = list(csv.DictReader((run_dir / "requests.csv").open()))
    sent = np.array([float(r["t_send"]) - t0 for r in rows if r["status"] != "not_sent"])
    edges = [float(p["t_start_s"]) for p in planned] + [float(planned[-1]["t_end_s"])]
    actual, _ = np.histogram(sent, bins=edges)
    plan_n = np.array([int(p["planned_requests"]) for p in planned])
    target = np.array([float(p["target_requests"]) for p in planned])
    tol = np.maximum(2, 0.05 * plan_n)
    delay = np.array([float(r["sched_delay_ms"]) for r in rows if r["status"] != "not_sent"])
    rec = json.loads((run_dir / "plan_record.json").read_text())
    prof, cap, dur = rec["profile"], float(rec["capacity_rps"]), float(rec["duration_s"])
    phases: list[dict[str, float]] = []
    if prof["kind"] == "step":  # the realized rate in every phase against the planned one
        lo = 0.0
        for u, length in zip(prof["utilization"], prof["steps_s"], strict=True):
            n = int(((sent >= lo) & (sent < lo + length)).sum())
            phases.append({"target_rps": u * cap, "sent_rps": n / length})
            lo += length
    elif prof["kind"] == "sinusoid":  # eight phase bins pooled over all periods
        per, u0, amp = prof["period_s"], prof["utilization"][0], prof["amplitude"]
        ph = (sent % per) / per
        for k in range(8):
            a, b = k / 8, (k + 1) / 8
            mean_u = u0 + amp * (np.cos(2 * np.pi * a) - np.cos(2 * np.pi * b)) / (2 * np.pi / 8)
            n = int(((ph >= a) & (ph < b)).sum())
            phases.append({"target_rps": mean_u * cap, "sent_rps": n / (dur / 8)})
    worst = max((abs(p["sent_rps"] / p["target_rps"] - 1) for p in phases), default=None)
    within = np.abs(actual - plan_n) <= tol
    share = float(np.mean(within)) if len(within) else 0.0
    out_of_tol = [{"window": int(i), "planned": int(plan_n[i]), "sent": int(actual[i])}
                  for i in np.nonzero(~within)[0][:20]]  # fmt: skip
    return {
        "profile": prof["kind"],
        "phases": phases,
        "phase_max_rel_error": worst,
        "planned": int(plan_n.sum()),
        "sent": len(sent),
        "windows": len(plan_n),
        "windows_within_tolerance": share,
        "windows_out_of_tolerance": out_of_tol,
        "planned_vs_target_corr": float(np.corrcoef(plan_n, target)[0, 1])
        if np.std(target) > 0
        else None,
        "sched_delay_p99_ms": float(np.percentile(delay, 99)) if delay.size else None,
        "sched_delay_max_ms": float(delay.max()) if delay.size else None,
        "statuses": {s: sum(r["status"] == s for r in rows) for s in {r["status"] for r in rows}},
        "realized": share >= FIDELITY_MIN and len(sent) == int(plan_n.sum()),
    }


def not_realized_reason(fid: dict[str, Any]) -> str | None:
    """The manifest's ``treatment_not_realized`` text, or None when the treatment was delivered."""
    if fid["realized"]:
        return None
    parts = []
    if fid["windows_within_tolerance"] < FIDELITY_MIN:
        parts.append(f"{fid['windows_within_tolerance']:.1%} of {fid['windows']} windows within "
                     f"tolerance (needs {FIDELITY_MIN:.0%}); worst send delay "
                     f"{fid['sched_delay_max_ms']:.0f} ms")  # fmt: skip
    if fid["sent"] != fid["planned"]:
        parts.append(f"{fid['sent']} of {fid['planned']} planned requests sent")
    return "; ".join(parts) + "; re-run with the same seed"
