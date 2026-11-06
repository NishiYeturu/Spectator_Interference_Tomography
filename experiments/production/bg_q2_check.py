"""Recompute the BurstGPT column statistics of PROTOCOL_P2.md section 2 over all 110 days and
over the development days 0-76 alone (deviation Q2, audit F10).

    python -m experiments.production.bg_q2_check

The protocol's section 2 describes the `Elapsed time` column with statistics that, as it turned
out, were computed over every day, TEST days included, before the registration. This script makes
those figures reproducible and shows what the development days alone give. It reads no window,
SLO, breach or episode. Output: ``results/production/burstgpt/q2_check.json``.
"""

from __future__ import annotations

import json

import numpy as np

from experiments.data import REPO
from experiments.production import burstgpt as bg

OUT = REPO / "results" / "production" / "burstgpt" / "q2_check.json"


def column_stats(raw) -> dict[str, float | int]:  # type: ignore[no-untyped-def]
    ok = raw["Response tokens"] > 0
    el = raw.loc[ok, "Elapsed time"].to_numpy(float)
    tok = raw.loc[ok, "Response tokens"].to_numpy(float)
    zero = el == 0
    pos = el > 0
    return {
        "requests": len(raw),
        "successful": int(ok.sum()),
        "elapsed_missing": int(np.isnan(el).sum()),
        "elapsed_negative": int((el < 0).sum()),
        "elapsed_zero": int(zero.sum()),
        "median_response_tokens_zero_elapsed": float(np.median(tok[zero])),
        "median_response_tokens_positive_elapsed": float(np.median(tok[pos])),
        "median_tokens_per_second_positive_elapsed": float(np.median(tok[pos] / el[pos])),
    }


def main() -> None:
    raw = bg.read()
    out = {
        "all_days": column_stats(raw),
        "development_days_0_76": column_stats(raw[raw["day"] < bg.TEST_DAYS.start]),
        "note": "Deviation Q2 of docs/PROTOCOL_P2.md; descriptive column statistics only.",
    }
    OUT.write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
