"""One breach episode of the one-year serving trace, for the manuscript's figure (descriptive).

    python -m experiments.production.chutes_episode

Which episode is shown is fixed by a rule, not chosen by looking: the first eligible TEST episode,
in time order, of the stratum with the most requests per window (DeepSeek-V3-0324-TEE), under the
registered primary setting (per-run tracking, alpha = 0.05, seed 0). For the two hours before its
onset and one hour after, the file holds each 300 s window's request count, p75, p90 and p95
(recomputed from the extract by the registered run's own code), the SLO, and SIT-forecast's and SIT-level's scores, thresholds and
alarms from the registered TEST run. Output: ``results/production/chutes/test/figure_episode.csv``.
Needs the local extract (``python -m experiments.production.chutes extract --test``).
"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd

from experiments.data import REPO
from experiments.production.chutes import WIDTH_S, stratum_runs

ROOT = REPO / "results" / "production" / "chutes" / "test"
STRATUM = "cu-deepseek-v3-0324-tee"
BEFORE, AFTER = 24, 12  # windows (2 h before the onset, 1 h after)


def first_episode() -> tuple[str, int]:
    ep = pd.read_csv(ROOT / STRATUM / "episodes.csv")
    sel = ep[(ep["method"] == "sit-forecast") & (ep["rule"] == "track") & np.isclose(ep["alpha"], 0.05)
             & (ep["seed"] == 0) & ep["eligible"] & ep["run_id"].str.contains("/day3[2-6]")]  # fmt: skip
    sel = sel.assign(day=sel["run_id"].str[-3:].astype(int)).sort_values(["day", "onset"])
    sel = sel[sel["day"] >= 324]
    r = sel.iloc[0]
    return str(r["run_id"]), int(r["onset"])


def main() -> None:
    run_id, onset = first_episode()
    day = int(run_id[-3:])
    (run,) = stratum_runs(STRATUM, [day])  # the same windows and quantiles as the registered run
    ser = run.series
    lo, hi = max(0, onset - BEFORE), min(len(ser) - 1, onset + AFTER)
    idx = np.arange(lo, hi + 1)
    out = pd.DataFrame({"index": idx, "n": ser.n[idx], "p75": ser.quantile(0.75)[idx],
                        "p90": ser.quantile(0.9)[idx], "p95": ser.quantile(0.95)[idx]})  # fmt: skip
    w = pd.read_parquet(ROOT / STRATUM / "windows.parquet")
    w = w[(w["run_id"] == run_id) & (w["rule"] == "track") & np.isclose(w["alpha"], 0.05)
          & (w["seed"] == 0)]  # fmt: skip
    for meth, tag in (("sit-forecast", "f"), ("sit-level", "l")):
        g = w[w["method"] == meth].set_index("index")[["score", "threshold", "alarm", "p95"]]
        g.columns = [f"{tag}_{c}" for c in g.columns]
        out = out.merge(g, left_on="index", right_index=True, how="left")
    meta = json.loads((ROOT / STRATUM / "meta.json").read_text())
    out["slo_s"] = meta["slo_s"]
    out["onset_index"] = onset
    out["run_id"] = run_id
    out["minutes_from_onset"] = (out["index"] - onset) * WIDTH_S / 60
    out.to_csv(ROOT / "figure_episode.csv", index=False)
    gap = (out["p95"] - out["f_p95"]).abs().max()
    print(
        run_id,
        "onset window",
        onset,
        f"(recomputed p95 differs from the run's by at most {gap:.2g} s)",
    )


if __name__ == "__main__":
    main()
