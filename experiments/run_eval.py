"""Run the pre-registered evaluation and save raw results.

    python -m experiments.run_eval testbed   # CPU testbed campaign (H1-H4)
    python -m experiments.run_eval rcaeval   # RCAEval RE2 (addendum A)

Outputs go to ``results/<dataset>/``: per-run metrics, per-episode outcomes, per-window decisions
(primary alpha), the configuration-selection table, and ``meta.json`` (SLO thresholds, chosen
configurations, run lists). Tables and figures are built from these files only.
"""

from __future__ import annotations

import argparse
import copy
import json
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import pandas as pd

from experiments.data import REPO, Run, load_campaign, load_rcaeval_case
from experiments.evaluate import Results, Splits, evaluate, fit, run_test, slo_rule
from experiments.registry import ALPHAS, GBT_SEEDS, METHODS, PRIMARY_ALPHA, RULES
from sit.models import ScoreModel

RESULTS = REPO / "results"
RCAEVAL_DIR = Path("/home/claude/data_ext/rcaeval")


def retarget(model: ScoreModel, slo: float) -> ScoreModel:
    """Same fitted model, with features normalised by a different SLO (transfer, H4)."""
    m = copy.deepcopy(model)
    if hasattr(m, "features"):
        m.features = replace(m.features, slo=slo)
    if hasattr(m, "slo"):
        m.slo = slo
    return m


def save(res: Results, out: Path, meta: dict[str, Any]) -> None:
    out.mkdir(parents=True, exist_ok=True)
    frames = res.frames()
    frames["runs"].to_csv(out / "runs.csv", index=False)
    frames["episodes"].to_csv(out / "episodes.csv", index=False)
    frames["selection"].to_csv(out / "selection.csv", index=False)
    if len(frames["windows"]):
        frames["windows"].to_parquet(out / "windows.parquet", index=False)
    (out / "meta.json").write_text(json.dumps(meta, indent=1, default=str))


def testbed() -> None:
    t_start = time.time()
    runs = load_campaign()
    conv = [r for r in runs if r.workload == "conv"]
    code = [r for r in runs if r.workload == "code"]
    names = {"train": "train", "cal_a": "cal_a", "cal_b": "cal_b", "test": "test"}
    splits = Splits.from_runs(conv, names)
    slo = slo_rule(splits.train)
    res = evaluate(METHODS, splits, slo, ALPHAS, RULES, tag="testbed-conv")
    meta: dict[str, Any] = {
        "slo_conv_s": slo,
        "chosen": res.chosen,
        "splits": {k: [r.run_id for r in getattr(splits, k)] for k in names},
        "sensitivity_slo_conv_s": {q: slo_rule(splits.train, q) for q in (0.8, 0.95)},
    }
    if code:
        shift = Splits(
            splits.train,
            splits.cal_a,
            [r for r in code if r.split == "shift_cal"],
            [r for r in code if r.split == "shift_test"],
        )
        slo_code = slo_rule(shift.cal_b)
        meta["slo_code_s"] = slo_code
        meta["shift_splits"] = {
            "cal_b": [r.run_id for r in shift.cal_b],
            "test": [r.run_id for r in shift.test],
        }
        for method in METHODS:
            cfg = res.chosen[method.name]
            seeds = GBT_SEEDS if method.stochastic else (0,)
            for seed in seeds:
                model = retarget(fit(method, cfg, splits.train, slo, seed=seed), slo_code)
                for alpha in ALPHAS:
                    for rule in RULES:
                        if rule == "native" and alpha != PRIMARY_ALPHA:
                            continue
                        keep = seed == 0 and alpha == PRIMARY_ALPHA
                        run_test(
                            method,
                            model,
                            rule,
                            alpha,
                            shift,
                            slo_code,
                            res,
                            seed,
                            keep,
                            tag="testbed-code-shift",
                        )
    meta["run_summary"] = [
        {
            "run_id": r.run_id,
            "split": r.split,
            "workload": r.workload,
            "windows": len(r.series),
            "requests": r.extra.get("n_requests"),
            "timeouts": r.extra.get("n_timeouts"),
            "errors": r.extra.get("n_errors"),
            "injected_episodes": len(r.episodes),
        }
        for r in runs
    ]
    meta["elapsed_s"] = time.time() - t_start
    save(res, RESULTS / "testbed", meta)
    print(json.dumps({k: meta[k] for k in ("slo_conv_s", "elapsed_s")}, default=str))


def rcaeval(root: Path = RCAEVAL_DIR) -> None:
    t_start = time.time()
    cases = pd.read_parquet(root / "cases.parquet")
    cases = cases[(cases["suite"] == "RE2") & cases["system"].isin(["ob", "tt"])]
    out_meta: dict[str, Any] = {}
    combined = Results()
    for system in ("ob", "tt"):
        sub = cases[cases["system"] == system].sort_values("case")
        runs: list[Run] = []
        rep2 = sub[sub["repetition"] == 2]["case"].tolist()
        for _, row in sub.iterrows():
            rep = int(row["repetition"])
            if rep == 1:
                split = "train"
            elif rep == 2:
                split = "cal_a" if rep2.index(row["case"]) % 2 == 0 else "cal_b"
            else:
                split = "test"
            d = root / row["case"]
            if not (d / "traces.parquet").exists():
                continue
            runs.append(load_rcaeval_case(d, split, system))
        splits = Splits.from_runs(
            runs, {"train": "train", "cal_a": "cal_a", "cal_b": "cal_b", "test": "test"}
        )
        slo = slo_rule(splits.train)
        res = evaluate(METHODS, splits, slo, ALPHAS, RULES, tag=f"rcaeval-{system}")
        for f in ("runs", "episodes", "windows", "selection"):
            getattr(combined, f).extend(getattr(res, f))
        out_meta[system] = {
            "slo_s": slo,
            "chosen": res.chosen,
            "n_cases": {k: len(getattr(splits, k)) for k in ("train", "cal_a", "cal_b", "test")},
            "inject_rel_s": {r.run_id: r.extra.get("inject_rel_s") for r in splits.test},
        }
    out_meta["elapsed_s"] = time.time() - t_start
    save(combined, RESULTS / "rcaeval", out_meta)
    print(json.dumps({s: out_meta[s]["slo_s"] for s in ("ob", "tt")}))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("dataset", choices=["testbed", "rcaeval"])
    a = ap.parse_args()
    testbed() if a.dataset == "testbed" else rcaeval()


if __name__ == "__main__":
    main()
