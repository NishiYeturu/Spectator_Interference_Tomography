"""Command-line interface.

    sit windows  --input requests.csv --width 10 --out windows.csv
    sit fit      --train a.csv b.csv --cal c.csv --width 10 --slo 1.2 --horizon 6 --alpha 0.05 \
                 --out detector.json
    sit replay   --detector detector.json --input windows.csv --width 10

``requests.csv`` needs ``t_complete`` and ``latency`` columns in seconds. ``windows.csv`` is the
format written by ``sit windows``.
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections.abc import Sequence

import numpy as np

from sit.calibrate import DelayedQuantileTracker, PACThreshold, SplitConformal
from sit.detector import Detector
from sit.features import FeatureConfig
from sit.io import load_bundle, read_requests_csv, read_windows_csv, save_bundle, write_windows_csv
from sit.labels import WindowClass, breach_indicator, window_classes
from sit.models import SITForecast
from sit.windows import windows_from_requests

__all__ = ["main"]


def _cmd_windows(a: argparse.Namespace) -> int:
    t, lat = read_requests_csv(a.input)
    series = windows_from_requests(t, lat, a.width, method=a.method)
    write_windows_csv(series, a.out)
    print(f"wrote {len(series)} windows to {a.out}")
    return 0


def _cmd_fit(a: argparse.Namespace) -> int:
    train = [read_windows_csv(p, a.width, run_id=p) for p in a.train]
    cal = [read_windows_csv(p, a.width, run_id=p) for p in a.cal]
    fc = FeatureConfig(slo=a.slo, n_min=a.n_min, use_spread=not a.no_spread)
    model = SITForecast(fc, a.horizon, a.ridge_lambda)
    model.fit(train)
    scores = []
    for s in cal:
        b, d = breach_indicator(s.quantile(0.95), s.n, a.slo, a.n_min)
        cls = window_classes(b, d, a.horizon)
        scores.append(model.score_series(s)[cls == WindowClass.NORMAL])
    normal = np.concatenate(scores) if scores else np.zeros(0)
    if a.calibration == "track":
        calib: SplitConformal | PACThreshold | DelayedQuantileTracker = DelayedQuantileTracker(
            a.alpha, a.eta_frac
        )
    elif a.calibration == "pac":
        calib = PACThreshold(a.alpha, a.delta)
    else:
        calib = SplitConformal(a.alpha)
    calib.fit(normal)
    save_bundle(a.out, model, calib, n_min=a.n_min)
    print(
        f"fitted on {len(train)} run(s); calibrated on {normal.size} normal windows; "
        f"threshold={calib.threshold:.4g}; wrote {a.out}"
    )
    return 0


def _cmd_replay(a: argparse.Namespace) -> int:
    model, calib, n_min = load_bundle(a.detector)
    series = read_windows_csv(a.input, a.width)
    if series.meta.get("filled_windows"):
        print(f"filled {series.meta['filled_windows']} missing window(s) with empty ones",
              file=sys.stderr)  # fmt: skip
    det = Detector(model, calib, slo=model.features.slo, n_min=n_min, horizon=model.horizon)
    out = csv.writer(sys.stdout)
    out.writerow(["index", "t_start", "score", "threshold", "alarm", "in_breach"])
    for d in det.run(series):
        out.writerow(
            [
                d.index,
                d.t_start,
                f"{d.score:.6g}",
                f"{d.threshold:.6g}",
                int(d.alarm),
                int(d.in_breach),
            ]
        )
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="sit", description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)

    w = sub.add_parser("windows", help="aggregate request latencies into windows")
    w.add_argument("--input", required=True)
    w.add_argument("--width", type=float, required=True)
    w.add_argument("--method", choices=["exact", "sketch"], default="exact")
    w.add_argument("--out", required=True)
    w.set_defaults(func=_cmd_windows)

    f = sub.add_parser("fit", help="fit the SIT forecaster and calibrate its threshold")
    f.add_argument("--train", nargs="+", required=True)
    f.add_argument("--cal", nargs="+", required=True)
    f.add_argument("--width", type=float, required=True)
    f.add_argument("--slo", type=float, required=True)
    f.add_argument("--horizon", type=int, default=6)
    f.add_argument("--n-min", type=int, default=20)
    f.add_argument("--alpha", type=float, default=0.05)
    f.add_argument("--calibration", choices=["track", "split", "pac"], default="track")
    f.add_argument("--eta-frac", type=float, default=0.02)
    f.add_argument("--delta", type=float, default=0.1)
    f.add_argument("--ridge-lambda", type=float, default=1.0)
    f.add_argument("--no-spread", action="store_true", help="level-only ablation")
    f.add_argument("--out", required=True)
    f.set_defaults(func=_cmd_fit)

    r = sub.add_parser("replay", help="run a fitted detector over a window series")
    r.add_argument("--detector", required=True)
    r.add_argument("--input", required=True)
    r.add_argument("--width", type=float, required=True)
    r.set_defaults(func=_cmd_replay)

    from sit.ops.cli import add_commands  # the operations platform's commands

    add_commands(sub)
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    rc: int = args.func(args)
    return rc


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
