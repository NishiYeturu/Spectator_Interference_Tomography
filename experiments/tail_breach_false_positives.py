"""How often TailLatencyBreach fires on a stream that meets its objective (review 07, item 8).

    python -m experiments.tail_breach_false_positives

A window is in breach when its p95 TTFT is above the SLO. The platform's p95 is the order
statistic of rank r = floor(0.95 (n - 1)) + 1 of the window's n completed requests (the sketch's
rank, docs/platform/SEMANTICS.md), so the window breaches exactly when at least n - r + 1 of its
requests are slower than the SLO. If each request is slower than the SLO with probability q,
independently, that count is Binomial(n, q). The alert needs two consecutive breached windows
(``for: 1m`` at 60 s windows); for independent windows that is the square. Exact arithmetic
(scipy's binomial survival function); the sketch's 1% relative error is ignored, which only
matters for requests within 1% of the SLO.

Writes results/alerts/tail_breach_false_positives.csv and prints a Markdown table.
"""

from __future__ import annotations

import csv
import math
from pathlib import Path

from scipy.stats import binom

OUT = Path(__file__).resolve().parents[1] / "results" / "alerts"
NS = (20, 50, 100)
QS = (0.01, 0.025, 0.05)
WINDOWS_PER_DAY = 1440  # 60 s windows


def rank(n: int) -> int:
    return math.floor(0.95 * (n - 1)) + 1


def rows() -> list[dict[str, float]]:
    out = []
    for n in NS:
        k = n - rank(n) + 1  # slow requests needed for the window's p95 to exceed the SLO
        for q in QS:
            p1 = float(binom.sf(k - 1, n, q))  # P(X >= k)
            p2 = p1 * p1
            out.append({"n": n, "slow_needed": k, "exceedance": q, "p_window": p1,
                        "p_two_windows": p2, "alerts_per_day_upper": p2 * WINDOWS_PER_DAY})  # fmt: skip
    return out


def main() -> None:
    data = rows()
    OUT.mkdir(parents=True, exist_ok=True)
    with open(OUT / "tail_breach_false_positives.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(data[0]))
        w.writeheader()
        w.writerows(data)
    print(
        "| Requests per window | Slow requests that make a breach | Share of requests slower "
        "than the SLO | P(window in breach) | P(two in a row) | Two-in-a-row starts per day, at most |"
    )
    print("|---|---|---|---|---|---|")
    for r in data:
        print(f"| {r['n']} | {r['slow_needed']} | {r['exceedance']:.1%} | {r['p_window']:.1%} | "
              f"{r['p_two_windows']:.2%} | {r['alerts_per_day_upper']:.0f} |")  # fmt: skip


if __name__ == "__main__":
    main()
