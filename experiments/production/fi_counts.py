"""Traffic counts and integrity checks of the FreeInference trace, all weeks (PROTOCOL_P step 1).

    python -m experiments.production.fi_counts

Outputs no latency statistic: request counts per week and per (model, provider) stratum,
streaming share, duplicate keys, counts of missing or negative TTFT values, and how many 15 s /
1 / 5 / 15 min windows of each stratum would hold at least ``N_MIN`` requests (the window-width
feasibility of PROTOCOL_P section 4). The TTFT column of every week is read, to count invalid
values and to place each request at its observation time (start plus TTFT) for the window
counts; it ran before the registration, which PROTOCOL_P deviation P1 discloses. Output:
``results/production/freeinference/counts.json``.
"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd

from experiments.data import N_MIN, REPO
from experiments.production.freeinference import REQUESTS, WEEKS

OUT = REPO / "results" / "production" / "freeinference"
WIDTHS_S = (15, 60, 300, 900)
COUNT_COLS = ["session_id", "step", "start_ms", "ttft_ms", "model", "provider", "stream"]


def main() -> None:
    frames = []
    for w in WEEKS:
        df = pd.read_parquet(REQUESTS / f"{w}.parquet", columns=COUNT_COLS)
        df["week"] = w
        frames.append(df)
    df = pd.concat(frames, ignore_index=True)
    ttft_missing = df["ttft_ms"].isna()
    ttft_negative = (df["ttft_ms"] < 0).fillna(False)
    dup = df.duplicated(["session_id", "step"], keep=False)
    out: dict[str, object] = {
        "requests": len(df),
        "sessions": int(df["session_id"].nunique()),
        "per_week": df.groupby("week").size().to_dict(),
        "streaming_share": float(df["stream"].mean()),
        "ttft_missing": int(ttft_missing.sum()),
        "ttft_missing_streaming": int((ttft_missing & df["stream"]).sum()),
        "ttft_negative": int(ttft_negative.sum()),
        "duplicate_session_step_rows": int(dup.sum()),
        "start_ms_missing": int(df["start_ms"].isna().sum()),
        "models": int(df["model"].nunique()),
        "providers": sorted(df["provider"].dropna().unique().tolist()),
    }
    st = df[df["stream"] & ~ttft_missing & ~ttft_negative].copy()
    st["t_obs"] = (st["start_ms"] + st["ttft_ms"]) / 1000.0
    strata = []
    for (model, prov), g in st.groupby(["model", "provider"]):
        row: dict[str, object] = {
            "model": model,
            "provider": prov,
            "requests": len(g),
            "weeks_present": int(g["week"].nunique()),
            "per_week": g.groupby("week").size().reindex(WEEKS, fill_value=0).tolist(),
        }
        t = g["t_obs"].to_numpy()
        for width in WIDTHS_S:
            k = np.floor(t / width).astype(np.int64)
            _, counts = np.unique(k, return_counts=True)
            # Windows over the stratum's active span (first to last request), all weeks.
            span = int((k.max() - k.min()) + 1) if len(k) else 0
            row[f"determined_{width}s"] = int((counts >= N_MIN).sum())
            row[f"windows_{width}s"] = span
        strata.append(row)
    strata.sort(key=lambda r: -int(r["requests"]))  # type: ignore[call-overload]
    out["strata"] = strata
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "counts.json").write_text(json.dumps(out, indent=1, default=int))
    print(json.dumps({k: v for k, v in out.items() if k != "strata"}, indent=1, default=int))
    cols = ["model", "provider", "requests", "weeks_present"] + [
        f"determined_{w}s" for w in WIDTHS_S
    ]
    print(pd.DataFrame(strata)[cols].head(25).to_string(index=False))


if __name__ == "__main__":
    main()
