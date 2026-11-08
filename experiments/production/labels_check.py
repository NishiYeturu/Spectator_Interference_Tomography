"""Checks of the one-year trace's labels-only variant (post hoc, final review 07).

    python -m experiments.production.labels_check

Writes ``results/production/chutes/test-missing-labels/consistency.json``:

- ``decisions_identical``: on every TEST window that the variant and the registered run
  (``test/``) both decided, every detector and rule whose decisions are kept per window (four
  detectors, five rules, at alpha = 0.05) gave the same score, threshold and alarm;
  ``windows_compared`` counts the windows, ``decisions_compared`` the decisions. The variant's detectors are built exactly as registered, so anything else would be
  a defect in the variant;
- ``episodes_identical``: the variant's breach episodes (its truth) are those of the deadline
  reading (``test-missing-deadline/``), whose windows count a request without a TTFT as slow,
  for every detector, rule, alpha and seed that both ran (the deadline reading ran the primary
  alpha only);
- the stratum-days that only the variant has (days whose every window is undetermined for the
  detectors but determined in the truth).
"""

from __future__ import annotations

import json
from typing import Any

import numpy as np
import pandas as pd

from experiments.data import REPO

ROOT = REPO / "results" / "production" / "chutes"
KEYS = ["dataset", "method", "rule", "alpha", "seed", "run_id", "index"]
DECISION = ["score", "threshold", "alarm"]
EPISODE = ["method", "rule", "alpha", "seed", "run_id", "onset", "end", "eligible"]


def _same(a: pd.Series, b: pd.Series) -> bool:
    x, y = a.to_numpy(), b.to_numpy()
    if x.dtype.kind == "f" or y.dtype.kind == "f":
        return bool(np.array_equal(x.astype(float), y.astype(float), equal_nan=True))
    return bool(np.array_equal(x, y))


def main() -> None:
    lab, reg, dl = ROOT / "test-missing-labels", ROOT / "test", ROOT / "test-missing-deadline"
    out: dict[str, Any] = {"strata": {}}
    compared = windows = 0
    settings: set[int] = set()
    decisions_ok = episodes_ok = True
    for d in sorted(p for p in lab.iterdir() if (p / "windows.parquet").exists()):
        a = pd.read_parquet(d / "windows.parquet", columns=KEYS + DECISION)
        b = pd.read_parquet(reg / d.name / "windows.parquet", columns=KEYS + DECISION)
        j = a.merge(b, on=KEYS, suffixes=("", "_reg"), validate="one_to_one")
        same = all(_same(j[c], j[c + "_reg"]) for c in DECISION)
        ea = pd.read_csv(d / "episodes.csv", usecols=EPISODE)
        eb = pd.read_csv(dl / d.name / "episodes.csv", usecols=EPISODE)
        # the deadline reading was run at the primary alpha only: compare the settings both have
        combos = ["method", "rule", "alpha", "seed"]
        both = ea[combos].drop_duplicates().merge(eb[combos].drop_duplicates())
        ea, eb = ea.merge(both), eb.merge(both)
        sa = set(map(tuple, ea.astype(str).to_numpy()))
        sb = set(map(tuple, eb.astype(str).to_numpy()))
        only_variant_days = sorted(set(a["run_id"]) - set(b["run_id"]))
        out["strata"][d.name] = {
            "windows_compared": len(j[["run_id", "index"]].drop_duplicates()),
            "settings_compared_per_window": len(j[["method", "rule"]].drop_duplicates()),
            "decisions_compared": len(j),
            "decisions_identical": same,
            "registered_windows_not_in_variant": int(len(b) - len(j)),
            "episode_rows_compared": len(ea),
            "settings_compared": len(both),
            "episodes_identical_to_deadline": sa == sb and len(ea) > 0,
            "days_only_in_variant": only_variant_days,
        }
        compared += len(j)
        windows += out["strata"][d.name]["windows_compared"]
        settings.add(out["strata"][d.name]["settings_compared_per_window"])
        decisions_ok &= same and len(b) == len(j)
        episodes_ok &= sa == sb and len(ea) > 0
    out.update(
        {
            "post_hoc": "final review 07 (2026-11-07)",
            "windows_compared": windows,
            "settings_compared_per_window": sorted(settings),
            "decisions_compared": compared,
            "decisions_identical": decisions_ok,
            "episodes_identical": episodes_ok,
        }
    )
    (lab / "consistency.json").write_text(json.dumps(out, indent=1))
    print(json.dumps({k: v for k, v in out.items() if k != "strata"}, indent=1))
    if not (decisions_ok and episodes_ok):
        raise SystemExit("labels-only variant: a consistency check failed (see consistency.json)")


if __name__ == "__main__":
    main()
