"""Report where each built version's main text ends and fail if it is over its venue's length.

    python3 check_pages.py            # after make tmlr preprint workshop

The main text is everything before the references; each main.tex places ``\\label{main-end}``
just before its bibliography, and LaTeX records that label's page in the ``.aux`` file. TMLR
asks for reviews within two weeks for submissions of up to 12 pages of main content and four
weeks beyond that (https://jmlr.org/tmlr/faq.html); the workshop version is limited to 4 pages.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
#: Built version -> (name, page limit of its main text, or None to report only). The named
#: preprint (arXiv) has no length limit; it carries the author block and acknowledgments that the
#: anonymous submission leaves out.
LIMITS: dict[str, tuple[str, int | None]] = {
    "tmlr/main.aux": ("TMLR submission", 12),
    "tmlr/main-preprint.aux": ("preprint", None),
    "workshop/main.aux": ("workshop", 4),
    # v0.2: over 12 pages is allowed (four-week review), so its length is reported, not enforced.
    "v2/main.aux": ("TMLR v0.2", None),
    "v2/main-preprint.aux": ("v0.2 preprint", None),
}
LABEL = re.compile(r"\\newlabel\{main-end\}\{\{[^{}]*\}\{(\d+)\}")


def main_end_page(aux: Path) -> int | None:
    m = LABEL.search(aux.read_text(errors="replace")) if aux.exists() else None
    return int(m.group(1)) if m else None


def main() -> None:
    over, seen = [], 0
    for rel, (name, limit) in LIMITS.items():
        page = main_end_page(HERE / rel)
        if page is None:
            print(f"{name:16s} not built ({rel})")
            continue
        seen += 1
        if limit is None:
            print(f"{name:16s} main text ends on page {page:2d} (no limit)")
            continue
        flag = "OK" if page <= limit else "OVER"
        print(f"{name:16s} main text ends on page {page:2d} (limit {limit}) {flag}")
        if page > limit:
            over.append(name)
    if not seen:
        sys.exit("no built version found; run make tmlr preprint workshop first")
    if over:
        sys.exit("over length: " + ", ".join(over))


if __name__ == "__main__":
    main()
