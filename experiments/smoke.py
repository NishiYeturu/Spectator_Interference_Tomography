"""Smoke reproduction (`make reproduce-smoke`): the whole pipeline on small synthetic data.

Simulates labeled synthetic serving runs, splits them as the protocol does (train / cal-a /
cal-b / test), selects, calibrates and tests three detectors with every calibration rule, and
prints a summary. Runs in well under a minute; it checks the plumbing, not the paper's claims.
All numbers it prints are SYNTHETIC.
"""

from __future__ import annotations

import time

from experiments.data import WIDTH_S, Run
from experiments.evaluate import Splits, evaluate, slo_rule
from experiments.registry import BY_NAME, RULES
from sit.synthetic import SyntheticConfig, simulate
from sit.windows import windows_from_requests


def _run(seed: int, split: str) -> Run:
    cfg = SyntheticConfig(duration_s=1200.0, warmup_s=150.0, rate=6.0, episodes_per_hour=12.0)
    r = simulate(cfg, seed)
    s = windows_from_requests(
        r.t_complete, r.latency, WIDTH_S, t0=150.0, t1=1200.0, run_id=f"syn-{seed}"
    )
    eps = [
        {"start": e.start_s - 150.0, "end": e.end_s - 150.0, "kind": "synthetic"}
        for e in r.episodes
    ]
    return Run(f"syn-{seed}", split, "synthetic", s, eps)


def main() -> None:
    t0 = time.time()
    layout = [
        ("train", range(0, 4)),
        ("cal_a", range(10, 12)),
        ("cal_b", range(20, 22)),
        ("test", range(30, 34)),
    ]
    runs = [_run(seed, split) for split, seeds in layout for seed in seeds]
    splits = Splits.from_runs(runs, {k: k for k, _ in layout})
    slo = slo_rule(splits.train)
    methods = [BY_NAME[m] for m in ("sit-forecast", "sit-level", "cusum")]
    res = evaluate(methods, splits, slo, (0.05,), RULES, tag="smoke-synthetic")
    runs_df = res.frames()["runs"]
    if runs_df.empty:
        raise SystemExit("smoke: no results produced")
    agg = runs_df.groupby(["method", "rule"]).agg(
        fa=("fa_count", "sum"),
        normal=("n_normal", "sum"),
        det=("early_detected", "sum"),
        eligible=("n_eligible", "sum"),
    )
    agg["fa_rate"] = agg["fa"] / agg["normal"]
    agg["early_recall"] = agg["det"] / agg["eligible"].clip(lower=1)
    print(f"SYNTHETIC smoke run: SLO {slo:.3f}s, {len(runs)} runs, {time.time() - t0:.1f}s")
    print(agg.round(3).to_string())
    print("smoke ok")


if __name__ == "__main__":
    main()
