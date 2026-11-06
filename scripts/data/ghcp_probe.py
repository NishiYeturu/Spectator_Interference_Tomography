"""Feasibility probe of the GitHub Copilot coding-agent trace (Azure Public Dataset, June 2026).

    python -I -m scripts.data.ghcp_probe data/external/ghcp/date.2026-06-01.head.tar.gz

Reads a date archive, or only its first bytes (a truncated download is enough), as a stream:
nothing is extracted to disk. For every LLM call it keeps the timing fields, model, result and
token counts, and for every tool batch its timestamp and the call it answers. It reports what a
registration needs before any latency of the evaluation days is read:

- the timestamp format, and whether a call's ``timestamp`` marks its start or its end (a tool
  batch that answers a call cannot begin before the call has finished);
- result and status values (failed and cancelled calls), the duration distribution and how
  durations relate to output length;
- per-model call counts and the share of 15 s, 60 s and 300 s windows that would hold at least
  ``N_MIN`` calls, scaled from the shards read to the whole day by the archive's manifest.

The probe is run on one development day only. Output: a JSON summary on stdout.
"""

from __future__ import annotations

import argparse
import gzip
import io
import json
import math
import sys
import tarfile
from collections import Counter
from datetime import datetime
from itertools import pairwise
from pathlib import Path
from typing import Any

import numpy as np
from scipy.stats import spearmanr

N_MIN = 20
WIDTHS = (15, 60, 300)


def _ts(s: str) -> float:
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def _records(path: Path):  # type: ignore[no-untyped-def]
    """(member name, parsed JSON line) for every line of every shard that can be read."""
    with path.open("rb") as raw, tarfile.open(fileobj=raw, mode="r|gz") as tar:
        try:
            for m in tar:
                if not m.isfile():
                    continue
                f = tar.extractfile(m)
                if f is None:
                    continue
                data = f.read()
                if m.name.endswith("manifest.json"):
                    yield m.name, json.loads(data)
                    continue
                if not m.name.endswith(".jsonl.gz"):
                    continue
                with gzip.open(io.BytesIO(data), "rt", encoding="utf-8") as g:
                    for line in g:
                        yield m.name, json.loads(line)
        except (EOFError, tarfile.ReadError, gzip.BadGzipFile, OSError):
            return  # truncated archive: stop at the last complete member


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("archive", type=Path)
    a = ap.parse_args()
    calls: list[dict[str, Any]] = []
    gaps: list[float] = []  # tool batch start minus call timestamp, divided by the call duration
    # Ordering checks (seconds); each is >= 0 when the named reading of the timestamps holds.
    seq_start: list[float] = []  # next call ts - (call ts + duration): ts marks the start
    seq_end: list[float] = []  # (next call ts - its duration) - call ts: ts marks the end
    req: dict[str, list[float]] = {"start": [], "end": []}  # batch after the call that asked
    con: dict[str, list[float]] = {"start": [], "end": []}  # batch before the call it feeds
    shards: set[str] = set()
    manifest: Any = None
    ts_examples: list[str] = []
    sessions = batches = 0
    for name, rec in _records(a.archive):
        if name.endswith("manifest.json"):
            manifest = rec
            continue
        shards.add(name)
        sessions += 1
        for turn in rec.get("turns", []):
            by_id = {}
            seq = []
            for c in turn.get("llm_calls", []):
                if len(ts_examples) < 3:
                    ts_examples.append(str(c.get("timestamp")))
                t = _ts(c["timestamp"])
                d = float(c.get("duration_ms") or math.nan) / 1000.0
                tok = c.get("tokens") or {}
                calls.append({"t": t, "d": d, "model": c.get("model"), "result": c.get("result"),
                              "status": c.get("status_code"), "init": c.get("initiator_type"),
                              "completion": tok.get("completion"), "prompt": tok.get("prompt"),
                              "cached": tok.get("cached")})  # fmt: skip
                by_id[c.get("message_id")] = (t, d)
                seq.append((t, d))
            seq.sort()
            for (t1, d1), (t2, d2) in pairwise(seq):
                seq_start.append(t2 - (t1 + d1))
                seq_end.append((t2 - d2) - t1)
            for b in turn.get("tool_batches", []):
                batches += 1
                hit = by_id.get(b.get("request_id"))
                if hit and hit[1] > 0:
                    bt = _ts(b["timestamp"])
                    bd = float(b.get("duration_ms") or 0.0) / 1000.0
                    ct, cd = hit
                    gaps.append((bt - ct) / cd)
                    req["start"].append(bt - (ct + cd))
                    req["end"].append(bt - ct)
                    con["start"].append(ct - (bt + bd))
                    con["end"].append((ct - cd) - (bt + bd))
    if not calls:
        sys.exit("no complete shard in the archive")

    def holds(x: list[float], tol: float = 0.5) -> dict[str, float]:
        v = np.asarray(x, dtype=float)
        if not len(v):
            return {"n": 0}
        return {"n": len(v), "share_ge_minus_tol": float((v >= -tol).mean()),
                "median_s": float(np.median(v))}  # fmt: skip

    days = Counter(datetime.utcfromtimestamp(c["t"]).date().isoformat() for c in calls)
    orderings = {
        "consecutive_calls_if_timestamp_is_start": holds(seq_start),
        "consecutive_calls_if_timestamp_is_end": holds(seq_end),
        "batch_after_requesting_call_if_start": holds(req["start"]),
        "batch_after_requesting_call_if_end": holds(req["end"]),
        "batch_before_consuming_call_if_start": holds(con["start"]),
        "batch_before_consuming_call_if_end": holds(con["end"]),
    }
    t = np.array([c["t"] for c in calls])
    d = np.array([c["d"] for c in calls])
    g = np.array(gaps)
    ok = np.array([c["result"] == "Success" for c in calls])
    comp = np.array([float(c["completion"] or np.nan) for c in calls])
    n_shards_total = None
    if isinstance(manifest, dict):
        for k in ("shards", "files", "num_shards", "shard_count"):
            v = manifest.get(k)
            if isinstance(v, list):
                n_shards_total = len(v)
            elif isinstance(v, int):
                n_shards_total = v
            if n_shards_total:
                break
    scale = (n_shards_total / len(shards)) if n_shards_total else math.nan
    span_h = (t.max() - t.min()) / 3600
    models = Counter(c["model"] for c in calls)
    per_model = {}
    for model, n in models.most_common(8):
        tm = t[np.array([c["model"] == model for c in calls]) & ok]
        row: dict[str, Any] = {"calls": n, "success": len(tm)}
        for w in WIDTHS:
            k = np.floor(tm / w).astype(np.int64)
            _, cnt = np.unique(k, return_counts=True)
            span = int(k.max() - k.min() + 1) if len(k) else 0
            # Calls per window if the whole day were read (shards are disjoint session samples).
            full = cnt * scale if math.isfinite(scale) else cnt
            row[f"median_calls_per_{w}s_window_full_day"] = (
                float(np.median(full)) if len(cnt) else 0.0
            )
            row[f"share_windows_ge_nmin_{w}s_full_day"] = (
                float((full >= N_MIN).sum() / span) if span else 0.0
            )
        per_model[str(model)] = row
    out = {
        "archive": str(a.archive),
        "shards_read": len(shards),
        "shards_total_from_manifest": n_shards_total,
        "manifest_keys": sorted(manifest) if isinstance(manifest, dict) else None,
        "sessions": sessions,
        "llm_calls": len(calls),
        "tool_batches": batches,
        "timestamp_examples": ts_examples,
        "time_span_h": float(span_h),
        "duration_s_quantiles": dict(
            zip(
                ["p50", "p90", "p95", "p99"],
                np.nanquantile(d, [0.5, 0.9, 0.95, 0.99]).round(3).tolist(),
                strict=True,
            )
        ),
        "duration_missing_or_nonpositive": int((~(d > 0)).sum()),
        "results": dict(Counter(c["result"] for c in calls).most_common(10)),
        "status_codes": dict(Counter(c["status"] for c in calls).most_common(10)),
        "initiator": dict(Counter(c["init"] for c in calls)),
        "tool_batch_start_minus_call_timestamp_over_duration": {
            "n": len(g),
            "share_below_0": float((g < 0).mean()) if len(g) else math.nan,
            "share_0_to_1": float(((g >= 0) & (g < 1)).mean()) if len(g) else math.nan,
            "share_at_least_1": float((g >= 1).mean()) if len(g) else math.nan,
            "median": float(np.median(g)) if len(g) else math.nan,
        },
        "spearman_duration_completion_tokens": float(
            spearmanr(d[ok], comp[ok], nan_policy="omit").statistic
        ),
        "orderings_tolerance_0p5s": orderings,
        "calls_by_utc_date_top10": dict(days.most_common(10)),
        "share_of_calls_on_top_date": days.most_common(1)[0][1] / len(calls),
        "models": len(models),
        "per_model_top8": per_model,
    }
    print(json.dumps(out, indent=1, default=str))


if __name__ == "__main__":
    main()
