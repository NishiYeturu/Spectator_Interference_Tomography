"""Re-verify every reference in a BibTeX file against Crossref (DOI) or the arXiv API (eprint).

    python -m scripts.verify_references paper/references.bib [--report docs/REFCHECK.md]

An entry passes when the registry returns a record whose normalised title matches the entry's
title (sequence-similarity ratio >= 0.85). Entries with only a URL are listed for manual
checking. Exit status is non-zero if any DOI or arXiv entry fails.
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

UA = {"User-Agent": "sit-refcheck/0.1 (research artifact reference verification)"}


def parse_bib(text: str) -> list[dict[str, str]]:
    out = []
    for m in re.finditer(r"^@(\w+)\{([^,]+),", text, re.MULTILINE):
        i = text.index("{", m.start())
        depth = 0
        for j in range(i, len(text)):
            if text[j] == "{":
                depth += 1
            elif text[j] == "}":
                depth -= 1
                if depth == 0:
                    body = text[m.start() : j + 1]
                    break
        fields = {"type": m.group(1).lower(), "key": m.group(2).strip()}
        for f in ("title", "doi", "eprint", "url", "year", "verified-note"):
            fm = re.search(
                rf"^\s*{f}\s*=\s*\{{(.*?)\}},?\s*$", body, re.MULTILINE | re.IGNORECASE
            )
            if fm:
                fields[f] = fm.group(1).strip()
        out.append(fields)
    return out


def norm(s: str) -> str:
    s = re.sub(r"<[^>]+>", "", s)  # MathML/JATS markup in some Crossref titles
    s = re.sub(r"\\[a-zA-Z]+|[{}$\\]", "", s)
    return re.sub(r"[^a-z0-9]", "", s.lower())


def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def crossref_title(doi: str) -> str:
    data = json.loads(_get("https://api.crossref.org/works/" + urllib.parse.quote(doi)))
    msg = data["message"]
    title = str((msg.get("title") or [""])[0])
    subtitle = str((msg.get("subtitle") or [""])[0])
    # Crossref often splits "Main: Subtitle" into two fields.
    return f"{title}: {subtitle}" if subtitle else title


def arxiv_title(eprint: str) -> str:
    xml = _get(
        "https://export.arxiv.org/api/query?id_list=" + urllib.parse.quote(eprint)
    )
    root = ET.fromstring(xml)
    ns = {"a": "http://www.w3.org/2005/Atom"}
    entry = root.find("a:entry", ns)
    if entry is None:
        return ""
    t = entry.find("a:title", ns)
    return " ".join((t.text or "").split()) if t is not None else ""


def check(entry: dict[str, str]) -> tuple[str, str, float]:
    want = norm(entry.get("title", ""))
    for kind, fn, ident in (
        ("doi", crossref_title, entry.get("doi")),
        ("arxiv", arxiv_title, entry.get("eprint")),
    ):
        if not ident:
            continue
        for attempt in range(3):
            try:
                got = fn(ident)
                break
            except (OSError, ValueError, KeyError, ET.ParseError):  # transient: retry
                time.sleep(2.0 * (attempt + 1))
        else:
            return kind, "error", 0.0
        have = norm(got)
        ratio = difflib.SequenceMatcher(None, want, have).ratio()
        prefix = len(have) >= 4 and (want.startswith(have) or have.startswith(want))
        return kind, ("ok" if ratio >= 0.85 or prefix else "title-mismatch"), ratio
    return "url", "manual", 0.0


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("bib")
    ap.add_argument("--report", default="")
    a = ap.parse_args()
    entries = parse_bib(Path(a.bib).read_text())
    rows = []
    failed = 0
    for e in entries:
        kind, status, ratio = check(e)
        if status == "title-mismatch" and e.get("verified-note"):
            status = (
                "ok-noted"  # known, documented title variant (see the entry's note)
            )
        rows.append(
            (
                e["key"],
                kind,
                status,
                ratio,
                e.get("doi") or e.get("eprint") or e.get("url", ""),
            )
        )
        if status in ("error", "title-mismatch"):
            failed += 1
        time.sleep(0.15)
    lines = [
        "| key | via | status | title match | identifier |",
        "|---|---|---|---|---|",
    ]
    lines += [f"| {k} | {v} | {s} | {r:.2f} | {i} |" for k, v, s, r, i in rows]
    summary = {
        s: sum(1 for r in rows if r[2] == s)
        for s in ("ok", "ok-noted", "manual", "title-mismatch", "error")
    }
    text = (
        f"# Reference verification ({time.strftime('%Y-%m-%d')})\n\n"
        f"{len(rows)} entries: {summary}\n\n" + "\n".join(lines) + "\n"
    )
    if a.report:
        Path(a.report).write_text(text)
    print(f"{len(rows)} entries: {summary}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
