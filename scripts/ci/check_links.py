"""Check that relative links in the repository's Markdown files point at files that exist.

    python3 scripts/ci/check_links.py

External links (http, https, mailto) and pure anchors are not fetched; a link with an anchor is
checked for its file part only. Code spans and fenced blocks are skipped. Exit status 1 with one
line per broken link.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LINK = re.compile(r"(?<!!)\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
IMAGE = re.compile(r"!\[[^\]]*\]\(([^)\s]+)\)")


def markdown_files() -> list[Path]:
    out = subprocess.run(["git", "ls-files", "*.md"], cwd=ROOT, capture_output=True, text=True,
                         check=True).stdout.split()  # fmt: skip
    return [ROOT / f for f in out]


def links(text: str) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    fenced = False
    for n, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith("```"):
            fenced = not fenced
            continue
        if fenced:
            continue
        line = re.sub(r"`[^`]*`", "", line)
        for m in list(LINK.finditer(line)) + list(IMAGE.finditer(line)):
            found.append((n, m.group(1)))
    return found


def main() -> int:
    broken = []
    for f in markdown_files():
        for n, target in links(f.read_text(encoding="utf-8")):
            if re.match(r"^[a-z][a-z0-9+.-]*:", target) or target.startswith("#"):
                continue
            path = target.split("#", 1)[0]
            if not path:
                continue
            if not (f.parent / path).exists():
                broken.append(f"{f.relative_to(ROOT)}:{n}: {target}")
    for b in broken:
        print(b)
    print(f"{len(markdown_files())} files checked, {len(broken)} broken links", file=sys.stderr)
    return 1 if broken else 0


if __name__ == "__main__":
    sys.exit(main())
