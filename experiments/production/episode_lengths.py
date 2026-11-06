"""How long were the episodes each forecaster alone detected early? (post hoc, every trace)

Written after the coding agent's registered TEST run, when Model A's forecast-only episodes turned
out to be the long ones. For the TEST run of every production trace, and for the coding agent's
rehearsal (CAL-B standing in for TEST, which its protocol does not count as a result), it pairs
SIT-forecast with SIT-level on every eligible episode (per-run tracking, alpha = 0.05, the
registered primary setting) and reports, for each stratum and outcome (both, only SIT-forecast,
only SIT-level, neither), the number of episodes and their mean length in windows and minutes.
Exploratory: it suggests a hypothesis for a future registered test and tests nothing. Rehearsal
episode files are not committed; ``python -m experiments.production.run ghcp --rehearsal``
regenerates them.

    python -m experiments.production.episode_lengths   # writes results/production/episode_lengths.csv
"""

from __future__ import annotations

import json

import pandas as pd

from experiments.data import REPO

PROD = REPO / "results" / "production"
OUT = PROD / "episode_lengths.csv"
SOURCES = (("freeinference", "test"), ("burstgpt", "test"), ("ghcp", "test"), ("ghcp", "rehearsal"))
OUTCOME = {(True, True): "both", (True, False): "only SIT-forecast",
           (False, True): "only SIT-level", (False, False): "neither"}  # fmt: skip


def lengths(trace: str, source: str) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    root = PROD / trace / source
    if not root.exists():
        return rows
    for d in sorted(p for p in root.iterdir() if (p / "episodes.csv").exists()):
        width = float(json.loads((d / "meta.json").read_text())["width_s"])
        ep = pd.read_csv(d / "episodes.csv")
        ep = ep[(ep["rule"] == "track") & (ep["alpha"] == 0.05) & ep["eligible"]]
        f = ep[ep["method"] == "sit-forecast"].set_index(["run_id", "onset"])
        lv = ep[ep["method"] == "sit-level"].set_index(["run_id", "onset"])
        j = f[["early", "end"]].join(lv[["early"]], rsuffix="_level", how="inner")
        j["windows"] = j["end"] - j.index.get_level_values("onset") + 1
        j["outcome"] = [
            OUTCOME[(bool(a), bool(b))] for a, b in zip(j["early"], j["early_level"], strict=True)
        ]
        for outcome, g in j.groupby("outcome"):
            rows.append({"trace": trace, "source": source, "stratum": d.name, "outcome": outcome,
                         "width_s": width, "episodes": len(g), "mean_windows": g["windows"].mean(),
                         "mean_minutes": g["windows"].mean() * width / 60.0,
                         "median_minutes": g["windows"].median() * width / 60.0})  # fmt: skip
    return rows


def main() -> None:
    rows = [r for trace, source in SOURCES for r in lengths(trace, source)]
    out = pd.DataFrame(rows)
    out.to_csv(OUT, index=False, float_format="%.4g")
    print(out.to_string(index=False))


if __name__ == "__main__":
    main()
