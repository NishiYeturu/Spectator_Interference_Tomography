"""Synthetic checks of the guarantees (labeled SYNTHETIC everywhere they appear).

S1  G1 and G2 on exchangeable i.i.d. scores: realized false-alarm probability of the split
    threshold and the violation frequency of the PAC threshold, over many calibration draws.
S2  G3 under drift: long synthetic serving streams whose service time drifts upward; split
    conformal versus delayed-feedback tracking, with the Theorem 3 bound.

    python -m experiments.run_synthetic
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
from scipy import stats

from experiments.data import HORIZON, N_MIN, REPO, WIDTH_S
from sit.calibrate import (
    DelayedQuantileTracker,
    SplitConformal,
    pac_rank,
    tracking_bound,
)
from sit.detector import Detector
from sit.features import FeatureConfig
from sit.labels import WindowClass, breach_indicator, window_classes
from sit.models import SITForecast
from sit.synthetic import SyntheticConfig, simulate
from sit.windows import windows_from_requests

OUT = REPO / "results" / "synthetic"


def s1(reps: int = 20000, seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    rows = []
    for n in (50, 200, 1000):
        for alpha in (0.01, 0.05, 0.1):
            cal = rng.standard_t(df=3, size=(reps, n))
            srt = np.sort(cal, axis=1)
            test = rng.standard_t(df=3, size=reps)
            k = math.ceil((n + 1) * (1 - alpha))
            split_rate = float(np.mean(test > srt[:, k - 1])) if k <= n else 0.0
            kp = pac_rank(n, alpha, 0.1)
            if kp is None:
                pac_violation = float("nan")
            else:
                # Exact conditional FA probability for Student t: P(T > tau).
                cond = stats.t.sf(srt[:, kp - 1], df=3)
                pac_violation = float(np.mean(cond > alpha))
            rows.append(
                {
                    "n": n,
                    "alpha": alpha,
                    "split_fa": split_rate,
                    "split_lower": alpha - 1 / (n + 1) if k <= n else 0.0,
                    "pac_delta": 0.1,
                    "pac_violation": pac_violation,
                    "reps": reps,
                }
            )
    return pd.DataFrame(rows)


def _series(cfg: SyntheticConfig, seed: int):  # type: ignore[no-untyped-def]
    run = simulate(cfg, seed)
    return windows_from_requests(
        run.t_complete, run.latency, WIDTH_S, t0=cfg.warmup_s, t1=cfg.duration_s
    )


S2_ALPHA = 0.05  # target false-alarm rate of the drift check


def s2(seed: int = 0) -> tuple[pd.DataFrame, pd.DataFrame]:
    base = SyntheticConfig(duration_s=3600.0, rate=6.0, episodes_per_hour=8.0)
    drift = SyntheticConfig(
        duration_s=6 * 3600.0, rate=6.0, episodes_per_hour=8.0, drift_per_hour=0.08
    )
    train = [_series(base, seed + i) for i in range(4)]
    cal = [_series(base, seed + 10 + i) for i in range(2)]
    vals = np.concatenate([s.quantile(0.95)[s.n >= N_MIN] for s in train])
    slo = float(np.quantile(vals[np.isfinite(vals)], 0.9))
    model = SITForecast(FeatureConfig(slo=slo, n_min=N_MIN), HORIZON)
    model.fit(train)
    normal = []
    for s in cal:
        b, d = breach_indicator(s.quantile(0.95), s.n, slo, N_MIN)
        cls = window_classes(b, d, HORIZON)
        sc = model.score_series(s)
        normal.append(sc[(cls == WindowClass.NORMAL) & np.isfinite(sc)])
    cal_scores = np.concatenate(normal)
    rows, traj = [], []
    for rep in range(5):
        test = _series(drift, seed + 100 + rep)
        b, d = breach_indicator(test.quantile(0.95), test.n, slo, N_MIN)
        cls = window_classes(b, d, HORIZON)
        for name, calib in (
            ("split", SplitConformal(S2_ALPHA)),
            ("track", DelayedQuantileTracker(S2_ALPHA)),
        ):
            calib.fit(cal_scores)
            det = Detector(model, calib, slo=slo, n_min=N_MIN, horizon=HORIZON)
            dec = list(det.run(test))
            alarms = np.array([x.alarm for x in dec])
            norm = cls == WindowClass.NORMAL
            k = int(norm.sum())
            fa = int((alarms & norm).sum())
            bound = (
                tracking_bound(det.calibrator.score_range, det.calibrator.eta, HORIZON, k)
                if name == "track"
                else float("nan")
            )
            rows.append(
                {
                    "rep": rep,
                    "rule": name,
                    "alpha": S2_ALPHA,
                    "normal_windows": k,
                    "false_alarms": fa,
                    "fa_rate": fa / k if k else float("nan"),
                    "bound": bound,
                    "breach_fraction": float(b[d].mean()),
                }
            )
            hour = (np.arange(len(test)) * WIDTH_S // 3600).astype(int)
            for h in np.unique(hour):
                m = norm & (hour == h)
                if m.sum():
                    traj.append(
                        {
                            "rep": rep,
                            "rule": name,
                            "hour": int(h),
                            "fa_rate": float((alarms & m).sum() / m.sum()),
                        }
                    )
    return pd.DataFrame(rows), pd.DataFrame(traj)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    a = s1()
    a.to_csv(OUT / "s1_exchangeable.csv", index=False)
    b, traj = s2()
    b.to_csv(OUT / "s2_drift.csv", index=False)
    traj.to_csv(OUT / "s2_drift_hourly.csv", index=False)
    print(a.round(4).to_string(index=False))
    print(b.groupby("rule")[["fa_rate", "bound"]].mean().round(4))


if __name__ == "__main__":
    main()
