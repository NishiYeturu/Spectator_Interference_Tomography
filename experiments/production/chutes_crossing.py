"""Which statistic left its normal range first before each breach? (exploratory, post hoc)

    python -m experiments.production.chutes_crossing [--width 300|60]

On the one-year trace (Study P4), for every eligible TEST episode of the six registered strata,
look back over the windows *before* the onset, at most ``LOOKBACK`` of them (one hour) and never
past the end of the previous breach in the same run, and find the first window in which the
p90-p75 spread exceeded its normal range and the first in which the p95 did. "Normal range" is a
stratum's 95th percentile of that statistic over its normal TRAIN windows (determined, no breach
now or within the horizon), Campaign B's HB4 definition, which this repeats without injection
times. Each episode falls in one of six categories: spread earlier, p95 earlier, same window,
spread only, p95 only, neither. The sign test compares "spread earlier" with "p95 earlier" among
episodes where both crossed.

A first version of this script (reviewed in the final AI review pass) included the onset window,
where the p95 is above the SLO and therefore above its normal range by construction, and let the
lookback run into an earlier episode; both tilted the counts toward "p95 first". This version
excludes both. Windows and labels come from the registered run's own code (``stratum_runs``,
``labels``) with the registered SLO. Needs the local extract. Output:
``results/production/chutes/test/crossing.json`` (``crossing_w60.json`` for 60 s windows).
"""

from __future__ import annotations

import argparse
import json

import numpy as np
from scipy.stats import binomtest

from experiments.data import N_MIN, REPO
from experiments.evaluate import labels, slo_rule
from experiments.production.chutes import STRATA, TEST_DAYS, stratum_runs
from sit.labels import WindowClass

ROOT = REPO / "results" / "production" / "chutes" / "test"
CATS = ("spread_earlier", "p95_earlier", "same_window", "spread_only", "p95_only", "neither")


def classify(spread_hit: np.ndarray, p95_hit: np.ndarray) -> str:
    """Category of one episode from the boolean crossing indicators of its lookback windows."""
    s = np.flatnonzero(spread_hit)
    p = np.flatnonzero(p95_hit)
    if len(s) and len(p):
        return "spread_earlier" if s[0] < p[0] else "p95_earlier" if p[0] < s[0] else "same_window"
    if len(s):
        return "spread_only"
    if len(p):
        return "p95_only"
    return "neither"


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--width", type=float, default=300.0)
    a = ap.parse_args()
    lookback = round(3600.0 / a.width)
    out: dict[str, object] = {"post_hoc": True, "width_s": a.width, "lookback_windows": lookback}
    tot = dict.fromkeys(CATS, 0)
    for tag, *_rest in STRATA:
        runs = stratum_runs(tag, range(282, TEST_DAYS[1]), width=a.width)
        train = [r for r in runs if r.split == "train"]
        if a.width == 300.0:
            meta = json.loads((ROOT / tag / "meta.json").read_text())
            slo = float(meta["slo_s"])
        else:
            slo = slo_rule(train, 0.9)
        sp_n, p_n = [], []
        for r in train:
            normal = np.asarray(labels(r.series, slo).classes) == WindowClass.NORMAL
            sp_n.append((r.series.quantile(0.9) - r.series.quantile(0.75))[normal])
            p_n.append(r.series.quantile(0.95)[normal])
        s_star = float(np.quantile(np.concatenate(sp_n), 0.95))
        p_star = float(np.quantile(np.concatenate(p_n), 0.95))
        res = dict.fromkeys(CATS, 0)
        for r in (r for r in runs if r.split == "test"):
            lab = labels(r.series, slo)
            spread = r.series.quantile(0.9) - r.series.quantile(0.75)
            p95 = r.series.quantile(0.95)
            det = r.series.n >= N_MIN
            prev_end = -1
            for e in lab.episodes:
                if e.eligible:
                    lo = max(0, e.onset - lookback, prev_end + 1)
                    idx = np.arange(lo, e.onset)  # the onset window itself is excluded
                    res[
                        classify(det[idx] & (spread[idx] > s_star), det[idx] & (p95[idx] > p_star))
                    ] += 1
                prev_end = e.end
        out[tag] = res | {"slo_s": slo, "spread_threshold_s": s_star, "p95_threshold_s": p_star}
        for k in CATS:
            tot[k] += res[k]
        print(tag, res, flush=True)
    a_, b_ = tot["spread_earlier"], tot["p95_earlier"]
    out["total"] = tot | {
        "sign_p_both_crossed": float(binomtest(a_, a_ + b_, 0.5).pvalue) if a_ + b_ else 1.0
    }
    print("total", out["total"])
    name = "crossing.json" if a.width == 300.0 else f"crossing_w{int(a.width)}.json"
    (ROOT / name).write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
