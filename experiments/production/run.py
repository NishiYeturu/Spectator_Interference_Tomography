"""Evaluate SIT on production latency traces (PROTOCOL_P.md, PROTOCOL_P2.md, PROTOCOL_P3.md, PROTOCOL_P4.md).

    python -m experiments.production.run freeinference --rehearsal   # dev weeks only
    python -m experiments.production.run freeinference --test        # the registered run, once
    python -m experiments.production.run burstgpt --rehearsal|--test
    python -m experiments.production.run ghcp --rehearsal|--test [--width 60]
    python -m experiments.production.run chutes --rehearsal|--test [--width 60]   # PROTOCOL_P4

Each analysed stratum is evaluated on its own, exactly like a testbed campaign: models fit on
TRAIN, configurations selected on CAL-A, thresholds calibrated on CAL-B, detectors run on TEST,
one run per day. ``--rehearsal`` replaces TEST by CAL-B (in-sample, development data only) to
exercise the whole pipeline and time it before the TEST period is read; its numbers are not
results. ``--width`` other than a dataset's primary width (300 s for FreeInference and BurstGPT,
15 s for the coding-agent trace) and ``--slo-q`` other than 0.9 are the registered sensitivity or
secondary analyses.
"""

from __future__ import annotations

import argparse
import json
import time
from collections.abc import Callable
from typing import Any

from experiments.data import HORIZON, N_MIN, REPO, Run
from experiments.evaluate import Splits, evaluate, slo_rule
from experiments.production import burstgpt as bg
from experiments.production import chutes as cu
from experiments.production import freeinference as fi
from experiments.production import ghcp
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
#: Strata registered in PROTOCOL_P2 section 3 (same traffic rule).
BG_STRATA = (("ChatGPT", "API log"), ("GPT-4", "API log"))
#: Strata registered in PROTOCOL_P3 section 3: at least 80% of CAL-B windows determined.
GHCP_STRATA = {
    15.0: ("Model A", "Model B"),
    60.0: tuple(f"Model {c}" for c in "ABCDEFGHI"),
}
PRIMARY_WIDTH = {
    "freeinference": fi.WIDTH_S,
    "burstgpt": bg.WIDTH_S,
    "ghcp": 15.0,
    "chutes": cu.WIDTH_S,
}
KEEP_WINDOWS = ("sit-forecast", "sit-level", "sit-spread", "static")
NAMES = {"train": "train", "cal_a": "cal_a", "cal_b": "cal_b", "test": "test"}
REHEARSAL = {"train": "train", "cal_a": "cal_a", "cal_b": "cal_b", "test": "cal_b"}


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
        truths = [r.label_series for r in rs if r.label_series is not None]
        if truths:
            out[s]["determined_truth"] = sum(int((t.n >= N_MIN).sum()) for t in truths)
    return out


def run_strata(
    dataset: str,
    strata: dict[str, Callable[[], list[Run]]],
    mode: str,
    width: float,
    alphas: tuple[float, ...],
    slo_q: float,
    extra_meta: dict[str, Any],
    suffix: str = "",
    slo_fixed: dict[str, float] | None = None,
) -> None:
    """``slo_fixed``: per-stratum SLOs to use instead of the rule (a sensitivity analysis that
    changes the data must not move the SLO with it)."""
    sub = "rehearsal" if mode == "rehearsal" else "test"
    if width != PRIMARY_WIDTH[dataset]:
        sub += f"-w{int(width)}"
    if slo_q != 0.9:
        sub += f"-q{slo_q:g}"
    sub += suffix
    root = OUT / dataset / sub
    summary: dict[str, Any] = {"mode": mode, "width_s": width, "slo_q": slo_q, "strata": {}}
    for tag, make_runs in strata.items():
        t0 = time.time()
        runs = make_runs()
        if mode == "rehearsal":  # TEST := CAL-B (development data); the TEST period is not read
            runs = [r for r in runs if r.split != "test"]
        splits = Splits.from_runs(runs, REHEARSAL if mode == "rehearsal" else NAMES)
        slo = slo_fixed[tag] if slo_fixed is not None else slo_rule(splits.train, slo_q)
        try:
            res = evaluate(METHODS, splits, slo, alphas, RULES, tag=tag, keep_methods=KEEP_WINDOWS)
        except ValueError as e:  # e.g. no normal CAL-B window at a lower SLO: nothing to calibrate
            if "calibration score" not in str(e):
                raise
            reason = f"not evaluable: {e} (SLO {slo:.2f}s, rule q{slo_q:g})"
            (root / tag).mkdir(parents=True, exist_ok=True)
            (root / tag / "not_evaluable.json").write_text(json.dumps({"reason": reason}))
            summary["strata"][tag] = {"slo_s": slo, "not_evaluable": reason}
            print(f"{tag}: {reason}", flush=True)
            continue
        rule = (f"q{slo_q:g} of determined TRAIN-window p95" if slo_fixed is None
                else "fixed: the registered TEST run's SLO (requests without a TTFT dropped)")  # fmt: skip
        meta: dict[str, Any] = {
            "dataset": dataset,
            **extra_meta.get(tag, {}),
            "width_s": width,
            "horizon_windows": HORIZON,
            "n_min": N_MIN,
            "slo_rule": rule,
            "slo_s": slo,
            "sensitivity_slo_s": {q: slo_rule(splits.train, q) for q in (0.8, 0.95)},
            "chosen": res.chosen,
            "counts": _split_counts(runs),
            "splits": {k: [r.run_id for r in getattr(splits, k)] for k in NAMES},
        }
        save(res, root / tag, meta, time.time() - t0)
        summary["strata"][tag] = {"slo_s": slo, "counts": meta["counts"]}
        print(f"{tag}: slo {slo:.2f}s, {time.time() - t0:.0f}s", flush=True)
    (root / "summary.json").write_text(json.dumps(summary, indent=1))


def freeinference(mode: str, width: float, alphas: tuple[float, ...], slo_q: float) -> None:
    rec = fi.load(fi.DEV_WEEKS if mode == "rehearsal" else fi.WEEKS)
    strata: dict[str, Callable[[], list[Run]]] = {}
    meta: dict[str, Any] = {}
    for model, prov in FI_STRATA:
        tag = f"fi-{model}-{prov}"
        strata[tag] = lambda m=model, p=prov: fi.stratum_runs(rec, m, p, width=width)
        mine = rec[(rec["service"] == model) & (rec["deployment"] == prov)]
        meta[tag] = {
            "revision": "bb26cf72c9c20f2b05f765d88548156a74d3c253",
            "stratum": {"model": model, "provider": prov},
            "requests_dropped_outside_release_week": int((~fi.in_week(mine)).sum()),
        }
    run_strata("freeinference", strata, mode, width, alphas, slo_q, meta)


def burstgpt(mode: str, width: float, alphas: tuple[float, ...], slo_q: float) -> None:
    raw = bg.read(bg.DEV_DAYS if mode == "rehearsal" else None)
    t0 = float(raw.attrs["t0"])
    rec = bg.to_records(raw)
    strata: dict[str, Callable[[], list[Run]]] = {}
    meta: dict[str, Any] = {}
    for model, log_type in BG_STRATA:
        tag = f"bg-{model}-{log_type.split()[0]}"
        strata[tag] = lambda m=model, lt=log_type: bg.stratum_runs(rec, t0, m, lt, width=width)
        meta[tag] = {
            "release": "HPMLL/BurstGPT v2.0, BurstGPT_3.csv",
            "latency": "end-to-end (submission to final token), whole seconds; not TTFT",
            "stratum": {"model": model, "log_type": log_type},
        }
    run_strata("burstgpt", strata, mode, width, alphas, slo_q, meta)


def chutes(mode: str, width: float, alphas: tuple[float, ...], slo_q: float,
           missing: str = "drop") -> None:  # fmt: skip
    """PROTOCOL_P4: the rehearsal reads the development days only; the TEST run reads all days.
    ``missing="deadline"`` is the post hoc sensitivity analysis that counts requests without a
    TTFT as slow (output in ``test-missing-deadline``); ``missing="labels"`` counts them as slow in
    the truth only, the detectors seeing measured TTFTs (``test-missing-labels``)."""
    cu.MISSING = missing
    slo_fixed = None
    if missing != "drop":  # keep the registered SLOs: only the windows' contents change
        if mode != "test" or width != PRIMARY_WIDTH["chutes"] or slo_q != 0.9:
            raise ValueError(
                "the missing-TTFT sensitivity runs on the registered TEST setting only"
            )
        reg = json.loads((OUT / "chutes" / "test" / "summary.json").read_text())
        slo_fixed = {tag: float(v["slo_s"]) for tag, v in reg["strata"].items()}
    days = range(cu.DEV_DAYS[0], (cu.DEV_DAYS if mode == "rehearsal" else cu.TEST_DAYS)[1])
    strata: dict[str, Callable[[], list[Run]]] = {}
    meta: dict[str, Any] = {}
    for tag, chute_id, name, endpoint in cu.STRATA:
        strata[tag] = lambda t=tag: cu.stratum_runs(t, days, width=width)
        meta[tag] = {
            "revision": cu.REVISION,
            "stratum": {"chute_id": chute_id, "model": name, "endpoint": endpoint},
            "latency": "time to first token as recorded by the platform; normalized trace days",
        }
        if missing == "labels":
            meta[tag]["missing_ttft"] = (
                "post hoc labels-only variant: the detectors see measured TTFTs only (the "
                "registered rule); the truth that scores TEST counts a request without a TTFT as "
                f"slow ({cu.MISSING_DEADLINE_S:g} s)"
            )
    run_strata("chutes", strata, mode, width, alphas, slo_q, meta,
               "" if missing == "drop" else f"-missing-{missing}", slo_fixed)  # fmt: skip


def coding_agent(
    mode: str, width: float, alphas: tuple[float, ...], slo_q: float, timestamp: str = "end"
) -> None:
    """PROTOCOL_P3: the rehearsal reads the development conversion (no TEST-period call); the
    TEST run reads the full conversion of all seven archives. ``timestamp="start"`` is the post-hoc
    sensitivity analysis of audit F11 (results under ``test-tsstart``)."""
    models = GHCP_STRATA.get(width, GHCP_STRATA[15.0])  # SLO-quantile runs use the primary strata
    if mode == "rehearsal":
        calls = ghcp.load(ghcp.DEV_DATES, sub="calls")
    else:
        calls = ghcp.load(ghcp.DATES, sub="calls_all")
    if timestamp == "start":
        calls = ghcp.as_call_start(calls)
    # Only the registered strata are evaluated; dropping the other models first saves memory.
    rec = ghcp.to_records(calls[calls["model"].isin(models)])
    strata: dict[str, Callable[[], list[Run]]] = {}
    meta: dict[str, Any] = {}
    for model in models:
        tag = f"ghcp-{model.replace(' ', '-')}"
        strata[tag] = lambda m=model: ghcp.stratum_runs(rec, m, width=width)
        meta[tag] = {
            "release": "Azure Public Dataset, ghcp-coding-agent-2026",
            "latency": "end-to-end LLM call duration, observed at the call's end; not TTFT"
            if timestamp == "end"
            else "end-to-end LLM call duration, observed at timestamp + duration (timestamp read "
            "as the call's start; post-hoc sensitivity, audit F11); not TTFT",
            "stratum": {"model": model},
            "error_calls": int(((rec["service"] == model) & (rec["status"] != "ok")).sum()),
        }
    run_strata("ghcp", strata, mode, width, alphas, slo_q, meta,
               "" if timestamp == "end" else "-tsstart")  # fmt: skip


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("dataset", choices=["freeinference", "burstgpt", "ghcp", "chutes"])
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--rehearsal", action="store_true")
    g.add_argument("--test", action="store_true")
    ap.add_argument("--width", type=float, default=None, help="default: the primary width")
    ap.add_argument("--primary-alpha-only", action="store_true")
    ap.add_argument("--slo-q", type=float, default=0.9, help="0.9 primary; 0.8, 0.95 sensitivity")
    ap.add_argument(
        "--ghcp-timestamp",
        choices=["end", "start"],
        default="end",
        help="coding-agent timestamps as call ends (registered) or starts (post hoc)",
    )
    ap.add_argument("--chutes-missing", choices=list(cu.MISSING_RULES), default="drop",
                    help="one-year trace: drop requests without a TTFT (registered), count them "
                         "as slow (post hoc), or count them as slow in the truth only, the "
                         "detectors seeing measured TTFTs (post hoc)")  # fmt: skip
    a = ap.parse_args()
    alphas = (0.05,) if a.primary_alpha_only else ALPHAS
    mode = "rehearsal" if a.rehearsal else "test"
    width = PRIMARY_WIDTH[a.dataset] if a.width is None else a.width
    if a.dataset == "ghcp":
        coding_agent(mode, width, alphas, a.slo_q, a.ghcp_timestamp)
        return
    if a.ghcp_timestamp != "end":
        ap.error("--ghcp-timestamp applies to the coding-agent trace only")
    if a.dataset == "chutes":
        chutes(mode, width, alphas, a.slo_q, a.chutes_missing)
        return
    if a.chutes_missing != "drop":
        ap.error("--chutes-missing applies to the one-year trace only")
    fn = {"freeinference": freeinference, "burstgpt": burstgpt}[a.dataset]
    fn(mode, width, alphas, a.slo_q)


if __name__ == "__main__":
    main()
