"""Scan the double-blind submission for strings that identify the authors (audit F16).

    python scripts/release/anonymity_scan.py [--pdf PDF] [--tex DIR] [--zip SUPPLEMENT] [--json OUT]

Looks in the anonymous PDF's text and metadata and in every file of the anonymized supplement
(``scripts/release/anonymous_supplement.sh``), for two kinds of strings:

- ``identifying``: the authors' names, emails, affiliations, account handle and id, the private
  repository's name and session links. Any match fails the scan (exit status 1).
- ``review``: strings that do not name the authors but could narrow them down or reveal the
  build environment (home-directory paths, host names in run manifests, institution
  abbreviations, links to code hosts). They are listed for a person to judge; they do not fail
  the scan.

A clean scan is necessary, not sufficient: it cannot see identity in images, in the style of the
writing, in self-citations phrased in the first person, or in strings it does not know. Open the
PDF and the archive and check them by hand before uploading (``docs/AUTHOR_CHECKLIST.md``).
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
IDENTIFYING = [
    r"ayaan", r"sreenishanth", r"yeturu", r"askhan21", r"nyeturu2", r"ayaan-kk", r"164173557",
    r"\bSIT-2\b", r"arizona state", r"grainger", r"urbana-champaign",
    r"claude\.ai/code/session", r"ayaansahilkhan",
]  # fmt: skip
REVIEW = [
    r"/home/[a-z_][a-z0-9_-]*", r"/root/", r"/Users/[A-Za-z]", r"\bASU\b", r"\bUIUC\b",
    r"\billinois\.edu\b", r"\basu\.edu\b", r"github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+",
    r'"host(name)?"\s*:\s*"[^"]+"',
]  # fmt: skip
TEXT_SUFFIXES = {".tex", ".bib", ".md", ".txt", ".py", ".json", ".csv", ".jsonl", ".yml",
                 ".yaml", ".toml", ".cfg", ".sh", ".bst", ".sty", ".cls", ".sha256", ".log",
                 ".ini", ".rst", ""}  # fmt: skip
MAX_LINE = 200


def _scan_text(text: str, where: str, out: list[dict[str, str]]) -> None:
    for kind, pats in (("identifying", IDENTIFYING), ("review", REVIEW)):
        for pat in pats:
            for m in re.finditer(pat, text, flags=re.IGNORECASE):
                line_start = text.rfind("\n", 0, m.start()) + 1
                line_end = text.find("\n", m.end())
                line = text[line_start : line_end if line_end >= 0 else len(text)].strip()
                lineno = text.count("\n", 0, m.start()) + 1
                out.append({"kind": kind, "pattern": pat, "where": f"{where}:{lineno}",
                            "match": m.group(0), "context": line[:MAX_LINE]})  # fmt: skip


def scan_pdf(pdf: Path, out: list[dict[str, str]]) -> dict[str, str]:
    info = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True, check=True).stdout
    meta = {}
    for line in info.splitlines():
        key, _, value = line.partition(":")
        meta[key.strip()] = value.strip()
    for key in ("Title", "Subject", "Keywords", "Author", "Creator", "Producer"):
        if meta.get(key):
            _scan_text(meta[key], f"{pdf.name} metadata {key}", out)
    if meta.get("Author"):
        out.append({"kind": "identifying", "pattern": "Author metadata", "where":
                    f"{pdf.name} metadata", "match": meta["Author"], "context": meta["Author"]})  # fmt: skip
    text = subprocess.run(["pdftotext", "-layout", str(pdf), "-"], capture_output=True,
                          text=True, check=True).stdout  # fmt: skip
    _scan_text(text, f"{pdf.name} text", out)
    return meta


def scan_tree(root: Path, out: list[dict[str, str]]) -> int:
    n = 0
    for f in sorted(root.rglob("*")):
        if f.is_file() and f.suffix in TEXT_SUFFIXES:
            try:
                text = f.read_text()
            except UnicodeDecodeError:
                continue
            n += 1
            _scan_text(text, str(f.relative_to(REPO) if f.is_relative_to(REPO) else f), out)
    return n


def scan_zip(path: Path, out: list[dict[str, str]]) -> int:
    n = 0
    with zipfile.ZipFile(path) as z:
        for info in z.infolist():
            _scan_text(info.filename, f"{path.name} entry name", out)
            if info.is_dir() or Path(info.filename).suffix not in TEXT_SUFFIXES:
                continue
            if info.file_size > 50_000_000:
                continue
            try:
                text = z.read(info).decode()
            except UnicodeDecodeError:
                continue
            n += 1
            _scan_text(text, f"{path.name}/{info.filename}", out)
    return n


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--pdf", type=Path, default=REPO / "paper" / "build" / "sit-v2-tmlr.pdf")
    ap.add_argument("--tex", type=Path, default=None,
                    help="also scan these LaTeX sources (the repository's own sources name the "
                    "authors by design; the supplement's copies are anonymized)")  # fmt: skip
    ap.add_argument("--zip", type=Path, default=None, help="the anonymized supplement")
    ap.add_argument("--json", type=Path, default=None, help="write the findings here")
    a = ap.parse_args()
    found: list[dict[str, str]] = []
    report: dict[str, object] = {}
    report["pdf_metadata"] = scan_pdf(a.pdf, found)
    if a.tex:
        report["tex_files"] = scan_tree(a.tex, found)
    if a.zip:
        report["supplement_text_files"] = scan_zip(a.zip, found)
    ident = [f for f in found if f["kind"] == "identifying"]
    review = [f for f in found if f["kind"] == "review"]
    report.update({"identifying": ident, "review": review, "clean": not ident,
                   "note": "A clean scan is necessary, not sufficient; check by hand."})  # fmt: skip
    if a.json:
        a.json.parent.mkdir(parents=True, exist_ok=True)
        a.json.write_text(json.dumps(report, indent=1) + "\n")
    for f in ident:
        print(f"IDENTIFYING {f['where']}: {f['match']!r} in {f['context']!r}")
    by_pat: dict[str, int] = {}
    for f in review:
        by_pat[f["pattern"]] = by_pat.get(f["pattern"], 0) + 1
    for pat, n in sorted(by_pat.items()):
        print(f"review: {n} match(es) of {pat}")
    print(json.dumps({"identifying": len(ident), "review": len(review), "clean": not ident}))
    if ident:
        sys.exit(1)


if __name__ == "__main__":
    main()
