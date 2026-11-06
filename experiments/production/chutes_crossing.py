"""Which statistic left its normal range first before each breach? (exploratory, post hoc)

    python -m experiments.production.chutes_crossing

On the one-year trace (Study P4), for every eligible TEST episode of the six registered strata,
look back from the onset window up to ``LOOKBACK`` windows (one hour) and find the first window in
which the p90-p75 spread exceeded its normal range, and the first in which the p95 did. "Normal
range" is a stratum's 95th percentile of that statistic over its normal TRAIN windows (determined,
no breach now or within the horizon), the same definition as Campaign B's HB4, which this repeats
without injection times. Each episode is classified as spread first, p95 first, same window, or
neither within the hour; the spread-first and p95-first counts get an exact two-sided sign test.
Windows and labels come from the registered run's own code (``stratum_runs``, ``labels``) with the
registered SLO. Not registered: a description of the episodes the forecasters faced, written after
the registered analyses. Needs the local extract. Output:
``results/production/chutes/test/crossing.json``.
"""

from __future__ import annotations

import json

import numpy as np
from scipy.stats import binomtest

from experiments.data import N_MIN, REPO
from experiments.evaluate import labels
from experiments.production.chutes import STRATA, TEST_DAYS, stratum_runs
from sit.labels import WindowClass

ROOT = REPO / "results" / "production" / "chutes" / "test"
LOOKBACK = 12  # windows of 300 s: one hour


def main() -> None:
    out: dict[str, object] = {"post_hoc": True, "lookback_windows": LOOKBACK}
    tot = {"spread_first": 0, "p95_first": 0, "same_window": 0, "neither": 0}
    for tag, *_rest in STRATA:
        meta = json.loads((ROOT / tag / "meta.json").read_text())
        slo = float(meta["slo_s"])
        runs = stratum_runs(tag, range(282, TEST_DAYS[1]))
        train = [r for r in runs if r.split == "train"]
        sp_n, p_n = [], []
        for r in train:
            lab = labels(r.series, slo)
            normal = np.asarray(lab.classes) == WindowClass.NORMAL
            sp_n.append((r.series.quantile(0.9) - r.series.quantile(0.75))[normal])
            p_n.append(r.series.quantile(0.95)[normal])
        s_star = float(np.quantile(np.concatenate(sp_n), 0.95))
        p_star = float(np.quantile(np.concatenate(p_n), 0.95))
        res = {"spread_first": 0, "p95_first": 0, "same_window": 0, "neither": 0}
        for r in (r for r in runs if r.split == "test"):
            lab = labels(r.series, slo)
            spread = r.series.quantile(0.9) - r.series.quantile(0.75)
            p95 = r.series.quantile(0.95)
            det = r.series.n >= N_MIN
            for e in lab.episodes:
                if not e.eligible:
                    continue
                lo = max(0, e.onset - LOOKBACK)
                idx = np.arange(lo, e.onset + 1)
                s_hit = idx[det[idx] & (spread[idx] > s_star)]
                p_hit = idx[det[idx] & (p95[idx] > p_star)]
                fs = s_hit[0] if len(s_hit) else None
                fp = p_hit[0] if len(p_hit) else None
                if fs is None and fp is None:
                    res["neither"] += 1
                elif fp is None or (fs is not None and fs < fp):
                    res["spread_first"] += 1
                elif fs is None or fp < fs:
                    res["p95_first"] += 1
                else:
                    res["same_window"] += 1
        out[tag] = res | {"spread_threshold_s": s_star, "p95_threshold_s": p_star}
        for k in tot:
            tot[k] += res[k]
        print(tag, res, flush=True)
    a, b = tot["spread_first"], tot["p95_first"]
    out["total"] = tot | {"sign_p": float(binomtest(a, a + b, 0.5).pvalue) if a + b else 1.0}
    print("total", out["total"])
    (ROOT / "crossing.json").write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
