"""Development-period exploration of the one-year serving trace (PROTOCOL_P4 step 2): days 282-323.

    python -m experiments.production.chutes_dev

For each registered stratum (``experiments.production.chutes.STRATA``): requests and the share
without a TTFT, requests per window, determined windows, the SLO that the original rule gives on
TRAIN (and the 0.8 and 0.95 sensitivity rules), and breach episodes (all, eligible) in TRAIN,
CAL-A and CAL-B, at the primary 300 s width and the secondary 60 s. No TEST day is read: the
extraction of TEST days is a separate command run after registration. Output:
``results/production/chutes/dev.json``.
"""

from __future__ import annotations

import json

import numpy as np

from experiments.data import N_MIN, REPO
from experiments.evaluate import labels, slo_rule
from experiments.production.chutes import DEV_DAYS, STRATA, stratum_runs

OUT = REPO / "results" / "production" / "chutes"


def split_summary(runs, slo):  # type: ignore[no-untyped-def]
    out = {}
    for split in ("train", "cal_a", "cal_b"):
        rs = [r for r in runs if r.split == split]
        det = sum(int((r.series.n >= N_MIN).sum()) for r in rs)
        brw = eps = elig = 0
        per_day: dict[int, int] = {}
        for r in rs:
            lab = labels(r.series, slo)
            p95 = r.series.quantile(0.95)
            brw += int(((r.series.n >= N_MIN) & (p95 > slo)).sum())
            eps += len(lab.episodes)
            elig += sum(e.eligible for e in lab.episodes)
            per_day[int(r.extra["day"])] = sum(e.eligible for e in lab.episodes)  # type: ignore[call-overload]
        out[split] = {
            "days": len(rs),
            "windows": sum(len(r.series) for r in rs),
            "determined": det,
            "breach_windows": brw,
            "episodes": eps,
            "eligible": elig,
            "eligible_per_day": per_day,
        }
    return out


def main() -> None:
    days = range(*DEV_DAYS)
    res: dict[str, object] = {"days": list(DEV_DAYS), "strata": {}}
    for tag, chute_id, name, endpoint in STRATA:
        entry: dict[str, object] = {"chute_id": chute_id, "model": name, "endpoint": endpoint}
        for width in (300.0, 60.0):
            runs = stratum_runs(tag, days, width=width)
            train = [r for r in runs if r.split == "train"]
            slo = slo_rule(train, 0.9)
            n = np.concatenate([r.series.n for r in runs])
            entry[f"w{int(width)}"] = {
                "requests": int(sum(int(r.extra["n_requests"]) for r in runs)),  # type: ignore[call-overload]
                "without_ttft": int(sum(int(r.extra["n_without_ttft"]) for r in runs)),  # type: ignore[call-overload]
                "requests_per_window_median": float(np.median(n)),
                "requests_per_window_p10": float(np.quantile(n, 0.1)),
                "slo_s": slo,
                "slo_sensitivity_s": {q: slo_rule(train, q) for q in (0.8, 0.95)},
                "splits": split_summary(runs, slo),
            }
        res["strata"][tag] = entry  # type: ignore[index]
        w = entry["w300"]
        print(tag, json.dumps({k: w[k] for k in ("requests", "slo_s")}),  # type: ignore[index]
              {s: (v["determined"], v["episodes"], v["eligible"]) for s, v in w["splits"].items()},  # type: ignore[index]
              flush=True)  # fmt: skip
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "dev.json").write_text(json.dumps(res, indent=1, default=float))


if __name__ == "__main__":
    main()
