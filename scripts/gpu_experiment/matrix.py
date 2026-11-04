"""The GPU study's experimental matrix and its counterbalanced run order (docs/GPU_EXPERIMENT.md).

    python scripts/gpu_experiment/matrix.py --out data/testbed/gpu-plan.json [--minimum]
    python scripts/gpu_experiment/matrix.py --print-commands --gpu-gib 80

Two engines x two models form four blocks. A block is one machine state (one engine process,
one model), so engines and models are never mixed inside a block. Every block holds:

- **Characterization cells** (one factor changed at a time from the baseline, 3 replicates each):
  steady load at two utilizations, a sinusoidal rate, production-arrival replay, sustained
  overload and recovery, long prompts, long outputs, a smaller batch limit, and a reduced
  KV-cache budget (GPU memory pressure through the engine's own allocation).
- **Detection cells** (the SIT protocol, as in Campaign B): runs with a seeded schedule of
  interference episodes of four kinds (CPU contention, memory-bandwidth contention, GPU compute
  from a co-located training job, GPU memory-bandwidth copies), split by time order into TRAIN
  (4 runs), CAL-A (2), CAL-B (2) and TEST (6).

Within a block, characterization cells are shuffled with a seeded generator and the detection runs
keep their time order, because the splits are defined by it. The order of blocks follows a
balanced Latin square over the four blocks, so each engine and model is run first equally often
across machines. A configuration that would barely fit in GPU memory is dropped (``fits``).
Nothing here has been run.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

try:
    from scripts.gpu_experiment.engines import MODELS, VERSIONS, EngineConfig, fits
except ImportError:  # run as a script
    from engines import MODELS, VERSIONS, EngineConfig, fits  # type: ignore[no-redef]

DURATION_S = 1200
CHARACTERIZATION = (
    ("steady-u60", {"load": "steady", "utilization": 0.60}),
    ("steady-u80", {"load": "steady", "utilization": 0.80}),
    ("sinusoid", {"load": "sinusoid", "utilization": 0.70, "period_s": 300}),
    ("replay-production", {"load": "replay", "source": "burstgpt-v2.0-file3", "utilization": 0.70}),
    ("overload-recovery", {"load": "step", "utilization": [0.6, 1.2, 0.6], "steps_s": [400, 300, 500]}),
    ("long-prompts", {"load": "steady", "utilization": 0.70, "prompt_scale": 4.0}),
    ("long-outputs", {"load": "steady", "utilization": 0.70, "output_scale": 4.0}),
    ("batch-limit-32", {"load": "steady", "utilization": 0.70, "max_num_seqs": 32}),
    ("kv-budget-half", {"load": "steady", "utilization": 0.70, "mem_fraction_scale": 0.5}),
)  # fmt: skip
DETECTION_SPLITS = (("train", 4), ("cal_a", 2), ("cal_b", 2), ("test", 6))
INTERFERENCE_KINDS = ("cpu", "membw", "gpu-train", "gpu-copy")
REPLICATES = 3
BLOCKS = [(e, m) for e in ("vllm", "sglang") for m in ("small", "large")]
LATIN = [[0, 1, 3, 2], [1, 2, 0, 3], [2, 3, 1, 0], [3, 0, 2, 1]]  # balanced for 4 treatments


def plan(machine: int = 0, gpu_gib: float = 80.0, minimum: bool = False, seed: int = 0) -> dict:
    rng = np.random.default_rng(seed + machine)
    order = [BLOCKS[i] for i in LATIN[machine % 4]]
    if minimum:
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
            cells = [c for c in cells if c[0] in ("steady-u60", "replay-production")][:2]
        for i in rng.permutation(len(cells)):
            name, cfg = cells[int(i)]
            mf = base.mem_fraction * float(cfg.get("mem_fraction_scale", 1.0))
            if not fits(model, gpu_gib, mf, kv_min_gib=1.0):
                dropped.append({"engine": engine, "model": model, "cell": name, "reason": "kv"})
                continue
            run_seed += 1
            runs.append({"block": b, "engine": engine, "model": model, "cell": name,
                         "split": "characterization", "seed": run_seed, **cfg})  # fmt: skip
        splits = DETECTION_SPLITS if not minimum else (("train", 1), ("cal_b", 1), ("test", 2))
        for split, n in splits:
            for _ in range(n):
                run_seed += 1
                runs.append({"block": b, "engine": engine, "model": model, "cell": "detection",
                             "split": split, "seed": run_seed, "load": "replay",
                             "source": "azure-2023-conv", "utilization": 0.70,
                             "interference": list(INTERFERENCE_KINDS)})  # fmt: skip
    for i, r in enumerate(runs):
        r["run_id"] = f"m{machine}-{i:03d}-{r['engine']}-{r['model']}-{r['cell']}"
        r["duration_s"] = DURATION_S
    hours = len(runs) * (DURATION_S + 300) / 3600  # +5 min server start and cool-down per run
    return {
        "status": "planned, not executed",
        "machine": machine,
        "gpu_gib": gpu_gib,
        "versions": VERSIONS,
        "models": MODELS,
        "runs": runs,
        "dropped": dropped,
        "gpu_hours": round(hours, 1),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--machine", type=int, default=0)
    ap.add_argument("--gpu-gib", type=float, default=80.0)
    ap.add_argument("--minimum", action="store_true")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--print-commands", action="store_true")
    a = ap.parse_args()
    p = plan(a.machine, a.gpu_gib, a.minimum)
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
