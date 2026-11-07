"""Markdown tables from results/bench-ops (written into docs/platform/BENCHMARKS.md).

    python3 -m experiments.bench_ops_report

Medians over the interleaved repetitions of the version comparison; the single full run of the
current version for the scaling, checkpoint and service tables. Nothing here is measured: it only
formats the JSON files the benchmark wrote.
"""

from __future__ import annotations

import json
import statistics
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
OPS = ROOT / "results" / "bench-ops"
VERSIONS = [("c84fe8a", "before (exact int64 burn-rate buffers)"),
            ("a883388", "narrow integer buffers"),
            ("head", "and profile-guided changes")]  # fmt: skip


def _load(p: Path) -> Any:
    return json.loads(p.read_text())


def versions_table() -> str:
    rows = ["| Version | Streams | Ingest (µs/event) | Window close (µs/stream) | State (KB/stream) | "
            "Checkpoint save (s) | Checkpoint load (s) | Checkpoint size (MB) |",
            "|---|---|---|---|---|---|---|---|"]  # fmt: skip
    for v, label in VERSIONS:
        eng: dict[int, list[dict[str, Any]]] = {}
        ck: dict[int, list[dict[str, Any]]] = {}
        for rep in sorted((OPS / "versions" / v).glob("rep*")):
            if not rep.is_dir():
                continue
            for r in _load(rep / "engine_scaling.json"):
                eng.setdefault(r["streams"], []).append(r)
            for r in _load(rep / "checkpoints.json"):
                ck.setdefault(r["streams"], []).append(r)
        for n in sorted(eng):
            e, c = eng[n], ck.get(n, [])
            med = statistics.median
            rows.append(
                f"| `{v}` {label} | {n:,} | {med(r['ingest_us_per_event'] for r in e):.2f} | "
                f"{med(r['advance_us_per_stream'] for r in e):.0f} | "
                f"{med(r['state_bytes_per_stream'] for r in e) / 1000:.0f} | "
                f"{med(r['save_s_median'] for r in c):.3f} | {med(r['load_s_median'] for r in c):.3f} | "
                f"{med(r['bytes'] for r in c) / 1e6:.1f} |"
            )
    reps = len([p for p in (OPS / "versions" / "head").glob("rep*") if p.is_dir()])
    return "\n".join(rows) + f"\n\nMedians of {reps} interleaved repetitions per version.\n"


def scaling_table() -> str:
    rows = ["| Streams | Events | Ingest (µs/event) | Events/s | Window close, all streams (s) | "
            "Close per stream (µs) | State (KB/stream) | Resident memory added (MiB) |",
            "|---|---|---|---|---|---|---|---|"]  # fmt: skip
    for r in _load(OPS / "engine_scaling.json"):
        rows.append(f"| {r['streams']:,} | {r['events']:,} | {r['ingest_us_per_event']:.2f} | "
                    f"{r['ingest_events_per_s']:,.0f} | {r['advance_s_median']:.3f} | "
                    f"{r['advance_us_per_stream']:.0f} | {r['state_bytes_per_stream'] / 1000:.0f} | "
                    f"{r['rss_added_mib']:.0f} |")  # fmt: skip
    ck = ["", "| Streams | Checkpoint save (s) | Load (s) | Size (MB) |", "|---|---|---|---|"]
    for r in _load(OPS / "checkpoints.json"):
        ck.append(f"| {r['streams']:,} | {r['save_s_median']:.3f} | {r['load_s_median']:.3f} | "
                  f"{r['bytes'] / 1e6:.1f} |")  # fmt: skip
    return "\n".join(rows + ck) + "\n"


def service_table() -> str:
    rows = ["| Journal fsync | Requests/s | Events/s | Ack p50 (ms) | p95 | p99 | max | Batches |",
            "|---|---|---|---|---|---|---|---|"]  # fmt: skip
    for r in _load(OPS / "service_ingest.json"):
        a = r["ack_ms"]
        rows.append(f"| {r['fsync']} | {r['requests_per_s']:,.0f} | {r['events_per_s']:,.0f} | "
                    f"{a['p50']:.1f} | {a['p95']:.1f} | {a['p99']:.1f} | {a['max']:.1f} | {a['n']} |")  # fmt: skip
    return "\n".join(rows) + "\n"


def main() -> int:
    meta = _load(OPS / "meta.json")
    print(f"Hardware: {meta['cpu']}, {meta['cpus']} vCPUs, Python {meta['python']}, kernel "
          f"{meta['kernel']}; {meta['note']}; run {meta['date_utc']}.\n")  # fmt: skip
    print("### Versions\n\n" + versions_table())
    print("### Scaling (current version)\n\n" + scaling_table())
    if (OPS / "service_ingest.json").exists():
        print("### HTTP ingestion\n\n" + service_table())
    gw = OPS / "gateway_overhead.json"
    if gw.exists():
        print("### Gateway overhead\n\n" + gateway_table(_load(gw)))
    return 0


def gateway_table(g: dict) -> str:
    """Time to first token and end to end, direct to the stand-in engine and through the gateway
    (which also delivers telemetry to a monitor), at each client concurrency; the overhead is the
    gateway's percentile minus the mean of the two direct runs around it."""
    rows = ["| Clients | Path | Requests | TTFT p50 (ms) | TTFT p99 | End to end p50 (ms) | p99 |",
            "|---|---|---|---|---|---|---|"]  # fmt: skip
    for key, runs in g.items():
        if not key.startswith("concurrency_"):
            continue
        c = key.removeprefix("concurrency_")
        for label in ("direct", "gateway", "direct_again"):
            r = runs[label]
            rows.append(f"| {c} | {label.replace('_', ' ')} | {r['n']} | {r['ttft_ms']['p50']:.2f} | "
                        f"{r['ttft_ms']['p99']:.2f} | {r['e2e_ms']['p50']:.2f} | "
                        f"{r['e2e_ms']['p99']:.2f} |")  # fmt: skip
        o = runs["overhead_ms"]
        rows.append(f"| {c} | **gateway overhead** | | {o['ttft_p50']:+.2f} | {o['ttft_p99']:+.2f} | "
                    f"{o['e2e_p50']:+.2f} | {o['e2e_p99']:+.2f} |")  # fmt: skip
    if len(rows) == 2:  # an older run: only the sequential median overhead was kept
        return "```\n" + json.dumps(g["overhead_ms_p50"]) + "\n```\n"
    return "\n".join(rows) + "\n"


if __name__ == "__main__":
    raise SystemExit(main())
