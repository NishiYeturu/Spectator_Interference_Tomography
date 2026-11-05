"""Flatten a TMLR preprint into a stand-alone arXiv source folder.

arXiv compiles the top-level .tex file, so the bundle puts main.tex at the root and rewrites the
``../`` paths used in the repository layout (paper/tmlr/main.tex reading ../sections etc.).
``--version v2`` bundles the v0.2 manuscript (paper/v2/): its own sections, plus the shared files
it reads from ../sections, which must not share a name with its own.
"""

from __future__ import annotations

import argparse
import re
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
#: A shared section read from the v0.2 manuscript, as in ``\input{../sections/impact.tex}``.
SHARED = re.compile(r"\{\.\./sections/([\w-]+\.tex)\}")


def rewrite(text: str) -> str:
    text = text.replace(r"\graphicspath{{../figures/}}", r"\graphicspath{{figures/}}")
    return re.sub(r"\{\.\./(sections|generated|preamble|references|figures)", r"{\1", text)


def sections_for(version: str, src: Path, main_tex: str) -> list[Path]:
    if version == "v1":
        return sorted((HERE / "sections").glob("*.tex"))
    own = sorted((src / "sections").glob("*.tex"))
    text = main_tex + "".join(p.read_text() for p in own)
    shared = [HERE / "sections" / name for name in sorted(set(SHARED.findall(text)))]
    clash = sorted({p.name for p in own} & {p.name for p in shared})
    if clash:
        raise SystemExit(f"shared and v0.2 sections share a name: {', '.join(clash)}")
    return own + shared


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--version", choices=["v1", "v2"], default="v1")
    ap.add_argument("--out", type=Path, default=None)
    a = ap.parse_args()
    src = HERE / ("tmlr" if a.version == "v1" else "v2")
    out: Path = a.out or HERE / "build" / ("arxiv" if a.version == "v1" else "arxiv-v2")
    if out.exists():
        shutil.rmtree(out)
    (out / "sections").mkdir(parents=True)
    for f in ("tmlr.sty", "tmlr.bst", "fancyhdr.sty", "math_commands.tex"):
        shutil.copy(src / f, out / f)
    main_tex = (src / "main.tex").read_text()
    (out / "main.tex").write_text(rewrite(main_tex))
    (out / "preprint.flag").write_text("arXiv build: named preprint\n")
    (out / "preamble.tex").write_text(rewrite((HERE / "preamble.tex").read_text()))
    for p in sections_for(a.version, src, main_tex):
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
