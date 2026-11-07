"""Exploratory: what the calibration guarantee buys on production traces.

    python -m experiments.production.guarantee                     # both traces
    python -m experiments.production.guarantee --only freeinference
    python -m experiments.production.guarantee --only chutes       # the one-year trace

The one-year trace was added after final review 07 (2026-11-07), post hoc like the rest; it is
never part of the default run and writes to ``results/production/guarantee-chutes/``, so the
committed results of the other traces stay as they are.

Written after the registered analyses (``docs/PROTOCOL_P.md`` section 5 announced it), so nothing
here is confirmatory. For the registered reference detector (SIT-forecast) in every analysed
stratum, the script refits the TEST-time model and tracker exactly as ``run.py --test`` did,
checks that replaying them reproduces the committed TEST decisions bit for bit, and then changes
one thing at a time:

- ``convergence.csv``: the chained tracker's false-alarm error over its first K normal windows,
  against Theorem 1' (``docs/PROOFS_V2.md`` section 3);
- ``blocks.csv``: the same error over each day and each week of TEST, against Corollary 4. This
  is the short-horizon view: a bound over thousands of windows says little about one day;
- ``init.csv``: a wrong starting threshold (the bottom, quarters and top of the calibrated
  range), and how long the tracker takes to rejoin the calibrated trajectory, against
  Proposition 5;
- ``restarts.csv``: one tracker for the whole period, and cold restarts every week or every day.
  A checkpoint restore every 6 hours through ``sit.checkpoint`` must equal the first exactly
  (``replay_check.json``);
- ``delays.csv``: labels applied D windows after the decision instead of H, and labels lost at
  random, against Proposition 2;
- ``weekly_rules.csv``: weekly false-alarm rates of every calibration rule, from the committed
  TEST windows with no refit, to show what drift does to fixed thresholds.

``summary.json`` holds the numbers the paper quotes. A failed reproduction check makes the
script exit non-zero after writing everything.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import tempfile
import zlib
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from experiments.data import HORIZON, N_MIN, REPO, Run
from experiments.evaluate import Labels, Splits, fit, labels, make_calibrator, slo_rule
from experiments.production import burstgpt as bg
from experiments.production import chutes as cu
from experiments.production import freeinference as fi
from experiments.production import ghcp
from experiments.production.run import BG_STRATA, FI_STRATA, GHCP_STRATA, NAMES
from experiments.registry import ETA_FRAC, METHODS, PRIMARY_ALPHA
from sit.calibrate import DelayedQuantileTracker
from sit.checkpoint import load, save
from sit.detector import Detector
from sit.labels import WindowClass
from sit.metrics import evaluate_alarms
from sit.models import ScoreModel

OUT = REPO / "results" / "production" / "guarantee"
OUT_CHUTES = REPO / "results" / "production" / "guarantee-chutes"
RESULTS = REPO / "results" / "production"
REF = "sit-forecast"
ALPHA = PRIMARY_ALPHA
H = HORIZON
BY_NAME = {m.name: m for m in METHODS}
#: Theorem 1' constant: |A/K - alpha| <= C/K with C = B/eta + (H+1) max(alpha, 1-alpha).
C_THM = 1.0 / ETA_FRAC + (H + 1) * max(ALPHA, 1 - ALPHA)
#: Corollary 4 constant for a block of consecutive updates.
C_BLOCK = 1.0 / ETA_FRAC + H + 1
#: Normal-window counts at which the running error is recorded: a geometric grid from 10 to 20,000.
CHECKPOINTS = tuple(sorted({round(10 * 2000 ** (i / 39)) for i in range(40)}))
DELAYS = (H, 12, 48, 288)  # windows; at 300 s: 20 min, 1 h, 4 h, 1 day
LABEL_LOSS = (0.3, 0.7)
CKPT_EVERY = 72  # windows; 6 hours at 300 s
MIN_DAY_K = 20  # days with fewer normal windows are left out of the daily distribution


@dataclass
class Stream:
    """One stratum's TEST period, as the registered run saw it."""

    dataset: str
    tag: str
    slo: float
    runs: list[Run]
    model: ScoreModel
    tracker: DelayedQuantileTracker
    scores: np.ndarray  # concatenated over the TEST days, in time order
    normal: np.ndarray  # NORMAL-class windows, concatenated
    labs: list[Labels]
    offsets: np.ndarray  # start of each day in the concatenation, then the total length

    @property
    def width(self) -> float:
        return float(self.runs[0].series.width)

    @property
    def eta(self) -> float:
        return float(self.tracker.eta)

    @property
    def c_data(self) -> float:
        """The signed bounds of Theorem 1' with this stream's own start ``tau_0``: the error is
        at most ``max((tau_0 - lo)/eta + alpha (H+1), (hi - tau_0)/eta + (1-alpha)(H+1)) / K``.
        With at least 19 CAL-B normal windows, ``tau_0`` lies in ``[lo + B/4, hi - B/4]``, so
        this is at most ``0.75 B/eta + (H+1) max(alpha, 1-alpha) = 42.25`` at the defaults."""
        tr, t0 = self.tracker, self.tracker.threshold
        return max(
            (t0 - tr.lo) / tr.eta + ALPHA * (H + 1), (tr.hi - t0) / tr.eta + (1 - ALPHA) * (H + 1)
        )

    def week(self, d: int) -> str:
        r = self.runs[d]
        if "week" in r.extra:  # FreeInference: the release week
            return str(r.extra["week"])
        if "date" in r.extra:  # coding agent: TEST is three days of one week
            return "w1"
        first = int(self.runs[0].extra["day"])  # type: ignore[call-overload]
        return f"w{(int(r.extra['day']) - first) // 7 + 1}"  # type: ignore[call-overload]


def build(dataset: str, tag: str, runs: list[Run]) -> Stream | None:
    meta_path = RESULTS / dataset / "test" / tag / "meta.json"
    if not meta_path.exists():
        print(f"{tag}: no registered TEST result, skipped", flush=True)
        return None
    meta = json.loads(meta_path.read_text())
    splits = Splits.from_runs(runs, NAMES)
    slo = slo_rule(splits.train, 0.9)
    if not math.isclose(slo, float(meta["slo_s"]), rel_tol=0.0, abs_tol=1e-9):
        raise RuntimeError(f"{tag}: SLO {slo} differs from the registered run's {meta['slo_s']}")
    method = BY_NAME[REF]
    model = fit(method, meta["chosen"][REF], splits.train, slo, seed=0)
    try:
        tracker = make_calibrator("track", ALPHA, method, model, splits, slo)
    except ValueError as e:
        print(f"{tag}: skipped ({e})", flush=True)
        return None
    assert isinstance(tracker, DelayedQuantileTracker)
    labs = [labels(r.series, slo) for r in splits.test]
    scores = [model.score_series(r.series) for r in splits.test]
    return Stream(
        dataset=dataset,
        tag=tag,
        slo=slo,
        runs=splits.test,
        model=model,
        tracker=tracker,
        scores=np.concatenate(scores),
        normal=np.concatenate([lab.classes == WindowClass.NORMAL for lab in labs]),
        labs=labs,
        offsets=np.cumsum([0, *[len(s) for s in scores]]),
    )


def _fresh(st: Stream, tau0: float | None) -> DelayedQuantileTracker:
    tr = st.tracker.clone()
    assert isinstance(tr, DelayedQuantileTracker)
    if tau0 is not None:
        tr._tau = float(tau0)  # the experiment's wrong start; the class sets it only in fit()
    return tr


def replay(
    st: Stream,
    *,
    delay: int = H,
    tau0: float | None = None,
    restart_days: int | None = None,
    keep: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Decide each window, then apply the label of the window ``delay`` steps back.

    With ``delay = H`` this is exactly ``Detector`` (``docs/PROOFS_V2.md`` section 1) chained
    across days. ``restart_days``: a fresh tracker (the CAL-B state, or ``tau0``) every that many
    days; labels still pending at a restart are lost with the old process. ``keep``: which
    labels arrive at all (default: all). Returns the alarms, the threshold each window was
    decided with, and the windows whose normal labels were applied, in application order.
    """
    n = len(st.scores)
    sc = st.scores.tolist()
    nm = (st.normal if keep is None else st.normal & keep).tolist()
    restart: set[int] = set()
    if restart_days:
        restart = {int(st.offsets[d]) for d in range(restart_days, len(st.runs), restart_days)}
    tr = _fresh(st, tau0)
    alarms = np.zeros(n, dtype=bool)
    taus = np.empty(n)
    applied: list[int] = []
    first = 0  # the first window whose label the current tracker can receive
    for t in range(n):
        if t in restart:
            tr, first = _fresh(st, tau0), t
        taus[t] = tr.threshold
        alarms[t] = tr.decide(sc[t])
        j = t - delay
        if j >= first:
            tr.feedback(bool(alarms[j]), nm[j])
            if nm[j]:
                applied.append(j)
    return alarms, taus, np.asarray(applied, dtype=np.int64)


def checkpointed(st: Stream, every: int = CKPT_EVERY) -> tuple[np.ndarray, np.ndarray, int]:
    """The real streaming path: one ``Detector`` per day, its threshold carried to the next day,
    and the whole detector saved and restored through ``sit.checkpoint`` every ``every``
    windows (model and feature state, pending labels, threshold)."""
    alarms: list[bool] = []
    taus: list[float] = []
    cal = st.tracker
    restores = 0
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "detector.ckpt"
        for r in st.runs:
            det = Detector(st.model, cal, slo=st.slo, n_min=N_MIN, horizon=H)
            for i, w in enumerate(r.series.summaries()):
                if i and i % every == 0:
                    save(det, path)
                    det = load(path)
                    restores += 1
                d = det.update(w)
                alarms.append(d.alarm)
                taus.append(d.threshold)
            cal = det.calibrator
    return np.asarray(alarms, dtype=bool), np.asarray(taus), restores


def metrics(st: Stream, alarms: np.ndarray, days: Iterable[int] | None = None) -> dict[str, Any]:
    fa = normal = early = eligible = 0
    for d in st_days(st) if days is None else days:
        a = alarms[st.offsets[d] : st.offsets[d + 1]]
        lab = st.labs[d]
        m, _ = evaluate_alarms(a, lab.classes, lab.episodes, H, st.width)
        fa += m.fa_count
        normal += m.n_normal
        early += m.early_detected
        eligible += m.n_eligible
    return {
        "K": normal,
        "fa": fa / normal if normal else math.nan,
        "eligible": eligible,
        "early": early,
        "recall": early / eligible if eligible else math.nan,
    }


def st_days(st: Stream) -> range:
    return range(len(st.runs))


def _key(st: Stream) -> dict[str, Any]:
    return {"dataset": st.dataset, "stratum": st.tag}


def check(st: Stream, saved: pd.DataFrame) -> dict[str, Any]:
    """Replay against the committed TEST decisions, and the checkpointed streaming path."""
    w = saved[(saved["method"] == REF) & (saved["alpha"] == ALPHA) & (saved["seed"] == 0)]
    order = {r.run_id: i for i, r in enumerate(st.runs)}
    out: dict[str, Any] = {}
    for rule, every in (("track-chain", None), ("track", 1)):
        s = w[w["rule"] == rule].assign(_o=lambda x: x["run_id"].map(order))
        s = s.sort_values(["_o", "index"], kind="stable")
        a, taus, _ = replay(st, restart_days=every)
        same = len(s) == len(a)
        out[rule] = {
            "windows": len(a),
            "alarms_equal": bool(same and np.array_equal(s["alarm"].to_numpy(dtype=bool), a)),
            "thresholds_equal": bool(
                same and np.array_equal(s["threshold"].to_numpy(dtype=float), taus)
            ),
        }
    a_ck, tau_ck, restores = checkpointed(st)
    a, taus, _ = replay(st)
    out["checkpoint-every-6h"] = {
        "restores": restores,
        "alarms_equal": bool(np.array_equal(a_ck, a)),
        "thresholds_equal": bool(np.array_equal(tau_ck, taus)),
    }
    return out


def convergence(st: Stream) -> list[dict[str, Any]]:
    alarms, _, applied = replay(st)
    k_total = len(applied)
    cum = np.cumsum(alarms[applied].astype(float))
    rows = []
    for k in [k for k in CHECKPOINTS if k < k_total] + ([k_total] if k_total else []):
        fa = float(cum[k - 1] / k)
        j = int(applied[k - 1])
        rows.append(
            {
                **_key(st),
                "K": k,
                "day": int(np.searchsorted(st.offsets, j, side="right")) - 1,
                "fa": fa,
                "error": fa - ALPHA,
                "abs_error": abs(fa - ALPHA),
                "bound": C_THM / k,
                "bound_data": st.c_data / k,
                "final": k == k_total,
            }
        )
    return rows


def blocks(st: Stream) -> list[dict[str, Any]]:
    alarms, _, _ = replay(st)
    rows = []
    weeks: dict[str, list[int]] = {}
    for d in st_days(st):
        weeks.setdefault(st.week(d), []).append(d)
        m = metrics(st, alarms, [d])
        rows.append(
            {
                **_key(st),
                "period": "day",
                "label": st.runs[d].run_id,
                "requests": int(st.runs[d].extra["n_requests"]),  # type: ignore[call-overload]
                **m,
                "error": m["fa"] - ALPHA,
                "bound": C_BLOCK / m["K"] if m["K"] else math.inf,
            }
        )
    for wk, ds in weeks.items():
        m = metrics(st, alarms, ds)
        rows.append(
            {
                **_key(st),
                "period": "week",
                "label": wk,
                "requests": sum(int(st.runs[d].extra["n_requests"]) for d in ds),  # type: ignore[call-overload]
                **m,
                "error": m["fa"] - ALPHA,
                "bound": C_BLOCK / m["K"] if m["K"] else math.inf,
            }
        )
    return rows


def _coupling(taus: np.ndarray, base: np.ndarray, tol: float) -> int | None:
    """First window from which the two thresholds stay within ``tol`` (None: never)."""
    far = np.flatnonzero(np.abs(taus - base) > tol)
    if len(far) == 0:
        return 0
    return None if far[-1] == len(taus) - 1 else int(far[-1]) + 1


def init(st: Stream) -> list[dict[str, Any]]:
    tr = st.tracker
    b = tr.score_range
    start = tr.threshold
    _, base_tau, _ = replay(st)
    first_week = range(min(7, len(st.runs)))
    starts: dict[str, float | None] = {
        "calibrated": None,
        "bottom": tr.lo,
        "quarter": tr.lo + 0.25 * b,
        "half": tr.lo + 0.5 * b,
        "three-quarters": tr.lo + 0.75 * b,
        "top": tr.hi,
    }
    rows = []
    for name, tau0 in starts.items():
        a, taus, applied = replay(st, tau0=tau0)
        t0 = start if tau0 is None else tau0
        delta = abs(t0 - start)
        c = _coupling(taus, base_tau, (H + 1) * st.eta)
        # Updates applied before the decision at window c: window j's label lands after the
        # decision at j + H.
        updates = math.nan if c is None else float(np.searchsorted(applied + H, c, side="left"))
        rate = ALPHA if t0 > start else 1 - ALPHA
        m_all, m_day, m_week = metrics(st, a), metrics(st, a, [0]), metrics(st, a, first_week)
        rows.append(
            {
                **_key(st),
                "start": name,
                "tau0_in_range": (t0 - tr.lo) / b,
                "calibrated_in_range": (start - tr.lo) / b,
                "fa": m_all["fa"],
                "recall": m_all["recall"],
                "fa_first_day": m_day["fa"],
                "fa_first_week": m_week["fa"],
                "recall_first_week": m_week["recall"],
                "eligible_first_week": m_week["eligible"],
                "windows_to_rejoin": math.nan if c is None else float(c),
                "hours_to_rejoin": math.nan if c is None else c * st.width / 3600,
                "updates_to_rejoin": updates,
                "prop5_min_updates": delta / (st.eta * rate) if delta else 0.0,
            }
        )
    return rows


def restarts(st: Stream) -> list[dict[str, Any]]:
    rows = []
    for policy, every in (("chained", None), ("cold-weekly", 7), ("cold-daily", 1)):
        a, _, applied = replay(st, restart_days=every)
        m = metrics(st, a)
        segments = 1 if every is None else math.ceil(len(st.runs) / every)
        rows.append(
            {
                **_key(st),
                "policy": policy,
                "segments": segments,
                **m,
                "error": m["fa"] - ALPHA,
                # Theorem 1' per segment, summed: restarts multiply the constant.
                "bound": segments * C_THM / len(applied) if len(applied) else math.inf,
            }
        )
    return rows


def delays(st: Stream) -> list[dict[str, Any]]:
    rows = []
    for d in DELAYS:
        a, _, applied = replay(st, delay=d)
        m = metrics(st, a)
        c = 1.0 / ETA_FRAC + (d + 1) * max(ALPHA, 1 - ALPHA)  # Proposition 2
        rows.append(
            {
                **_key(st),
                "delay_windows": d,
                "delay_h": d * st.width / 3600,
                "label_loss": 0.0,
                **m,
                "error": m["fa"] - ALPHA,
                "fa_labelled": float(a[applied].mean()) if len(applied) else math.nan,
                "labelled": len(applied),
                "bound": c / len(applied) if len(applied) else math.inf,
            }
        )
    rng = np.random.default_rng([20261104, zlib.crc32(st.tag.encode())])
    for loss in LABEL_LOSS:
        keep = rng.random(len(st.scores)) >= loss
        a, _, applied = replay(st, keep=keep)
        m = metrics(st, a)
        rows.append(
            {
                **_key(st),
                "delay_windows": H,
                "delay_h": H * st.width / 3600,
                "label_loss": loss,
                **m,
                "error": m["fa"] - ALPHA,
                # The theorem covers the windows whose label arrived.
                "fa_labelled": float(a[applied].mean()) if len(applied) else math.nan,
                "labelled": len(applied),
                "bound": C_THM / len(applied) if len(applied) else math.inf,
            }
        )
    return rows


def weekly_rules(st: Stream, saved: pd.DataFrame) -> list[dict[str, Any]]:
    w = saved[(saved["alpha"] == ALPHA) & (saved["seed"] == 0)]
    week = {r.run_id: st.week(d) for d, r in enumerate(st.runs)}
    w = w[w["class"] == int(WindowClass.NORMAL)].assign(week=lambda x: x["run_id"].map(week))
    g = w.groupby(["method", "rule", "week"], sort=True)["alarm"].agg(["size", "mean"])
    return [
        {**_key(st), "method": m, "rule": r, "week": wk, "K": int(k), "fa": float(fa)}
        for (m, r, wk), (k, fa) in g.iterrows()
    ]


def _q(x: pd.Series, q: float) -> float:
    return float(x.quantile(q)) if len(x) else math.nan


def _share(x: pd.Series) -> float:
    return float(x.mean()) if len(x) else math.nan


def summarize(tag: str, tabs: dict[str, pd.DataFrame], width: float) -> dict[str, Any]:
    def sel(name: str) -> pd.DataFrame:
        t = tabs[name]
        return t[t["stratum"] == tag]

    conv = sel("convergence")
    final = conv[conv["final"]].iloc[0]
    days = sel("blocks")
    days = days[(days["period"] == "day") & (days["K"] >= MIN_DAY_K)]
    ini = sel("init").set_index("start")
    rst = sel("restarts").set_index("policy")
    dl = sel("delays")
    n_days = len(sel("blocks").query("period == 'day'"))
    per_day = float(final["K"]) / n_days if n_days else math.nan
    return {
        "K": int(final["K"]),
        "days": n_days,
        "normal_per_day": per_day,
        "fa": float(final["fa"]),
        "abs_error": float(final["abs_error"]),
        "bound": float(final["bound"]),
        "bound_data": float(final["bound_data"]),
        "days_to_5pts": math.ceil(C_THM / 0.05) / per_day,
        "days_to_2pts": math.ceil(C_THM / 0.02) / per_day,
        "daily_days": len(days),
        "daily_fa_p10": _q(days["fa"], 0.1),
        "daily_fa_p50": _q(days["fa"], 0.5),
        "daily_fa_p90": _q(days["fa"], 0.9),
        "daily_fa_max": _q(days["fa"], 1.0),
        "daily_share_over_2alpha": _share(days["fa"] > 2 * ALPHA),
        "daily_share_outside_bound": _share(days["error"].abs() > days["bound"]),
        "daily_bound_min": _q(days["bound"], 0.0),
        "init": {
            s: {
                "fa": float(r["fa"]),
                "fa_first_week": float(r["fa_first_week"]),
                "recall": float(r["recall"]),
                "hours_to_rejoin": float(r["hours_to_rejoin"]),
                "updates_to_rejoin": float(r["updates_to_rejoin"]),
                "prop5_min_updates": float(r["prop5_min_updates"]),
            }
            for s, r in ini.iterrows()
        },
        "restarts": {
            p: {"fa": float(r["fa"]), "recall": float(r["recall"]), "bound": float(r["bound"])}
            for p, r in rst.iterrows()
        },
        "delays": [
            {
                "delay_h": float(r["delay_h"]),
                "label_loss": float(r["label_loss"]),
                "fa": float(r["fa"]),
                "fa_labelled": float(r["fa_labelled"]),
                "recall": float(r["recall"]),
                "bound": float(r["bound"]),
            }
            for _, r in dl.iterrows()
        ],
        "width_s": width,
    }


def streams(only: str | None) -> list[Stream]:
    out: list[Stream] = []
    if only in (None, "freeinference"):
        rec = fi.load(fi.WEEKS)
        for model, prov in FI_STRATA:
            st = build("freeinference", f"fi-{model}-{prov}", fi.stratum_runs(rec, model, prov))
            if st is not None:
                out.append(st)
    if only in (None, "burstgpt"):
        raw = bg.read(None)
        t0 = float(raw.attrs["t0"])
        rec = bg.to_records(raw)
        for model, log_type in BG_STRATA:
            tag = f"bg-{model}-{log_type.split()[0]}"
            st = build("burstgpt", tag, bg.stratum_runs(rec, t0, model, log_type))
            if st is not None:
                out.append(st)
        del raw, rec  # the coding-agent calls below need the memory
    if only in (None, "ghcp") and (RESULTS / "ghcp" / "test").exists():
        models = GHCP_STRATA[15.0]
        cols = ["t_obs", "latency_s", "model", "result", "status_code"]
        parts = []
        for d in ghcp.DATES:
            f = pd.read_parquet(ghcp.RAW / "calls_all" / f"date={d}.parquet", columns=cols)
            parts.append(f[f["model"].isin(models)])
        calls = pd.concat(parts, ignore_index=True)
        calls = calls[(calls["t_obs"] >= ghcp.T_FIRST) & (calls["t_obs"] < ghcp.T_END)]
        # Sessions do not enter windows; an empty column keeps the record format.
        rec = ghcp.to_records(calls.assign(session="").reset_index(drop=True))
        for model in models:
            tag = f"ghcp-{model.replace(' ', '-')}"
            st = build("ghcp", tag, ghcp.stratum_runs(rec, model, width=15.0))
            if st is not None:
                out.append(st)
    if only == "chutes":  # opt-in: see the module docstring
        days = range(cu.DEV_DAYS[0], cu.TEST_DAYS[1])
        for tag, *_ in cu.STRATA:
            st = build("chutes", tag, cu.stratum_runs(tag, days))
            if st is not None:
                out.append(st)
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--only", choices=["freeinference", "burstgpt", "ghcp", "chutes"])
    a = ap.parse_args()
    out = OUT_CHUTES if a.only == "chutes" else OUT
    out.mkdir(parents=True, exist_ok=True)
    rows: dict[str, list[dict[str, Any]]] = {
        k: [] for k in ("convergence", "blocks", "init", "restarts", "delays", "weekly_rules")
    }
    checks: dict[str, Any] = {}
    widths: dict[str, float] = {}
    for st in streams(a.only):
        saved = pd.read_parquet(RESULTS / st.dataset / "test" / st.tag / "windows.parquet")
        checks[st.tag] = check(st, saved)
        rows["convergence"] += convergence(st)
        rows["blocks"] += blocks(st)
        rows["init"] += init(st)
        rows["restarts"] += restarts(st)
        rows["delays"] += delays(st)
        rows["weekly_rules"] += weekly_rules(st, saved)
        widths[st.tag] = st.width
        print(f"{st.tag}: {json.dumps(checks[st.tag])}", flush=True)
    tabs = {k: pd.DataFrame(v) for k, v in rows.items()}
    for k, t in tabs.items():
        t.to_csv(out / f"{k}.csv", index=False)
    summary = {
        "exploratory": "written after the registered analyses; not confirmatory",
        "detector": REF,
        "alpha": ALPHA,
        "horizon": H,
        "theorem_constant": C_THM,
        "normal_windows_for": {f"{p}pts": math.ceil(C_THM / (p / 100)) for p in (5, 2, 1)},
        "strata": {t: summarize(t, tabs, w) for t, w in widths.items()},
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=1, default=float))
    (out / "replay_check.json").write_text(json.dumps(checks, indent=1))
    bad = [(t, k) for t, c in checks.items() for k, v in c.items() if not v["alarms_equal"]]
    bad += [(t, k) for t, c in checks.items() for k, v in c.items() if not v["thresholds_equal"]]
    if bad:
        print(f"REPRODUCTION CHECK FAILED: {bad}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
