"""Tables for experiment E1 from its machine-made records (docs/PROTOCOL_E1.md, "Outcomes").

    python3 scripts/experiments/e1_report.py [results/experiments/e1]

Reads ``summary.json`` (written by ``e1.py analyze``) and ``episodes.jsonl`` and writes
``report.md`` and ``report.json`` next to them: every episode, including failed or aborted ones;
per arm the mean and the range of the primary outcome (requests bad by the TTFT SLO) and of the
time to mitigation; within each block the differences A2 - A1 and A3 - A1. As the protocol says,
no test of significance is run and nothing is claimed beyond what happened in these episodes.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from statistics import mean
from typing import Any

ARM_NAMES = {"A0": "none", "A1": "conventional", "A2": "SIT", "A3": "both"}


def _fmt(x: Any) -> str:
    if x is None:
        return "-"
    if isinstance(x, float):
        return f"{x:g}"
    return str(x)


def build(root: Path) -> tuple[str, dict[str, Any]]:
    rows = json.loads((root / "summary.json").read_text())
    episodes = {json.loads(line)["name"]: json.loads(line)
                for line in (root / "episodes.jsonl").read_text().splitlines() if line.strip()}  # fmt: skip
    for r in rows:
        e = episodes.get(r["episode"], {})
        loads = [v for _, v in e.get("host_load", [])]
        r["host_load_max"] = round(max(loads), 2) if loads else None
        r["block"] = r["episode"].split("-")[0]
    arms: dict[str, dict[str, Any]] = {}
    for arm in ARM_NAMES:
        mine = [r for r in rows if r["arm"] == arm]
        bad = [r["bad_ttft"] for r in mine]
        mit = [r["seconds_to_mitigation"] for r in mine if r["seconds_to_mitigation"] is not None]
        arms[arm] = {"episodes": len(mine),
                     "bad_ttft_mean": round(mean(bad), 1) if bad else None,
                     "bad_ttft_range": [min(bad), max(bad)] if bad else None,
                     "mitigated": len(mit),
                     "seconds_to_mitigation_mean": round(mean(mit), 1) if mit else None,
                     "seconds_to_mitigation_range": [min(mit), max(mit)] if mit else None,
                     "sit_warnings_in_quiet": sum(r["sit_warnings_in_quiet"] for r in mine)}  # fmt: skip
    diffs = []
    for block in sorted({r["block"] for r in rows}):
        by_arm = {r["arm"]: r for r in rows if r["block"] == block}
        if "A1" not in by_arm:
            continue
        for arm in ("A2", "A3"):
            if arm in by_arm:
                diffs.append({"block": block, "comparison": f"{arm} - A1",
                              "bad_ttft": by_arm[arm]["bad_ttft"] - by_arm["A1"]["bad_ttft"]})  # fmt: skip
    out = ["| Episode | Arm | Steady before | Requests | Bad by TTFT SLO | Bad by availability | "
           "Mitigated after (s) | TailLatencyBreach | SIT warning | SIT warnings in quiet | Host load max |",
           "|---|---|---|---|---|---|---|---|---|---|---|"]  # fmt: skip
    for r in rows:
        out.append("| " + " | ".join(_fmt(x) for x in (
            r["episode"], f"{r['arm']} {ARM_NAMES[r['arm']]}", r["steady_before"], r["requests"],
            r["bad_ttft"], r["bad_availability"], r["seconds_to_mitigation"],
            r["tail_latency_breach"], r["sit_warning"], r["sit_warnings_in_quiet"],
            r["host_load_max"])) + " |")  # fmt: skip
    out += ["", "| Arm | Episodes | Bad by TTFT SLO, mean (range) | Mitigated | Time to mitigation, "
                "mean (range) | SIT warnings in quiet periods |", "|---|---|---|---|---|---|"]  # fmt: skip
    for arm, a in arms.items():
        rng, mrng = a["bad_ttft_range"], a["seconds_to_mitigation_range"]
        if not rng:
            out.append(f"| {arm} {ARM_NAMES[arm]} | 0 | - | - | - | - |")
            continue
        mit = (f"{_fmt(a['seconds_to_mitigation_mean'])} s ({mrng[0]:g}-{mrng[1]:g} s)"
               if mrng else "-")  # fmt: skip
        out.append(f"| {arm} {ARM_NAMES[arm]} | {a['episodes']} | "
                   f"{_fmt(a['bad_ttft_mean'])} ({rng[0]}-{rng[1]}) | "
                   f"{a['mitigated']} of {a['episodes']} | {mit} | "
                   f"{a['sit_warnings_in_quiet']} |")  # fmt: skip
    if diffs:
        out += [
            "",
            "| Block | Comparison | Difference in requests bad by TTFT SLO |",
            "|---|---|---|",
        ]
        out += [f"| {d['block']} | {d['comparison']} | {d['bad_ttft']:+g} |" for d in diffs]
    return "\n".join(out) + "\n", {"episodes": rows, "arms": arms, "within_block": diffs}


def main() -> int:
    root = Path(sys.argv[1] if len(sys.argv) > 1 else "results/experiments/e1")
    text, data = build(root)
    (root / "report.md").write_text(text)
    (root / "report.json").write_text(json.dumps(data, indent=1))
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
