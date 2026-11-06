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
import os
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import pandas as pd

from experiments.data import (
    HORIZON,
    N_MIN,
    REPO,
    TESTBED_DIR,
    TIME_SCALE,
    TIMEOUT_S,
    Run,
    load_campaign,
    load_rcaeval_case,
)
from experiments.evaluate import (
    Results,
    ScoreCache,
    Splits,
    evaluate,
    fit,
    run_test,
    slo_rule,
)
from experiments.registry import ALPHAS, GBT_SEEDS, METHODS, PRIMARY_ALPHA, RULES
from sit.models import ScoreModel

RESULTS = REPO / "results"
DEFAULT_TESTBED_DIR = REPO / "data" / "testbed" / "campaign-2026-11"
CAP_S = TIMEOUT_S - 1.0 * TIME_SCALE  # a window p95 this high is dominated by timeouts
#: RCAEval RE2 cases (``python -m scripts.data.download_all``); ``SIT_RCAEVAL_DIR`` overrides.
RCAEVAL_DIR = Path(os.environ.get("SIT_RCAEVAL_DIR", str(REPO / "data" / "external" / "rcaeval")))


def retarget(model: ScoreModel, slo: float) -> ScoreModel:
    """Same fitted model, with features normalised by a different SLO (transfer, H4)."""
    m = copy.deepcopy(model)
    if hasattr(m, "features"):
        m.features = replace(m.features, slo=slo)
    if hasattr(m, "slo"):
        m.slo = slo
    return m


def save(res: Results, out: Path, meta: dict[str, Any], elapsed_s: float | None = None) -> None:
    """Write the raw outputs. Wall-clock time goes to ``timing.json`` so ``meta.json`` is
    deterministic (``experiments/reproduce_all.py --check`` compares its hash)."""
    out.mkdir(parents=True, exist_ok=True)
    if elapsed_s is not None:
        (out / "timing.json").write_text(json.dumps({"elapsed_s": round(elapsed_s, 1)}))
    frames = res.frames()
    frames["runs"].to_csv(out / "runs.csv", index=False)
    frames["episodes"].to_csv(out / "episodes.csv", index=False)
    frames["selection"].to_csv(out / "selection.csv", index=False)
    if len(frames["windows"]):
        frames["windows"].to_parquet(out / "windows.parquet", index=False)
    (out / "meta.json").write_text(json.dumps(meta, indent=1, default=str))


def retest(
    res: Results,
    splits: Splits,
    slo: float,
    alphas: tuple[float, ...],
    tag: str,
    target_slo: float | None = None,
    cache_scores: bool = True,
) -> None:
    """Run the already-selected configurations on another set of test runs.

    Models are refit on TRAIN with the same seeds (deterministic, so identical to the primary
    analysis); ``target_slo`` re-expresses features relative to another SLO (transfer, H4).
    """
    slo_eval = slo if target_slo is None else target_slo
    for method in METHODS:
        cfg = res.chosen[method.name]
        seeds = GBT_SEEDS if method.stochastic else (0,)
        for seed in seeds:
            model = fit(method, cfg, splits.train, slo, seed=seed)
            native_tau = None
            if target_slo is not None:
                # The native threshold is the one the detector was trained with (TRAIN, base SLO).
                native_tau = method.native(
                    model, [r.series for r in splits.train], slo, HORIZON, N_MIN
                )
                model = retarget(model, target_slo)
            cache = ScoreCache(model) if cache_scores else None  # after retarget: final model
            for alpha in alphas:
                for rule in RULES:
                    if rule == "native" and alpha != PRIMARY_ALPHA:
                        continue
                    keep = seed == 0 and alpha == PRIMARY_ALPHA
                    run_test(
                        method,
                        model,
                        rule,
                        alpha,
                        splits,
                        slo_eval,
                        res,
                        seed,
                        keep,
                        tag,
                        native_tau=native_tau,
                        cache=cache,
                    )


HARNESS_TRAIN = RESULTS / "testbed" / "harness_train.csv"


def harness_free_slo(path: Path = HARNESS_TRAIN) -> float:
    """The SLO rule without every harness-marked TRAIN window (deviation D7, post hoc)."""
    if not path.exists():
        raise SystemExit(f"{path} not found; run python -m experiments.harness_sensitivity first")
    v = pd.read_csv(path)["slo_unmarked_s"].unique()
    if len(v) != 1:
        raise ValueError(f"{path}: expected one slo_unmarked_s value, found {list(v)}")
    return float(v[0])


def testbed(
    slo_q: float = 0.9,
    alphas: tuple[float, ...] = ALPHAS,
    out: str = "testbed",
    root: Path = TESTBED_DIR,
    slo_s: float | None = None,
    slo_source: str | None = None,
) -> None:
    """Testbed evaluation; ``slo_q`` other than 0.9 is the pre-registered SLO sensitivity.

    ``slo_s`` replaces the SLO rule by a given threshold: the post-hoc harness-free variant
    (deviation D7), evaluated on the TEST runs only.
    """
    t_start = time.time()
    runs = load_campaign(root)
    conv = [r for r in runs if not r.split.startswith("shift")]
    code = [r for r in runs if r.split.startswith("shift")]  # model shift (H4, deviation D4)
    names = {"train": "train", "cal_a": "cal_a", "cal_b": "cal_b", "test": "test"}
    splits = Splits.from_runs(conv, names)
    slo = slo_rule(splits.train, slo_q) if slo_s is None else slo_s
    train_p95 = [r.series.quantile(0.95)[r.series.n >= N_MIN] for r in splits.train]
    capped = float(sum((v >= CAP_S).sum() for v in train_p95) / sum(len(v) for v in train_p95))
    if slo >= CAP_S:
        # T at the client timeout makes breaches impossible (p95 > T never holds).
        msg = f"SLO {slo:.2f}s at the {TIMEOUT_S:.0f}s timeout; {capped:.1%} TRAIN windows capped"
        if out == "testbed":
            raise SystemExit("primary analysis not evaluable: " + msg)
        (RESULTS / out).mkdir(parents=True, exist_ok=True)
        (RESULTS / out / "not_evaluable.json").write_text(json.dumps({"reason": msg}))
        print("not evaluable:", msg)
        return
    res = evaluate(METHODS, splits, slo, alphas, RULES, tag="testbed-conv")
    meta: dict[str, Any] = {
        "campaign_dir": str(root.relative_to(REPO)) if root.is_relative_to(REPO) else root.name,
        # A given threshold has no quantile; v0.1's harness-free run (no slo_source) keeps the
        # value it recorded, so its committed meta.json still reproduces byte for byte.
        "slo_quantile": slo_q if slo_s is None or slo_source is None else None,
        "alphas": list(alphas),
        "slo_conv_s": slo,
        "train_windows_at_timeout_share": capped,
        "chosen": res.chosen,
        "splits": {k: [r.run_id for r in getattr(splits, k)] for k in names},
        "sensitivity_slo_conv_s": {q: slo_rule(splits.train, q) for q in (0.8, 0.95)},
        # v0.1's harness-free variant is the only caller that gives a threshold without a source.
        "slo_source": "rule" if slo_s is None else slo_source or "harness_train.csv slo_unmarked_s",
    }
    if slo_s is not None:
        code = []  # the harness-free variant covers the TEST runs only
        runs = [r for r in runs if r.split != "replication"]
    if code:
        shift = Splits(
            splits.train,
            splits.cal_a,
            [r for r in code if r.split == "shift_cal"],
            [r for r in code if r.split == "shift_test"],
        )
        slo_code = slo_rule(shift.cal_b, slo_q)
        meta["slo_shift_s"] = slo_code
        meta["shift_splits"] = {
            "cal_b": [r.run_id for r in shift.cal_b],
            "test": [r.run_id for r in shift.test],
        }
        if slo_code >= CAP_S:
            meta["shift_not_evaluable"] = f"SLO {slo_code:.2f}s at the timeout"
        else:
            retest(res, shift, slo, alphas, "testbed-shift", target_slo=slo_code)
    rep = [r for r in runs if r.split == "replication"]
    if rep:
        # Deviation D5: a held-out replication set, declared before any result was computed,
        # evaluated with the same fitted models and calibration data as TEST, and pooled with it.
        meta["replication_splits"] = [r.run_id for r in rep]
        retest(
            res,
            Splits(splits.train, splits.cal_a, splits.cal_b, rep),
            slo,
            alphas,
            "testbed-replication",
        )
        retest(
            res,
            Splits(splits.train, splits.cal_a, splits.cal_b, splits.test + rep),
            slo,
            alphas,
            "testbed-pooled",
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
    elapsed = time.time() - t_start
    save(res, RESULTS / out, meta, elapsed)
    print(json.dumps({"slo_conv_s": meta["slo_conv_s"], "elapsed_s": round(elapsed)}))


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
        # Time order (for the chained tracker); the CAL-A/CAL-B assignment above used case names.
        start = dict(zip(sub["case"], sub["time_start"], strict=True))
        runs.sort(key=lambda r: (float(start.get(r.run_id, float("inf"))), r.run_id))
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
    save(combined, RESULTS / "rcaeval", out_meta, time.time() - t_start)
    print(json.dumps({s: out_meta[s]["slo_s"] for s in ("ob", "tt")}))


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("dataset", choices=["testbed", "rcaeval"])
    ap.add_argument(
        "--slo-q",
        type=float,
        default=0.9,
        help="SLO quantile rule (0.9 primary; 0.8 and 0.95 are the sensitivity runs)",
    )
    ap.add_argument(
        "--primary-alpha-only",
        action="store_true",
        help="evaluate alpha = 0.05 only (used for the SLO sensitivity runs)",
    )
    ap.add_argument(
        "--slo-harness-free",
        action="store_true",
        help="post hoc (deviation D7): SLO recomputed without harness-marked TRAIN windows",
    )
    ap.add_argument("--out", default=None, help="results subfolder (default: dataset name)")
    a = ap.parse_args()
    other = TESTBED_DIR.resolve() != DEFAULT_TESTBED_DIR.resolve()
    if a.dataset == "testbed" and a.out is None and other:
        # Another campaign (e.g. a GPU block) must not overwrite the committed CPU results.
        ap.error("SIT_TESTBED_DIR points at another campaign: pass --out (a new results folder)")
    if a.dataset == "testbed":
        alphas = (PRIMARY_ALPHA,) if a.primary_alpha_only else ALPHAS
        if a.slo_harness_free:
            testbed(0.9, alphas, a.out or "testbed-harnessfree", slo_s=harness_free_slo())
            return
        out = a.out or ("testbed" if a.slo_q == 0.9 else f"testbed-slo{round(a.slo_q * 100)}")
        testbed(a.slo_q, alphas, out)
    else:
        rcaeval()


if __name__ == "__main__":
    main()
