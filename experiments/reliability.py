"""Fault injection for the streaming monitor: what each operational fault does to its decisions.

    python -m experiments.reliability

Synthetic streams (``sit.synthetic``, a queueing simulation with injected slowdowns), the
SIT-forecast detector with the delayed-feedback tracker, 15 s windows, H = 4. Each scenario
perturbs one thing and reports the false-alarm rate on normal windows, early recall, and the
quantity the fault is about, against an unperturbed baseline on the same seeds:

- ``surge``: the request rate triples for 10 minutes (no slowdown);
- ``missing``: 30% of windows lose all their requests (telemetry gap);
- ``late``: requests reach the windower up to 30 s late (out of order); late ones are dropped;
- ``skew``: half the requests come from a source whose clock is 7 s ahead;
- ``timeouts``: latencies above 2x the SLO are censored at that cap, as a client timeout would;
- ``restart``: the detector restarts every 30 minutes, from a checkpoint or from the
  calibration threshold (cold);
- ``storm``: every score jumps above the calibrated range for 20 minutes (a broken feature);
  the longest run of alarms is compared with Proposition 6's bound;
- ``quiet``: scores drop below the range for 1 hour, then return. The threshold's fall is
  compared with the most Proposition 5 allows (``eta alpha`` per normal update, and no lower than
  Lemma 1's floor), and the false-alarm rate on normal windows afterwards is reported.

Output: ``results/reliability/scenarios.csv``. Synthetic; checks behaviour, not field reliability.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from experiments.data import REPO
from sit.calibrate import DelayedQuantileTracker
from sit.checkpoint import load, save
from sit.detector import Detector
from sit.features import FeatureConfig
from sit.labels import WindowClass, breach_indicator, episodes, window_classes
from sit.metrics import evaluate_alarms
from sit.models import ScoreModel, ScoreStream, SITForecast
from sit.synthetic import SyntheticConfig, simulate
from sit.windows import StreamingWindower, WindowSeries, windows_from_requests

OUT = REPO / "results" / "reliability"
W, H, NMIN, ALPHA = 15.0, 4, 20, 0.05
CFG = SyntheticConfig(duration_s=7200.0, warmup_s=120.0)
QUIET = 240  # windows: 1 hour of a 472-window (2 h) stream


def _series(tc: np.ndarray, lat: np.ndarray) -> WindowSeries:
    return windows_from_requests(tc, lat, W, t0=120.0, t1=CFG.duration_s)


def _setup():  # type: ignore[no-untyped-def]
    train = [simulate(CFG, s) for s in (1, 2, 3)]
    ts = [_series(r.t_complete, r.latency) for r in train]
    slo = float(np.nanquantile(np.concatenate([s.quantile(0.95) for s in ts]), 0.9))
    model = SITForecast(FeatureConfig(slo=slo, n_min=NMIN), horizon=H, ridge_lambda=1.0)
    model.fit(ts)
    cal = _series(simulate(CFG, 4).t_complete, simulate(CFG, 4).latency)
    b, d = breach_indicator(cal.quantile(0.95), cal.n, slo, NMIN)
    sc = model.score_series(cal)[window_classes(b, d, H) == WindowClass.NORMAL]
    tr = DelayedQuantileTracker(ALPHA)
    tr.fit(sc)
    return model, tr, slo


def _score(series: WindowSeries, alarms: np.ndarray, slo: float) -> dict[str, float]:
    b, d = breach_indicator(series.quantile(0.95), series.n, slo, NMIN)
    cls = window_classes(b, d, H)
    m, _ = evaluate_alarms(alarms, cls, episodes(b, d, H), H, W)
    return {"fa_rate": m.fa_rate, "early_recall": m.early_recall, "n_normal": m.n_normal,
            "n_eligible": m.n_eligible}  # fmt: skip


def _run(model: ScoreModel, tr, slo: float, series: WindowSeries) -> np.ndarray:  # type: ignore[no-untyped-def]
    det = Detector(model, tr, slo=slo, n_min=NMIN, horizon=H)
    return np.array([x.alarm for x in det.run(series)])


class _Shifted(ScoreModel):
    """Wraps a model and adds ``shift`` to scores in windows ``[i0, i1)`` (a broken feature)."""

    def __init__(self, base: ScoreModel, i0: int, i1: int, shift: float) -> None:
        self.base, self.i0, self.i1, self.shift = base, i0, i1, shift
        self.name = base.name

    def stream(self) -> ScoreStream:
        inner, i0, i1, shift = self.base.stream(), self.i0, self.i1, self.shift

        class S(ScoreStream):
            k = 0

            def update(self, w):  # type: ignore[no-untyped-def]
                s = inner.update(w)
                out = s + shift if i0 <= S.k < i1 else s
                S.k += 1
                return out

        return S()


def main() -> None:
    model, tr, slo = _setup()
    rows = []
    seeds = (11, 12, 13, 14, 15)
    for seed in seeds:
        run = simulate(CFG, seed)
        tc, lat = run.t_complete, run.latency
        base = _series(tc, lat)
        rows.append(
            {"scenario": "baseline", "seed": seed, **_score(base, _run(model, tr, slo, base), slo)}
        )

        # Surge: triple the rate for 10 minutes by adding two shifted copies of that stretch.
        rng = np.random.default_rng(seed)
        sel = (tc >= 3000) & (tc < 3600)
        extra_t = np.concatenate([tc[sel] + rng.uniform(0, 1, sel.sum()) for _ in range(2)])
        extra_l = np.concatenate([lat[sel]] * 2)
        s2 = _series(np.r_[tc, extra_t], np.r_[lat, extra_l])
        rows.append(
            {"scenario": "surge", "seed": seed, **_score(s2, _run(model, tr, slo, s2), slo)}
        )

        # Missing telemetry: 30% of windows lose all requests.
        k = np.floor((tc - 120.0) / W).astype(int)
        gone = rng.random(k.max() + 2) < 0.3
        keep = ~gone[np.clip(k, 0, len(gone) - 1)]
        s3 = _series(tc[keep], lat[keep])
        rows.append({"scenario": "missing", "seed": seed, "windows_lost": float(gone.mean()),
                     **_score(s3, _run(model, tr, slo, s3), slo)})  # fmt: skip

        # Late arrival: each request reaches the windower up to 30 s late, out of order.
        arrive = tc + rng.uniform(0, 30, len(tc))
        order = np.argsort(arrive)
        win = StreamingWindower(W, t0=120.0)
        for i in order:
            win.add(float(tc[i]), float(lat[i]))
            win.flush_until(float(arrive[i]) - W)  # emit windows that closed one window ago
        late = win.dropped_late / len(tc)
        rows.append({"scenario": "late", "seed": seed, "requests_dropped_late": late})

        # Clock skew: half of the requests are stamped 7 s ahead.
        skewed = tc + np.where(rng.random(len(tc)) < 0.5, 7.0, 0.0)
        s5 = _series(skewed, lat)
        rows.append({"scenario": "skew", "seed": seed, **_score(s5, _run(model, tr, slo, s5), slo)})

        # Timeouts: censor at 2 x SLO.
        s6 = _series(tc, np.minimum(lat, 2 * slo))
        rows.append({"scenario": "timeouts", "seed": seed, "censored_share": float((lat > 2 * slo).mean()),
                     **_score(s6, _run(model, tr, slo, s6), slo)})  # fmt: skip

        # Restarts every 30 min (120 windows): from a checkpoint, or cold from the CAL threshold.
        import tempfile
        from pathlib import Path

        for mode in ("checkpoint", "cold"):
            alarms = []
            det = Detector(model, tr, slo=slo, n_min=NMIN, horizon=H)
            with tempfile.TemporaryDirectory() as td:
                for i, w in enumerate(base.summaries()):
                    if i and i % 120 == 0:
                        if mode == "checkpoint":
                            save(det, Path(td) / "d.ckpt")
                            det = load(Path(td) / "d.ckpt")
                        else:
                            det = Detector(model, tr, slo=slo, n_min=NMIN, horizon=H)
                    alarms.append(det.update(w).alarm)
            rows.append({"scenario": f"restart-{mode}", "seed": seed,
                         **_score(base, np.array(alarms), slo)})  # fmt: skip

        # Alarm storm: scores jump far above the calibrated range for 80 windows.
        i0 = 200
        storm = _Shifted(model, i0, i0 + 80, shift=10 * tr.score_range)
        a7 = _run(storm, tr, slo, base)
        # Proposition speed bounds runs of false alarms: consecutive normal windows that all
        # alarm (other windows give no feedback and are skipped), by H + ceil(x) (the first
        # statement, H + 1 + floor(x), was one window too large at integer x).
        b7, d7 = breach_indicator(base.quantile(0.95), base.n, slo, NMIN)
        cls7 = window_classes(b7, d7, H)
        longest = run_len = 0
        for x, c in zip(a7[i0 : i0 + 80], cls7[i0 : i0 + 80], strict=True):
            if c != WindowClass.NORMAL:
                continue
            run_len = run_len + 1 if x else 0
            longest = max(longest, run_len)
        bound = H + math.ceil(round((1 / 0.02 + ALPHA * (H + 1)) / (1 - ALPHA), 9))
        rows.append({"scenario": "storm", "seed": seed, "longest_alarm_run": float(longest),
                     "prop6_bound": float(bound)})  # fmt: skip

        # Quiet: scores drop far below the range for Q windows (1 h), then return.
        q = QUIET
        quiet = _Shifted(model, 0, q, shift=-10 * tr.score_range)
        det = Detector(quiet, tr, slo=slo, n_min=NMIN, horizon=H)
        dec = list(det.run(base))
        b, d = breach_indicator(base.quantile(0.95), base.n, slo, NMIN)
        cls = window_classes(b, d, H)
        after = [
            (x.alarm, c) for x, c in zip(dec[q:], cls[q:], strict=True) if c == WindowClass.NORMAL
        ]
        fa_after = float(np.mean([a for a, _ in after])) if after else math.nan
        # The threshold at decision q-1 includes the labels of windows 0..q-2-H (decide first,
        # labels H windows late).
        n_upd = int((cls[: q - H - 1] == WindowClass.NORMAL).sum())
        floor_gap = dec[0].threshold - (tr.lo - tr.eta * ALPHA * (H + 1))
        rows.append({"scenario": "quiet", "seed": seed, "fa_rate_after": fa_after,
                     "tau_drop": float(dec[0].threshold - dec[q - 1].threshold),
                     "prop5_max_drop": float(min(tr.eta * ALPHA * n_upd, floor_gap))})  # fmt: skip
    df = pd.DataFrame(rows)
    OUT.mkdir(parents=True, exist_ok=True)
    df.to_csv(OUT / "scenarios.csv", index=False)
    summary = df.groupby("scenario").mean(numeric_only=True).drop(columns="seed")
    summary.to_csv(OUT / "summary.csv")
    print(summary.round(4).to_string())


if __name__ == "__main__":
    main()
