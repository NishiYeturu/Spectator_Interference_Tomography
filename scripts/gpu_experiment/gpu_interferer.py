"""GPU noisy neighbor: a co-located training job whose intensity follows a seeded schedule.

Two kinds of episode share the inference server's GPU (time-slicing, or MPS if enabled):

- ``gpu-train``: forward/backward/step of a small transformer (compute + memory traffic);
- ``gpu-copy``: repeated device-to-device copies of a 1 GiB tensor (memory bandwidth).

Intensity is a duty cycle over 50 ms periods, as in the CPU testbed, and the actual start and end
of every episode are logged with wall-clock times. Requires PyTorch with CUDA.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "cpu_testbed"))

from interferer import Episode, make_schedule  # noqa: E402

PERIOD_S = 0.05


def build_schedule(seed: int, duration_s: float, out: Path) -> list[Episode]:
    sched = make_schedule(seed, duration_s, kinds=("gpu-train", "gpu-copy"))
    out.write_text(json.dumps([e.__dict__ for e in sched], indent=1))
    return sched


def run(schedule: list[Episode], t0: float, duration_s: float, log_path: Path) -> None:
    import torch  # imported here so the CPU-only analysis never needs it

    dev = torch.device("cuda")
    model = torch.nn.TransformerEncoder(
        torch.nn.TransformerEncoderLayer(d_model=1024, nhead=16, batch_first=True), num_layers=6
    ).to(dev)
    opt = torch.optim.AdamW(model.parameters(), lr=1e-4)
    x = torch.randn(16, 256, 1024, device=dev)
    big = torch.empty(256 * 1024 * 1024, dtype=torch.float32, device=dev)  # 1 GiB
    big2 = torch.empty_like(big)
    active: dict[int, bool] = {}
    with open(log_path, "w") as log:
        while True:
            now = time.time()
            rel = now - t0
            if rel >= duration_s:
                break
            level = {"gpu-train": 0.0, "gpu-copy": 0.0}
            for i, ep in enumerate(schedule):
                lv = ep.level(rel)
                level[ep.kind] = max(level[ep.kind], lv)
                on = lv > 0
                if on != active.get(i, False):
                    log.write(
                        json.dumps(
                            {
                                "event": "start" if on else "end",
                                "episode": i,
                                "wall": now,
                                "rel": rel,
                                **ep.__dict__,
                            }
                        )
                        + "\n"
                    )
                    log.flush()
                    active[i] = on
            busy = max(level.values()) * PERIOD_S
            kind = max(level, key=lambda k: level[k])
            t_start = time.perf_counter()
            while busy > 0 and time.perf_counter() - t_start < busy:
                if kind == "gpu-train":
                    opt.zero_grad(set_to_none=True)
                    model(x).float().pow(2).mean().backward()
                    opt.step()
                else:
                    big2.copy_(big)
                    big.copy_(big2)
                torch.cuda.synchronize()
            rest = PERIOD_S - (time.perf_counter() - t_start)
            if rest > 0:
                time.sleep(rest)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--seed", type=int, required=True)
    ap.add_argument("--t-load-start", type=float, required=True)
    ap.add_argument("--duration", type=float, required=True)
    ap.add_argument("--schedule-out", help="draw a schedule from the seed and save it here")
    ap.add_argument("--schedule", help="run this saved schedule instead (run_cell.py)")
    ap.add_argument("--log", required=True)
    a = ap.parse_args()
    if a.schedule:
        sched = [Episode(**e) for e in json.loads(Path(a.schedule).read_text())]
    elif a.schedule_out:
        sched = build_schedule(a.seed, a.duration, Path(a.schedule_out))
    else:
        ap.error("one of --schedule or --schedule-out is required")
    run(sched, a.t_load_start, a.duration, Path(a.log))


if __name__ == "__main__":
    main()
