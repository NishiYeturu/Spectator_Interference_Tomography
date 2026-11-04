"""Feasibility check of Campaign B's schedule on its excluded pilot run (docs/PROTOCOL_B.md, 9).

    python -m experiments.pilot_b [--run data/testbed/campaign-2026-11b/b-pilot]

The pilot is not part of any analysis. It answers one design question before the protocol is
committed: with the denser interference schedule, how many eligible breach episodes does a run
hold under candidate SLO rules? The rules are applied to the pilot's own windows as a stand-in for
the TRAIN runs: the 90th and 80th percentiles of window p95 (Campaign A's primary and sensitivity
rules) and an operational rule, three times the median p95 of the windows outside injected
disturbances ("latency tripled"). Output: ``results/planning/pilot_b.json``.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from experiments.data import N_MIN, REPO, WIDTH_S, load_testbed_run
from experiments.evaluate import labels

OUT = REPO / "results" / "planning"
DEFAULT_RUN = REPO / "data" / "testbed" / "campaign-2026-11b" / "b-pilot"


def summarize(run_dir: Path) -> dict[str, object]:
    run = load_testbed_run(run_dir, "pilot")
    p95 = run.series.quantile(0.95)
    det = run.series.n >= N_MIN
    t0 = np.arange(len(p95)) * WIDTH_S
    inside = np.zeros(len(p95), dtype=bool)
    for e in run.episodes:
        inside |= (t0 + WIDTH_S > float(e["start"])) & (t0 < float(e["end"]))
    quiet = det & ~inside
    rules = {
        "q0.9": float(np.nanquantile(p95[det], 0.9)),
        "q0.8": float(np.nanquantile(p95[det], 0.8)),
        "3x quiet median": 3.0 * float(np.nanmedian(p95[quiet])),
    }
    out: dict[str, object] = {
        "run": run.run_id,
        "windows": int(len(p95)),
        "determined": int(det.sum()),
        "injected": len(run.episodes),
        "quiet_median_p95_s": float(np.nanmedian(p95[quiet])),
        "rules": {},
    }
    for name, slo in rules.items():
        lab = labels(run.series, slo)
        eps = lab.episodes
        out["rules"][name] = {  # type: ignore[index]
            "slo_s": round(slo, 3),
            "breach_windows": int(np.nansum(det & (p95 > slo))),
            "episodes": len(eps),
            "eligible": int(sum(e.eligible for e in eps)),
        }
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--run", type=Path, default=DEFAULT_RUN)
    a = ap.parse_args()
    res = summarize(a.run)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "pilot_b.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
