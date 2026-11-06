"""The GPU study's experimental matrix and its counterbalanced run order (docs/GPU_EXPERIMENT.md).

    python scripts/gpu_experiment/matrix.py --out data/testbed/gpu-plan.json [--minimum]
    python scripts/gpu_experiment/matrix.py --print-commands --gpu-gib 80
    python scripts/gpu_experiment/matrix.py --dry-run --out /tmp/gpu-dry/gpu-plan.json

Two engines x two models form four blocks. A block is the set of consecutive runs of one engine
with one model, so engines and models are never mixed inside a block. Every run starts a fresh
engine process (``engines.LIFECYCLE``: start, health, warm-up, settle, run, stop), so runs do not
share cache, allocator or scheduler state, and the run order inside a block cannot leak from one
run into the next. Every block holds:

- **Characterization cells**, one factor changed at a time from the baseline (Azure conversation
  arrivals at 70% of the engine's measured capacity), 3 replicates each: steady load at 60% and
  80%; a sinusoidal rate (70% +/- 20%, 300 s period); production arrivals (BurstGPT) at 70%;
  overload and recovery (60%, then 120% for 300 s, then 60%); four-times longer prompts; four-times
  longer outputs; a batch limit of 32; and half the KV-cache budget.
- **Detection cells** (the SIT protocol, as in Campaign B): Azure conversation arrivals at 70% with
  a seeded schedule of interference episodes of four kinds (CPU contention, memory-bandwidth
  contention, GPU compute from a co-located training job, GPU memory-bandwidth copies), split by
  time order into TRAIN (4 runs), CAL-A (2), CAL-B (2) and TEST (6).

Every cell names its arrival ``source`` and rate ``profile`` explicitly (``arrivals.py``), and every
cell is validated here, so a malformed treatment fails when the plan is made, not during a run.
Within a block, characterization cells are shuffled with a seeded generator and the detection runs
keep their time order, because the splits are defined by it. The order of blocks follows a
balanced Latin square over the four blocks, so each engine and model is run first equally often
across machines. A configuration that would barely fit in GPU memory is dropped (``fits``).
Nothing here has been run on a GPU.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import numpy as np

try:
    from scripts.gpu_experiment.arrivals import profile_from_cell
    from scripts.gpu_experiment.engines import (
        LIFECYCLE,
        MODELS,
        OVERHEAD_S,
        VERSIONS,
        EngineConfig,
        fits,
    )
except ImportError:  # run as a script
    from arrivals import profile_from_cell  # type: ignore[no-redef]
    from engines import (  # type: ignore[no-redef]
        LIFECYCLE,
        MODELS,
        OVERHEAD_S,
        VERSIONS,
        EngineConfig,
        fits,
    )

DURATION_S = 1200
#: Seconds the serving host keeps running after the load ends (the client timeout, two hosts).
DRAIN_S = 122
AZURE = "azure-2023-conv"
BURSTGPT = "burstgpt-v2.0-file3"
BASE = {"source": AZURE, "profile": "steady", "utilization": 0.70}
CHARACTERIZATION: tuple[tuple[str, dict[str, Any]], ...] = (
    ("steady-u60", {**BASE, "utilization": 0.60}),
    ("steady-u80", {**BASE, "utilization": 0.80}),
    ("sinusoid", {**BASE, "profile": "sinusoid", "amplitude": 0.20, "period_s": 300}),
    ("replay-production", {**BASE, "source": BURSTGPT}),
    ("overload-recovery", {**BASE, "profile": "step", "utilization": [0.6, 1.2, 0.6],
                           "steps_s": [400, 300, 500]}),
    ("long-prompts", {**BASE, "prompt_scale": 4.0}),
    ("long-outputs", {**BASE, "output_scale": 4.0}),
    ("batch-limit-32", {**BASE, "max_num_seqs": 32}),
    ("kv-budget-half", {**BASE, "mem_fraction_scale": 0.5}),
)  # fmt: skip
DETECTION_SPLITS = (("train", 4), ("cal_a", 2), ("cal_b", 2), ("test", 6))
INTERFERENCE_KINDS = ("cpu", "membw", "gpu-train", "gpu-copy")
KNOWN_KINDS = {*INTERFERENCE_KINDS, "fake-slow"}
REPLICATES = 3
BLOCKS = [(e, m) for e in ("vllm", "sglang") for m in ("small", "large")]
LATIN = [[0, 1, 3, 2], [1, 2, 0, 3], [2, 3, 1, 0], [3, 0, 2, 1]]  # balanced for 4 treatments


def _scale_cell(cfg: dict[str, Any], s: float) -> dict[str, Any]:
    """Time-scaled copy of a cell (dry runs): every duration, period and step shrinks by ``s``."""
    out = dict(cfg)
    if "period_s" in out:
        out["period_s"] = out["period_s"] * s
    if "steps_s" in out:
        out["steps_s"] = [x * s for x in out["steps_s"]]
    return out


def validate(run: dict[str, Any]) -> None:
    """Fail loudly on a malformed cell (``ValueError``)."""
    profile_from_cell(run)
    bad = set(run.get("interference", ())) - KNOWN_KINDS
    if bad:
        raise ValueError(f"run {run.get('run_id')}: unknown interference kinds {sorted(bad)}")
    if run["engine"] not in (*{e for e, _ in BLOCKS}, "fake") or run["model"] not in MODELS:
        raise ValueError(f"run {run.get('run_id')}: unknown engine or model")
    if run["split"] not in ("characterization", "train", "cal_a", "cal_b", "test"):
        raise ValueError(f"run {run.get('run_id')}: unknown split {run['split']!r}")


MINIMUM_SPLITS = (("train", 1), ("cal_a", 1), ("cal_b", 1), ("test", 1))
#: The minimal viable study of docs/PROTOCOL_GPU_PILOT.md: one block, repeated steady runs, the
#: two time-varying profiles once each, and a detection campaign with repeated TRAIN and TEST runs.
VIABLE_CELLS = ("steady-u60", "steady-u60", "steady-u60", "sinusoid", "overload-recovery")
VIABLE_SPLITS = (("train", 2), ("cal_a", 1), ("cal_b", 1), ("test", 3))


def plan(
    machine: int = 0, gpu_gib: float = 80.0, minimum: bool = False, seed: int = 0,
    viable: bool = False,
) -> dict:  # fmt: skip
    """The full matrix, or one of two single-block tiers: ``minimum`` (a 6-run pipeline pilot)
    and ``viable`` (the 12-run minimal viable study)."""
    if minimum and viable:
        raise ValueError("choose at most one of minimum and viable")
    rng = np.random.default_rng(seed + machine)
    order = [BLOCKS[i] for i in LATIN[machine % 4]]
    if minimum or viable:
        order = [("vllm", "small")]
    runs, dropped = [], []
    run_seed = 1000 * (machine + 1)
    for b, (engine, model) in enumerate(order):
        base = EngineConfig(engine, model)
        if not fits(model, gpu_gib, base.mem_fraction):
            dropped.append({"engine": engine, "model": model, "reason": "does not fit"})
            continue
        cells = [(name, cfg) for name, cfg in CHARACTERIZATION for _ in range(REPLICATES)]
        if minimum:
            # one replicate each of the steady baseline and the production replay
            cells = [
                next(c for c in cells if c[0] == n) for n in ("steady-u60", "replay-production")
            ]
        if viable:
            cells = [next(c for c in cells if c[0] == n) for n in VIABLE_CELLS]
        for i in rng.permutation(len(cells)):
            name, cfg = cells[int(i)]
            mf = base.mem_fraction * float(cfg.get("mem_fraction_scale", 1.0))
            if not fits(model, gpu_gib, mf, kv_min_gib=1.0):
                dropped.append({"engine": engine, "model": model, "cell": name, "reason": "kv"})
                continue
            run_seed += 1
            runs.append({"block": b, "engine": engine, "model": model, "cell": name,
                         "split": "characterization", "seed": run_seed, **cfg})  # fmt: skip
        # The minimum plan is a pilot of the pipeline on a real engine, not a powered study, but
        # it keeps one run in every split: the analysis selects configurations on CAL-A and
        # refuses to run without it (experiments/evaluate.py, select).
        splits = MINIMUM_SPLITS if minimum else VIABLE_SPLITS if viable else DETECTION_SPLITS
        for split, n in splits:
            for _ in range(n):
                run_seed += 1
                runs.append({"block": b, "engine": engine, "model": model, "cell": "detection",
                             "split": split, "seed": run_seed, **BASE,
                             "interference": list(INTERFERENCE_KINDS)})  # fmt: skip
    tier = "minimum" if minimum else "viable" if viable else "full"
    out = _finish(runs, machine, gpu_gib, dropped, "planned, not executed")
    out["tier"] = tier
    return out


def dry_run_plan(time_scale: float = 1 / 40, capacity_rps: float = 160.0) -> dict:
    """A plan for the CPU stand-in engine that exercises every load profile and the detection
    protocol end to end (``dry_run.py``). Its latencies measure nothing."""
    s = time_scale
    fake = {"base_ms": 20.0, "itl_ms": 2.0, "slowdown_max": 5.0}  # batch limit: max_num_seqs
    common = {"block": 0, "engine": "fake", "model": "small", "time_scale": s, "max_out": 8,
              "fake_engine": fake}  # fmt: skip
    runs: list[dict[str, Any]] = []
    seed = 9000
    for name in ("sinusoid", "overload-recovery", "replay-production"):
        cfg = _scale_cell(dict(CHARACTERIZATION)[name], s)
        if name == "replay-production":
            cfg["replay_start_day"] = 0
        seed += 1
        runs.append({**common, "cell": name, "split": "characterization", "seed": seed, **cfg})
    for split in ("train", "cal_a", "cal_b", "test"):
        seed += 1
        runs.append({**common, "cell": "detection", "split": split, "seed": seed, **BASE,
                     "interference": ["fake-slow"]})  # fmt: skip
    p = _finish(runs, 0, 0.0, [], "dry run on the CPU stand-in engine; not a GPU experiment", s)
    p["dry_run_capacity_rps"] = capacity_rps
    return p


def _finish(
    runs: list[dict[str, Any]], machine: int, gpu_gib: float, dropped: list, status: str,
    time_scale: float = 1.0,
) -> dict:  # fmt: skip
    for i, r in enumerate(runs):
        r["run_id"] = f"m{machine}-{i:03d}-{r['engine']}-{r['model']}-{r['cell']}"
        r["duration_s"] = DURATION_S * time_scale
        r["lifecycle"] = LIFECYCLE
        validate(r)
    per_run = [r["duration_s"] + OVERHEAD_S[r["engine"]] + DRAIN_S * time_scale for r in runs]
    return {
        "status": status,
        "machine": machine,
        "gpu_gib": gpu_gib,
        "versions": VERSIONS,
        "models": MODELS,
        "lifecycle": LIFECYCLE,
        "overhead_s_per_run": {e: OVERHEAD_S[e] for e in sorted({r["engine"] for r in runs})},
        "runs": runs,
        "dropped": dropped,
        "gpu_hours": round(sum(per_run) / 3600, 1),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--machine", type=int, default=0)
    ap.add_argument("--gpu-gib", type=float, default=80.0)
    tier = ap.add_mutually_exclusive_group()
    tier.add_argument("--minimum", action="store_true", help="6-run pipeline pilot, one block")
    tier.add_argument("--viable", action="store_true", help="12-run minimal viable study")
    ap.add_argument("--dry-run", action="store_true", help="the fake-engine plan (dry_run.py)")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--print-commands", action="store_true")
    a = ap.parse_args()
    p = dry_run_plan() if a.dry_run else plan(a.machine, a.gpu_gib, a.minimum, viable=a.viable)
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(json.dumps(p, indent=1))
    if a.print_commands:
        for r in p["runs"]:
            ec = EngineConfig(r["engine"], r["model"], max_num_seqs=int(r.get("max_num_seqs", 256)))
            print(" ".join(ec.command()))
            print(
                f"python scripts/gpu_experiment/run_cell.py --plan PLAN.json --run-id {r['run_id']}"
            )
    print(f"{len(p['runs'])} runs, about {p['gpu_hours']} GPU-hours; dropped: {p['dropped']}")


if __name__ == "__main__":
    main()
