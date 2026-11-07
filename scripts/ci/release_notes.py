"""Print the section of CHANGELOG.md for a version tag (the release workflow's notes).

    python3 scripts/ci/release_notes.py v0.3.0

The section starts at a heading "## [0.3.0]" or "## 0.3.0" and ends at the next "## " heading.
Exit status 1 if the version has no section: a release without notes is not published.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def section(text: str, version: str) -> str | None:
    head = re.compile(rf"^## \[?{re.escape(version)}\]?(\s|$)")
    out: list[str] = []
    inside = False
    for line in text.splitlines():
        if line.startswith("## "):
            if inside:
                break
            inside = bool(head.match(line))
            continue
        if inside:
            out.append(line)
    return "\n".join(out).strip() + "\n" if inside or out else None


def main() -> int:
    tag = sys.argv[1] if len(sys.argv) > 1 else ""
    version = tag[1:] if tag.startswith("v") else tag
    notes = section((ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), version)
    if not notes or not notes.strip():
        print(f"CHANGELOG.md has no section for {version!r}", file=sys.stderr)
        return 1
    sys.stdout.write(notes)
    return 0


if __name__ == "__main__":
    sys.exit(main())
