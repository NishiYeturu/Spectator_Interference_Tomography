"""Minutes until each multiwindow burn-rate rule fires after a step change in the bad fraction.

    python3 scripts/analysis/burn_detection_times.py

Model: steady traffic; before t = 0 every request is good; from t = 0 a fraction f is bad. Over a
lookback of W minutes the bad ratio at time t is f * min(t, W) / W (t and W in minutes), so a
rule (long L, short S, factor k) with budget b = 1 - objective fires once both ratios reach
k * b: at t = max(L, S) * k * b / f if f >= k * b, never otherwise. With a history of only H
minutes (a young series uses the data it has, as the engine and Prometheus's rate() do) the long
window covers H instead of L. Window close and the alert's evaluation interval add up to a
window plus the allowed lateness in the engine (90 s in deploy/config/sit.yaml), and the rule's
`for` in Prometheus. Rules: deploy/config (DEFAULT_BURN_RULES), the SRE Workbook's table.
"""

from __future__ import annotations

RULES = [("page", "1h/5m", 60, 5, 14.4), ("page", "6h/30m", 360, 30, 6.0),
         ("ticket", "1d/2h", 1440, 120, 3.0), ("ticket", "3d/6h", 4320, 360, 1.0)]  # fmt: skip


def minutes_to_fire(f: float, objective: float, long_m: float, short_m: float, k: float,
                    history_m: float | None = None) -> float | None:  # fmt: skip
    b = 1.0 - objective
    need = k * b
    if f < need:
        return None
    lw = long_m if history_m is None else min(long_m, history_m)
    sw = short_m if history_m is None else min(short_m, history_m)
    return max(lw, sw) * need / f


def table(objective: float, fractions: list[float], history_m: float | None = None) -> str:
    head = "| bad fraction | " + " | ".join(f"{sev} {name}" for sev, name, *_ in RULES) + " |\n"
    head += "|---|" + "---|" * len(RULES) + "\n"
    rows = []
    for f in fractions:
        cells = []
        for _, _, lm, sm, k in RULES:
            t = minutes_to_fire(f, objective, lm, sm, k, history_m)
            cells.append("never" if t is None else f"{t:.0f} min" if t >= 10 else f"{t:.1f} min")
        rows.append(f"| {f:g} | " + " | ".join(cells) + " |")
    return head + "\n".join(rows) + "\n"


def main() -> None:
    for obj, fr in ((0.995, [1.0, 0.5, 0.1, 0.05, 0.02]), (0.95, [1.0, 0.75, 0.5, 0.25, 0.1])):
        print(f"objective {obj}, full history\n")
        print(table(obj, fr))
        print(f"objective {obj}, one hour of history\n")
        print(table(obj, fr, history_m=60))


if __name__ == "__main__":
    main()
