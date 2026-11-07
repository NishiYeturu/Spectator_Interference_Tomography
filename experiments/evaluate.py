"""Protocol-exact evaluation: fit on TRAIN, select on CAL-A, calibrate on CAL-B, test on TEST.

Nothing in this module looks at test data before the final detector runs.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from experiments.data import HORIZON, N_MIN, Run
from experiments.registry import (
    ETA_FRAC,
    GBT_SEEDS,
    PAC_DELTA,
    PRIMARY_ALPHA,
    Method,
)
from sit.calibrate import (
    Calibrator,
    DelayedQuantileTracker,
    FixedThreshold,
    PACThreshold,
    SplitConformal,
    split_conformal_threshold,
)
from sit.detector import Detector
from sit.labels import Episode, WindowClass, breach_indicator, episodes, window_classes
from sit.metrics import evaluate_alarms
from sit.models import ScoreModel, ScoreStream
from sit.windows import WindowSeries, WindowSummary


@dataclass
class Splits:
    train: list[Run]
    cal_a: list[Run]
    cal_b: list[Run]
    test: list[Run]

    @staticmethod
    def from_runs(runs: Sequence[Run], names: dict[str, str]) -> Splits:
        by = {k: [r for r in runs if r.split == v] for k, v in names.items()}
        return Splits(by["train"], by["cal_a"], by["cal_b"], by["test"])


def slo_rule(runs: Sequence[Run], q: float = 0.9) -> float:
    """90th percentile of determined-window p95 over the given runs (protocol section 2)."""
    vals = np.concatenate([r.series.quantile(0.95)[r.series.n >= N_MIN] for r in runs])
    return float(np.quantile(vals[np.isfinite(vals)], q))


@dataclass
class Labels:
    classes: np.ndarray
    episodes: list[Episode]


def labels(series: WindowSeries, slo: float) -> Labels:
    b, d = breach_indicator(series.quantile(0.95), series.n, slo, N_MIN)
    return Labels(window_classes(b, d, HORIZON), episodes(b, d, HORIZON))


def fit(
    method: Method, cfg: dict[str, Any], train: Sequence[Run], slo: float, seed: int | None = None
) -> ScoreModel:
    c = dict(cfg)
    if method.stochastic and seed is not None:
        c["seed"] = seed
    model = method.build(c, slo, HORIZON, N_MIN)
    model.fit([r.series for r in train])
    return model


class ScoreCache:
    """The scores one fitted model gives each run, computed once.

    A fitted model's score stream depends only on the windows it is fed (every stream keeps its
    state in the stream object, and fitted models are never modified while scoring), not on the
    threshold or calibration rule. Replaying the cached scores is therefore exactly what
    re-scoring would give; it only saves time, mainly for the GBT forecaster, which predicts one
    row per window. ``tests/test_experiments.py`` checks the equivalence on every method.
    """

    def __init__(self, model: ScoreModel) -> None:
        self.model = model
        self._cache: dict[int, tuple[WindowSeries, np.ndarray]] = {}

    def scores(self, series: WindowSeries) -> np.ndarray:
        hit = self._cache.get(id(series))
        if hit is not None and hit[0] is series:
            return hit[1]
        sc = self.model.score_series(series)
        sc.setflags(write=False)  # shared by every rule and alpha; never modified
        self._cache[id(series)] = (series, sc)
        return sc

    def __len__(self) -> int:
        return len(self._cache)


class _ReplayStream(ScoreStream):
    def __init__(self, scores: np.ndarray) -> None:
        self._it = iter(scores.tolist())

    def update(self, w: WindowSummary) -> float:
        return float(next(self._it))


class _Replay(ScoreModel):
    """Stands in for a fitted model on one series by replaying its cached scores in order."""

    def __init__(self, name: str, scores: np.ndarray) -> None:
        self.name = name
        self._scores = scores

    def stream(self) -> ScoreStream:
        return _ReplayStream(self._scores)


def _check_cache(model: ScoreModel, cache: ScoreCache | None) -> None:
    if cache is not None and cache.model is not model:
        raise ValueError("score cache belongs to a different model")


def _score(model: ScoreModel, series: WindowSeries, cache: ScoreCache | None) -> np.ndarray:
    _check_cache(model, cache)
    return cache.scores(series) if cache is not None else model.score_series(series)


def normal_scores(
    model: ScoreModel, runs: Sequence[Run], slo: float, cache: ScoreCache | None = None
) -> np.ndarray:
    out = []
    for r in runs:
        sc = _score(model, r.series, cache)
        lab = labels(r.series, slo)
        # NaN (no score) is dropped; an infinite score is kept and ranks at the top (review A8;
        # no committed result has one).
        out.append(sc[(lab.classes == WindowClass.NORMAL) & ~np.isnan(sc)])
    return np.concatenate(out) if out else np.zeros(0)


def _static_eval(
    model: ScoreModel, runs: Sequence[Run], slo: float, tau: float
) -> tuple[int, int, list[int], int]:
    detected = eligible = fa = 0
    leads: list[int] = []
    for r in runs:
        sc = model.score_series(r.series)
        alarms = ~np.isnan(sc) & (sc > tau)  # +inf alarms, as in Calibrator.decide
        lab = labels(r.series, slo)
        m, res = evaluate_alarms(alarms, lab.classes, lab.episodes, HORIZON, r.series.width)
        detected += m.early_detected
        eligible += m.n_eligible
        fa += m.fa_count
        leads += [e.lead_windows for e in res if e.early]
    return detected, eligible, leads, fa


def select(
    method: Method, splits: Splits, slo: float, alpha: float = PRIMARY_ALPHA
) -> tuple[dict[str, Any], pd.DataFrame]:
    """Pick the configuration with the best early recall on CAL-A (protocol section 4).

    Without CAL-A runs every configuration would score zero recall, lead and false alarms, and
    the "selection" would silently be the grid's first entry; that is refused. (CAL-A runs without
    eligible episodes are allowed: the registered tie-breaks then decide, as in Campaign A.)
    """
    if not splits.cal_a:
        raise ValueError(f"{method.name}: no CAL-A runs, so configuration selection is undefined")
    rows = []
    for cfg in method.grid:
        model = fit(method, cfg, splits.train, slo, seed=0)
        tau = split_conformal_threshold(normal_scores(model, splits.cal_a, slo), alpha)
        det, elig, leads, fa = _static_eval(model, splits.cal_a, slo, tau)
        rows.append(
            {
                "method": method.name,
                "config": repr(cfg),
                "recall": det / max(elig, 1),
                "eligible": elig,
                "lead_median": float(np.median(leads)) if leads else 0.0,
                "fa": fa,
                "_cfg": cfg,
            }
        )
    table = pd.DataFrame(rows)
    best = table.sort_values(
        ["recall", "lead_median", "fa"], ascending=[False, False, True], kind="stable"
    ).iloc[0]
    return dict(best["_cfg"]), table.drop(columns="_cfg")


def make_calibrator(
    rule: str,
    alpha: float,
    method: Method,
    model: ScoreModel,
    splits: Splits,
    slo: float,
    native_tau: float | None = None,
    cache: ScoreCache | None = None,
) -> Calibrator:
    if rule == "native":
        if native_tau is not None:  # transfer: the threshold the detector was trained with
            return FixedThreshold(native_tau, alpha)
        tau = method.native(model, [r.series for r in splits.train], slo, HORIZON, N_MIN)
        return FixedThreshold(tau, alpha)
    cal = normal_scores(model, splits.cal_b, slo, cache)
    c: Calibrator
    if rule == "split":
        c = SplitConformal(alpha)
    elif rule == "pac":
        c = PACThreshold(alpha, PAC_DELTA)
    elif rule in ("track", "track-chain"):
        c = DelayedQuantileTracker(alpha, eta_frac=ETA_FRAC)
    else:
        raise ValueError(rule)
    c.fit(cal)
    return c


@dataclass
class Results:
    runs: list[dict[str, Any]] = field(default_factory=list)
    episodes: list[dict[str, Any]] = field(default_factory=list)
    windows: list[dict[str, Any]] = field(default_factory=list)
    selection: list[pd.DataFrame] = field(default_factory=list)
    chosen: dict[str, dict[str, Any]] = field(default_factory=dict)

    def frames(self) -> dict[str, pd.DataFrame]:
        return {
            "runs": pd.DataFrame(self.runs),
            "episodes": pd.DataFrame(self.episodes),
            "windows": pd.DataFrame(self.windows),
            "selection": pd.concat(self.selection, ignore_index=True)
            if self.selection
            else pd.DataFrame(),
        }


def _attribute(ep: Episode, run: Run) -> str:
    """'injected' if the onset falls inside an injected episode (or 30 s after it)."""
    width = run.series.width
    t = ep.onset * width
    for e in run.episodes:
        if e["start"] - width <= t <= e["end"] + 30.0:
            return "injected"
    return "other"


def run_test(
    method: Method,
    model: ScoreModel,
    rule: str,
    alpha: float,
    splits: Splits,
    slo: float,
    res: Results,
    seed: int,
    keep_windows: bool,
    tag: str,
    native_tau: float | None = None,
    cache: ScoreCache | None = None,
) -> None:
    _check_cache(model, cache)
    base = make_calibrator(rule, alpha, method, model, splits, slo, native_tau, cache)
    carried: Calibrator | None = None
    for r in splits.test:
        cal = carried if (rule == "track-chain" and carried is not None) else base
        scorer = model if cache is None else _Replay(model.name, cache.scores(r.series))
        det = Detector(scorer, cal, slo=slo, n_min=N_MIN, horizon=HORIZON)
        decisions = list(det.run(r.series))
        carried = det.calibrator
        alarms = np.array([d.alarm for d in decisions], dtype=bool)
        # Everything above sees ``r.series``; only the scoring may use a different truth.
        truth = r.series if r.label_series is None else r.label_series
        lab = labels(truth, slo)
        m, eps = evaluate_alarms(alarms, lab.classes, lab.episodes, HORIZON, r.series.width)
        key = {
            "dataset": tag,
            "method": method.name,
            "rule": rule,
            "alpha": alpha,
            "seed": seed,
            "run_id": r.run_id,
            "workload": r.workload,
        }
        res.runs.append(
            {
                **key,
                **m.as_dict(),
                "tau_start": cal.threshold,
                "tau_end": det.calibrator.threshold,
                "score_range": getattr(det.calibrator, "score_range", math.nan),
                "eta": getattr(det.calibrator, "eta", math.nan),
            }
        )
        for ep, er in zip(lab.episodes, eps, strict=True):
            res.episodes.append(
                {
                    **key,
                    "onset": ep.onset,
                    "end": ep.end,
                    "eligible": ep.eligible,
                    "early": er.early,
                    "lead_s": er.lead_windows * r.series.width,
                    "late": er.late,
                    "late_delay_s": er.late_delay_windows * r.series.width,
                    "cause": _attribute(ep, r),
                }
            )
        if keep_windows:
            for d, c in zip(decisions, lab.classes, strict=True):
                res.windows.append(
                    {
                        **key,
                        "index": d.index,
                        "score": d.score,
                        "threshold": d.threshold,
                        "alarm": d.alarm,
                        "class": int(c),
                        "p95": r.series.quantile(0.95)[d.index],
                        "n": int(r.series.n[d.index]),
                        **(
                            {}
                            if r.label_series is None
                            else {
                                "p95_truth": r.label_series.quantile(0.95)[d.index],
                                "n_truth": int(r.label_series.n[d.index]),
                            }
                        ),
                    }
                )


def evaluate(
    methods: Sequence[Method],
    splits: Splits,
    slo: float,
    alphas: Sequence[float],
    rules: Sequence[str],
    tag: str,
    cache_scores: bool = True,
    keep_methods: Sequence[str] | None = None,
) -> Results:
    """Select, fit, calibrate and test every method; per-window decisions are kept for seed 0 at
    the primary alpha, for every method or only for ``keep_methods``."""
    res = Results()
    for method in methods:
        cfg, table = select(method, splits, slo)
        table.insert(0, "dataset", tag)
        res.selection.append(table)
        res.chosen[method.name] = cfg
        seeds = GBT_SEEDS if method.stochastic else (0,)
        for seed in seeds:
            model = fit(method, cfg, splits.train, slo, seed=seed)
            cache = ScoreCache(model) if cache_scores else None
            for alpha in alphas:
                for rule in rules:
                    if rule == "native" and alpha != PRIMARY_ALPHA:
                        continue  # the native threshold does not depend on alpha
                    keep = seed == 0 and alpha == PRIMARY_ALPHA
                    keep = keep and (keep_methods is None or method.name in keep_methods)
                    run_test(
                        method, model, rule, alpha, splits, slo, res, seed, keep, tag, cache=cache
                    )
    return res
