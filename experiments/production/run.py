"""Evaluate SIT on production latency traces (docs/PROTOCOL_P.md).

    python -m experiments.production.run freeinference --rehearsal   # dev weeks only
    python -m experiments.production.run freeinference --test        # the registered run, once

Each analysed (model, provider) stratum is evaluated on its own, exactly like a testbed campaign:
models fit on TRAIN, configurations selected on CAL-A, thresholds calibrated on CAL-B, detectors
run on TEST, one run per UTC day. ``--rehearsal`` replaces TEST by CAL-B (in-sample, development
weeks only) to exercise the whole pipeline and time it before the TEST weeks are read; its numbers
are not results. ``--width`` other than the primary 300 s is the registered sensitivity analysis.
"""

from __future__ import annotations

import argparse
import json
import time
from typing import Any

from experiments.data import HORIZON, N_MIN, REPO, Run
from experiments.evaluate import Splits, evaluate, slo_rule
from experiments.production import freeinference as fi
from experiments.registry import ALPHAS, METHODS, RULES
from experiments.run_eval import save

OUT = REPO / "results" / "production"
#: Strata registered in PROTOCOL_P section 4 (development-period traffic rule).
FI_STRATA = (
    ("deepseek-v4-flash", "A"),
    ("glm-5.1", "B"),
    ("glm-5.2", "B"),
    ("minimax-m3", "C"),
)
KEEP_WINDOWS = ("sit-forecast", "sit-level", "sit-spread", "static")


def _split_counts(runs: list[Run]) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}
    for s in ("train", "cal_a", "cal_b", "test"):
        rs = [r for r in runs if r.split == s]
        out[s] = {
            "days": len(rs),
            "windows": sum(len(r.series) for r in rs),
            "determined": sum(int((r.series.n >= N_MIN).sum()) for r in rs),
            "requests": sum(int(r.extra["n_requests"]) for r in rs),  # type: ignore[call-overload]
        }
    return out


def freeinference(mode: str, width: float = fi.WIDTH_S, alphas: tuple[float, ...] = ALPHAS) -> None:
    weeks = fi.DEV_WEEKS if mode == "rehearsal" else fi.WEEKS
    rec = fi.load(weeks)
    sub = "rehearsal" if mode == "rehearsal" else "test"
    if width != fi.WIDTH_S:
        sub += f"-w{int(width)}"
    root = OUT / "freeinference" / sub
    summary: dict[str, Any] = {"mode": mode, "width_s": width, "weeks": list(weeks), "strata": {}}
    for model, prov in FI_STRATA:
        t0 = time.time()
        runs = fi.stratum_runs(rec, model, prov, width=width)
        if mode == "rehearsal":
            # TEST := CAL-B (development data); the TEST weeks were not loaded.
            runs = [r for r in runs if r.split != "test"]
            names = {"train": "train", "cal_a": "cal_a", "cal_b": "cal_b", "test": "cal_b"}
        else:
            names = {"train": "train", "cal_a": "cal_a", "cal_b": "cal_b", "test": "test"}
        splits = Splits.from_runs(runs, names)
        slo = slo_rule(splits.train)
        tag = f"fi-{model}-{prov}"
        res = evaluate(METHODS, splits, slo, alphas, RULES, tag=tag, keep_methods=KEEP_WINDOWS)
        meta: dict[str, Any] = {
            "dataset": "freeinference",
            "revision": "bb26cf72c9c20f2b05f765d88548156a74d3c253",
            "stratum": {"model": model, "provider": prov},
            "width_s": width,
            "horizon_windows": HORIZON,
            "n_min": N_MIN,
            "slo_rule": "q0.9 of determined TRAIN-window p95",
            "slo_s": slo,
            "sensitivity_slo_s": {q: slo_rule(splits.train, q) for q in (0.8, 0.95)},
            "chosen": res.chosen,
            "counts": _split_counts(runs),
            "splits": {k: [r.run_id for r in getattr(splits, k)] for k in names},
        }
        mine = rec[(rec["service"] == model) & (rec["deployment"] == prov)]
        meta["requests_dropped_outside_release_week"] = int((~fi.in_week(mine)).sum())
        save(res, root / tag, meta, time.time() - t0)
        summary["strata"][tag] = {"slo_s": slo, "counts": meta["counts"]}
        print(f"{tag}: slo {slo:.2f}s, {time.time() - t0:.0f}s", flush=True)
    (root / "summary.json").write_text(json.dumps(summary, indent=1))


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("dataset", choices=["freeinference"])
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--rehearsal", action="store_true")
    g.add_argument("--test", action="store_true")
    ap.add_argument("--width", type=float, default=fi.WIDTH_S)
    ap.add_argument("--primary-alpha-only", action="store_true")
    a = ap.parse_args()
    alphas = (0.05,) if a.primary_alpha_only else ALPHAS
    freeinference("rehearsal" if a.rehearsal else "test", width=a.width, alphas=alphas)


if __name__ == "__main__":
    main()
