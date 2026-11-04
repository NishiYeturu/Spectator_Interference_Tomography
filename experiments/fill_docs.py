"""Fill the numbers in README.md, docs/CAREER.md and docs/FINAL_REPORT.md from generated results.

    python -m experiments.fill_docs [--check]

Each document holds blocks delimited by ``<!-- BEGIN:name -->`` and ``<!-- END:name -->``. A
block's template lives in ``docs/templates/<name>.md`` and refers to generated numbers as
``{MacroName}`` (the names in ``results/summary/numbers.csv``, as used by the paper's ``\\res``).
This script renders every template and writes it between the markers, so no number in these
documents is typed by hand. A name without a value renders as ``NOT YET RUN``; ``--check`` exits
non-zero if any does, or if a document is out of date.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import pandas as pd

from experiments.data import REPO

NUMBERS = REPO / "results" / "summary" / "numbers.csv"
TEMPLATES = REPO / "docs" / "templates"
DOCS = [REPO / "README.md", REPO / "docs" / "CAREER.md", REPO / "docs" / "FINAL_REPORT.md"]
BLOCK = re.compile(r"(<!-- BEGIN:([a-z0-9-]+) -->\n)(.*?)(<!-- END:\2 -->)", re.S)
FIELD = re.compile(r"\{([A-Za-z]+)\}")


def _plain(value: str) -> str:
    """A LaTeX macro value as plain text (thousands separators, escaped percent)."""
    return value.replace("{,}", ",").replace("\\%", "%").replace("$", "")


def load_numbers(path: Path = NUMBERS) -> dict[str, str]:
    if not path.exists():
        return {}
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    return {r.macro: _plain(r.value) for r in df.itertuples()}


def render(template: str, numbers: dict[str, str], missing: list[str]) -> str:
    def sub(m: re.Match[str]) -> str:
        name = m.group(1)
        if name not in numbers:
            missing.append(name)
            return f"NOT YET RUN ({name})"
        return numbers[name]

    return FIELD.sub(sub, template)


def fill(text: str, numbers: dict[str, str], missing: list[str]) -> str:
    def block(m: re.Match[str]) -> str:
        name = m.group(2)
        tpl = TEMPLATES / f"{name}.md"
        if not tpl.exists():
            missing.append(f"template {name}")
            return m.group(0)
        body = render(tpl.read_text(), numbers, missing).rstrip() + "\n"
        return m.group(1) + body + m.group(4)

    return BLOCK.sub(block, text)


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    numbers = load_numbers()
    missing: list[str] = []
    stale = []
    for doc in DOCS:
        old = doc.read_text()
        new = fill(old, numbers, missing)
        if new != old:
            if a.check:
                stale.append(doc.relative_to(REPO).as_posix())
            else:
                doc.write_text(new)
                print(f"filled {doc.relative_to(REPO)}")
    if a.check and (missing or stale):
        sys.exit(f"missing: {sorted(set(missing))}; out of date: {stale}")
    if missing:
        print("numbers without a value:", ", ".join(sorted(set(missing))))


if __name__ == "__main__":
    main()
