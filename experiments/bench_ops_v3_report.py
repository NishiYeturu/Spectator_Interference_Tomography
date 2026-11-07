"""Markdown tables from the third benchmark harness (``results/bench-ops/v3/*.json``).

    python -m experiments.bench_ops_v3_report [--dir results/bench-ops/v3]

Every figure is a median with its min-max range over the repetitions the harness ran; the
header names the commit and whether the tree was clean.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]


def _r(x: dict[str, float] | None, fmt: str = "{:.0f}", scale: float = 1.0) -> str:
    if not x:
        return "n/a"
    med, lo, hi = (fmt.format(x[k] * scale) for k in ("median", "min", "max"))
    return med if lo == hi else f"{med} ({lo}-{hi})"


def _load(d: Path, name: str) -> Any:
    p = d / f"{name}.json"
    return json.loads(p.read_text()) if p.exists() else None


def report(d: Path) -> str:
    meta = json.loads((d / "meta.json").read_text())
    out = [f"Commit `{meta['commit'][:12]}` ({'clean tree' if not meta['dirty'] else 'DIRTY tree'}), "
           f"{meta['date_utc']}, {meta['cpu']}, {meta['cpus']} vCPUs, Python {meta['python']}, "
           f"temporary files on {meta.get('tmp_filesystem') or 'unknown'}; load average at the "
           f"start {meta['loadavg_start'][0]:.2f}. Medians, with min-max over the repetitions "
           "in parentheses.", ""]  # fmt: skip
    b = _load(d, "bytes")
    if b:
        out += ["#### Bytes per request record and per deduplication id", "",
                "| Item | Memory (B) | Pickled in a checkpoint (B) |", "|---|---|---|",
                f"| open request record | {b['open_record_bytes']:.0f} | {b['open_record_pickled_bytes']:.0f} |",
                f"| finished record waiting for its window | {b['finished_record_bytes']:.0f} | {b['finished_record_pickled_bytes']:.0f} |",
                f"| deduplication id | {b['dedup_id_bytes']:.0f} | {b['dedup_id_pickled_bytes']:.0f} |",
                f"| journaled lifecycle event (gateway wire format) | {b['journal_bytes_per_event']:.0f} on disk | |",
                f"| event waiting in the ingest queue (wire and parsed forms) | {b['queued_event_bytes']:.0f} | |",
                "", f"{b['n']:,} requests, 32-character ids, one stream; {b['method']}.", ""]  # fmt: skip
    e = _load(d, "engine")
    if e:
        out += ["#### Engine: ingest and window close against streams", "",
                "| Streams | Repetitions | Ingest (µs/event) | Close, all streams (ms) | Close per stream (µs) | State (KB/stream, pickled) | Resident (KiB/stream, before pickling) |",
                "|---|---|---|---|---|---|---|"]  # fmt: skip
        for r in e:
            out.append(f"| {r['streams']:,} | {r['reps']} | {_r(r['ingest_us_per_event'], '{:.2f}')} | "
                       f"{_r(r['close_s'], '{:.1f}', 1e3)} | {_r(r['close_us_per_stream'])} | "
                       f"{_r(r['state_bytes_per_stream'], '{:.0f}', 1 / 1024)} | "
                       f"{_r(r['rss_kib_per_stream'])} |")  # fmt: skip
        out += ["", "20 requests per stream per 60 s window, five lifecycle events each, three SLOs; "
                "repetitions in rotated order.", ""]  # fmt: skip
    c = _load(d, "close")
    if c:
        out += ["#### Window close against requests per stream (100 streams)", "",
                "| Requests per stream per window | Streams breaching their SLOs | Alerts firing | Close (ms) | Per stream (µs) | Per request (µs) | Deduplication ids |",
                "|---|---|---|---|---|---|---|"]  # fmt: skip
        for r in c:
            out.append(f"| {r['requests_per_stream_per_window']:,} | {r['slow_streams']} | "
                       f"{r['alerts_firing_at_end']} | {_r(r['close_s'], '{:.1f}', 1e3)} | "
                       f"{_r(r['close_us_per_stream'])} | {_r(r['close_us_per_request'], '{:.2f}')} | "
                       f"{r['dedup_entries_at_end']:,} |")  # fmt: skip
        out += ["", "32-character ids, events of all requests interleaved by time, 12 windows "
                "(deduplication in steady state); ranges over the last three closes.", ""]  # fmt: skip
    k = _load(d, "ckpt")
    if k:
        out += ["#### Checkpoint memory (fresh process per measurement)", "",
                "| Streams | Payload (MiB) | Save: peak above the engine (MiB) | Save (s) | Load: peak above the start (MiB) | Load (s) |",
                "|---|---|---|---|---|---|"]  # fmt: skip
        for r in k:
            out.append(f"| {r['streams']:,} | {r['payload_mib']:.0f} | {r['save_peak_over_engine_mib']:.0f} | "
                       f"{r['save']['seconds']:.2f} | {r['load_peak_over_start_mib']:.0f} | "
                       f"{r['load']['seconds']:.2f} |")  # fmt: skip
        out.append("")
    st = _load(d, "stall")
    if st:
        h = st["healthz_ms"] or {}
        b = st["backup"] or {}
        na = ", ".join(f"{k} {v:,.0f}" for k, v in st["not_applied"].items()) or "0"
        out += ["#### Stalls at the stream bound", "",
                f"{st['streams']:,} streams, {st['requests_per_stream_per_window']} requests per "
                f"stream per window ({st['offered_req_per_s']:.0f} requests/s), deployed "
                f"configuration, {st['seconds']:.0f} s: `/healthz` every 100 ms answered in "
                f"p50 {h.get('p50', 0):.1f} ms, p99 {h.get('p99', 0):.1f} ms, worst "
                f"{h.get('max', 0):.0f} ms (at {st['worst_healthz_at_s'] or 0:.0f} s); "
                f"{st['checkpoints']:.0f} checkpoints of {(st['checkpoint_bytes'] or 0) / 1e6:.0f} MB, "
                f"{st['checkpoint_s_mean']:.2f} s each; a backup of {b.get('bytes', 0) / 1e6:.0f} MB "
                f"served in {b.get('seconds', 0):.1f} s; peak RSS {st['rss_peak_mib']:.0f} MiB; "
                f"events not applied: {na}. Worst stall under 1 s: "
                f"{'yes' if st['pass_worst_stall_under_1s'] else 'no'}.", ""]  # fmt: skip
    s = _load(d, "sustained")
    if s:
        out += ["#### Sustained ingest, deployed configuration, two streams at 4:1", "",
                "| Offered (req/s) | Duration (s) | Events applied | Not applied | Windows closed | Checkpoints | Ack p50 / p99 (ms) | Loop lag max, last 2 min (s) | Peak RSS (MiB) | Dedup ids at end | Checkpoint (MB) | Journal (MB) | Pass |",
                "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]  # fmt: skip
        for r in s:
            na = ", ".join(f"{k} {v:,.0f}" for k, v in r["not_applied"].items()) or "0"
            ack = r["ack_ms"] or {}
            ok = "yes" if all(r["pass"].values()) else "no: " + ", ".join(
                k for k, v in r["pass"].items() if not v)  # fmt: skip
            out.append(f"| {r['offered_req_per_s']:,.0f} | {r['elapsed_s']:.0f} | {r['applied_events']:,.0f} | {na} | "
                       f"{r['windows_closed']} | {r['checkpoints']:.0f} | {ack.get('p50', float('nan')):.1f} / "
                       f"{ack.get('p99', float('nan')):.1f} | {r['loop_lag_max_s_last_2min'] or 0:.2f} | "
                       f"{r['rss_peak_mib']:.0f} | {r['dedup_entries_at_end'] or 0:,.0f} | "
                       f"{(r['checkpoint_bytes'] or 0) / 1e6:.1f} | {(r['journal_bytes'] or 0) / 1e6:.1f} | {ok} |")  # fmt: skip
        out.append("")
    g = _load(d, "gateway")
    if g:
        out += ["#### Gateway: added TTFT and first-token timestamp error", "",
                "| Condition | Added TTFT p50 (ms) | Added TTFT p99 (ms) | Timestamp error p50 (ms) | Timestamp error p99 (ms) |",
                "|---|---|---|---|---|"]  # fmt: skip
        for key, r in g.items():
            out.append(f"| {key.replace('_', ' ')} | {_r(r['overhead_ttft_p50_ms'], '{:.1f}')} | "
                       f"{_r(r['overhead_ttft_p99_ms'], '{:.1f}')} | {_r(r['timestamp_error_p50_ms'], '{:.1f}')} | "
                       f"{_r(r['timestamp_error_p99_ms'], '{:.1f}')} |")  # fmt: skip
        out += ["", "Timestamp error: the gateway's `first_token` event time minus the backend's send "
                "time of the first content chunk (same host clock). Five interleaved repetitions "
                "per condition; the backend sleeps (no CPU work); tracing on.", ""]  # fmt: skip
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=str(REPO / "results" / "bench-ops" / "v3"))
    print(report(Path(ap.parse_args().dir)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
