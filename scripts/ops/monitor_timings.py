"""The monitor's own timings over a period, from Prometheus (review 04, section 4: "E1's
sit_engine_apply_seconds and sit_checkpoint_seconds" were never reported).

    python3 scripts/ops/monitor_timings.py --start 2026-11-07T07:39:00Z --end 2026-11-07T12:50:00Z \
        --out results/operations/e1-monitor-timings.json

For each histogram the monitor exports about its own work (applying an input, by kind; a
checkpoint; handling an ingest request), the count over the period, the 50th, 99th and 99.9th
percentiles (interpolated within Prometheus buckets, so each is bounded by its bucket's edges),
and the number of observations above 0.1, 1 and 5 seconds (null where the histogram has no such
bucket edge). Counts come from Prometheus's ``increase()``, which extrapolates to the range's
edges, so they are estimates, not integers. Uses the local cluster's Prometheus
through the drill harness's port-forwards. Nothing is typed by hand.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "drills"))
import drill as d

ROOT = Path(__file__).resolve().parents[2]
HISTOGRAMS = {
    "apply_tick": ('sit_engine_apply_seconds_bucket{kind="tick"}', "applying a clock tick, "
                   "which closes windows"),
    "apply_events": ('sit_engine_apply_seconds_bucket{kind="events"}', "applying an events batch"),
    "checkpoint": ("sit_checkpoint_seconds_bucket", "writing a checkpoint (in the event loop)"),
    "ingest_request": ("sit_ingest_batch_seconds_bucket", "handling one ingest request, "
                       "acknowledgement included"),
}  # fmt: skip


def _ts(iso: str) -> float:
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


def _query_at(expr: str, at: float) -> list[dict[str, Any]]:
    url = f"http://127.0.0.1:{d.PORTS['prometheus'][0]}/api/v1/query"
    import urllib.parse

    got = d.http("GET", url + "?" + urllib.parse.urlencode({"query": expr, "time": f"{at:.3f}"}))
    return list((got or {}).get("data", {}).get("result", []))


def timings(start: float, end: float) -> dict[str, Any]:
    rng = f"{max(1, round(end - start))}s"
    out: dict[str, Any] = {}
    for name, (series, what) in HISTOGRAMS.items():
        row: dict[str, Any] = {"what": what}
        base = f"sum by (le) (increase({series}[{rng}]))"
        for q in (0.5, 0.99, 0.999):
            res = _query_at(f"histogram_quantile({q}, {base})", end)
            row[f"p{q * 100:g}_s"] = float(res[0]["value"][1]) if res else None
        buckets = _query_at(base, end)
        counts = {float(b["metric"]["le"]): float(b["value"][1]) for b in buckets}
        total = counts.get(float("inf"))
        row["count"] = total
        for edge in (0.1, 1.0, 5.0):
            below = counts.get(edge)
            row[f"over_{edge:g}s"] = None if total is None or below is None else total - below
        out[name] = row
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", required=True)
    ap.add_argument("--end", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    fw = d.Forwards()
    try:
        fw.ensure()
        res = {"start": a.start, "end": a.end, "source": "Prometheus on the local kind cluster",
               "note": "percentiles interpolated within histogram buckets",
               "timings": timings(_ts(a.start), _ts(a.end))}  # fmt: skip
    finally:
        fw.close()
    out = ROOT / a.out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, indent=1))
    print(json.dumps(res, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
