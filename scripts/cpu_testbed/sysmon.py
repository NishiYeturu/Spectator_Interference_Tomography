"""Once-per-second system monitor: CPU busy/steal from /proc/stat, load average, server gauges.

Steal time records contention from *other* tenants of the cloud host, which the experiment does
not control; it is logged so uncontrolled interference can be reported.
"""

from __future__ import annotations

import argparse
import csv
import re
import time
import urllib.request
from pathlib import Path

GAUGES = ("llamacpp:requests_processing", "llamacpp:requests_deferred")


def _cpu() -> list[int]:
    with open("/proc/stat") as fh:
        parts = fh.readline().split()[1:]
    return [int(x) for x in parts]


def _server_rss_mb() -> float:
    """Resident memory of llama-server (MB), or NaN if it is not running."""
    import glob

    for status in glob.glob("/proc/[0-9]*/status"):
        try:
            with open(status) as fh:
                text = fh.read()
        except OSError:
            continue
        if "\nName:\tllama-server" in "\n" + text[:200]:
            for line in text.splitlines():
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) / 1024.0
    return float("nan")


def _metrics(url: str) -> dict[str, float]:
    out: dict[str, float] = {}
    try:
        with urllib.request.urlopen(url, timeout=0.5) as resp:
            text = resp.read().decode()
    except OSError:
        return out
    for g in GAUGES:
        m = re.search(rf"^{re.escape(g)}\s+(\S+)", text, re.MULTILINE)
        if m:
            out[g] = float(m.group(1))
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", required=True)
    ap.add_argument("--until", type=float, required=True, help="wall-clock stop time")
    ap.add_argument("--metrics-url", default="http://127.0.0.1:8080/metrics")
    a = ap.parse_args()
    prev = _cpu()
    with open(Path(a.out), "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["t", "cpu_busy", "cpu_steal", "load1", *GAUGES, "server_rss_mb"])
        while time.time() < a.until:
            time.sleep(1.0)
            cur = _cpu()
            d = [c - p for c, p in zip(cur, prev, strict=True)]
            prev = cur
            total = max(sum(d), 1)
            idle = d[3] + d[4]  # idle + iowait
            steal = d[7] if len(d) > 7 else 0
            with open("/proc/loadavg") as lf:
                load1 = float(lf.read().split()[0])
            g = _metrics(a.metrics_url)
            w.writerow(
                [
                    f"{time.time():.3f}",
                    f"{1 - idle / total:.4f}",
                    f"{steal / total:.4f}",
                    load1,
                    *(g.get(k, "") for k in GAUGES),
                    f"{_server_rss_mb():.1f}",
                ]
            )
            fh.flush()


if __name__ == "__main__":
    main()
