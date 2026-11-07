"""Write the drill figures quoted in the portfolio from the drill records, so none is typed by hand.

    python3 scripts/ops/portfolio_numbers.py          # rewrite the marked passages
    python3 scripts/ops/portfolio_numbers.py --check  # exit 1 if a passage differs (CI, tests)

The passages sit between ``<!-- BEGIN:drills -->`` and ``<!-- END:drills -->`` in
docs/portfolio/RESUME.md, docs/portfolio/PROJECT_SUMMARY.md and README.md. Sources: the drill definitions
(scripts/drills/drill.py), the counted records (results/drills/<drill>/summary.json) and the
superseded ones (results/drills/superseded/<run>/summary.json). Review 12 (R10) asked for this.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "drills"))
import drill as d  # noqa: E402  (the scenario definitions)

FILES = (
    ROOT / "docs/portfolio/RESUME.md",
    ROOT / "docs/portfolio/PROJECT_SUMMARY.md",
    ROOT / "README.md",
)
BLOCK = re.compile(r"(<!-- BEGIN:drills -->)(.*?)(<!-- END:drills -->)", re.S)


def figures() -> dict[str, object]:
    recs = [
        json.loads(p.read_text()) for p in sorted((ROOT / "results/drills").glob("*/summary.json"))
    ]
    sup = [p for p in (ROOT / "results/drills/superseded").iterdir() if p.is_dir()]
    failed = sorted(((r["number"], r["title"].split(" (")[0]) for r in recs
                     if r["verdict"] != "pass"), key=lambda x: (x[0].startswith("C"), x[0]))  # fmt: skip
    ran = {r["scenario"] for r in recs}
    return {"defined": len(d.SCENARIOS),
            "incident": sum(s.number.isdigit() for s in d.SCENARIOS),
            "plane": sum(not s.number.isdigit() for s in d.SCENARIOS),
            "run": len(recs), "passed": sum(r["verdict"] == "pass" for r in recs),
            "failed": failed, "superseded": len(sup),
            "not_run": sorted(s.number for s in d.SCENARIOS if s.name not in ran)}  # fmt: skip


def passage(f: dict[str, object]) -> str:
    failed, not_run = f["failed"], f["not_run"]
    assert isinstance(failed, list) and isinstance(not_run, list)
    out = (f"{f['run']} of the {f['defined']} scripted drills ({f['incident']} incident drills "
           f"and {f['plane']} failure experiments on the monitoring plane) have a counted record, "
           f"and {f['passed']} of those met every expectation set before they ran")  # fmt: skip
    if failed:
        out += ("; the " + ("one that did not is drill " if len(failed) == 1 else
                            f"{len(failed)} that did not are drills ")
                + ", ".join(f"{n} ({t[0].lower() + t[1:]})" for n, t in failed))  # fmt: skip
    if not_run:
        out += f"; not yet run: {', '.join(not_run)}"
    out += (f". A GPU drill needs hardware and was not run, and {f['superseded']} earlier runs "
            "are kept as superseded, each with its reason")  # fmt: skip
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    text = passage(figures())
    bad = 0
    for p in FILES:
        s = p.read_text()
        if not BLOCK.search(s):
            print(f"{p.relative_to(ROOT)}: no drills block", file=sys.stderr)
            bad += 1
            continue
        new = BLOCK.sub(lambda m: m.group(1) + text + m.group(3), s)
        if new != s:
            if a.check:
                print(
                    f"{p.relative_to(ROOT)}: drill figures differ from the records", file=sys.stderr
                )
                bad += 1
            else:
                p.write_text(new)
                print(f"updated {p.relative_to(ROOT)}")
    print(text)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
