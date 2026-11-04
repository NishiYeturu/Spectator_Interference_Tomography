"""Flatten the TMLR preprint into a stand-alone arXiv source folder.

arXiv compiles the top-level .tex file, so the bundle puts main.tex at the root and rewrites the
``../`` paths used in the repository layout (paper/tmlr/main.tex reading ../sections etc.).
"""

from __future__ import annotations

import argparse
import re
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent


def rewrite(text: str) -> str:
    text = text.replace(r"\graphicspath{{../figures/}}", r"\graphicspath{{figures/}}")
    return re.sub(r"\{\.\./(sections|generated|preamble|references|figures)", r"{\1", text)


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--out", type=Path, default=HERE / "build" / "arxiv")
    a = ap.parse_args()
    out: Path = a.out
    if out.exists():
        shutil.rmtree(out)
    (out / "sections").mkdir(parents=True)
    for f in ("tmlr.sty", "tmlr.bst", "fancyhdr.sty", "math_commands.tex"):
        shutil.copy(HERE / "tmlr" / f, out / f)
    (out / "main.tex").write_text(rewrite((HERE / "tmlr" / "main.tex").read_text()))
    (out / "preprint.flag").write_text("arXiv build: named preprint\n")
    (out / "preamble.tex").write_text(rewrite((HERE / "preamble.tex").read_text()))
    for p in sorted((HERE / "sections").glob("*.tex")):
        (out / "sections" / p.name).write_text(rewrite(p.read_text()))
    shutil.copytree(HERE / "generated", out / "generated")
    figs = out / "figures"
    figs.mkdir()
    for p in sorted((HERE / "figures").glob("*.pdf")):
        shutil.copy(p, figs / p.name)
    shutil.copy(HERE / "references.bib", out / "references.bib")
    print(f"bundle written to {out}")


if __name__ == "__main__":
    main()
