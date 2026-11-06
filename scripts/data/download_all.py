"""Download (or verify) every public dataset the analysis uses.

    python -m scripts.data.download_all            # traces + RCAEval RE2 OB/TT (about 2.5 GB)
    python -m scripts.data.download_all --traces-only

- Azure LLM inference traces (2023, CC-BY-4.0): committed under ``data/traces/``; verified by
  SHA-256 and re-downloaded from the Azure public dataset repository if missing.
- RCAEval RE2 Online Boutique and Train Ticket (Pham et al., WWW 2025 companion; MIT on GitHub
  and Hugging Face, CC-BY-4.0 on Zenodo record 14590730): fetched per case from the authors'
  Hugging Face mirror into ``data/external/rcaeval/`` (git-ignored), then checked against
  ``data/rcaeval_sha256.txt`` when that manifest is present.

The CPU testbed campaign is not downloaded: it is produced by ``scripts/cpu_testbed`` and
committed under ``data/testbed/``.
"""

from __future__ import annotations

import argparse
import hashlib
import http.client
import sys
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
TRACES = {
    "AzureLLMInferenceTrace_conv.csv": "2f1e5b666d4e3055fdbba98598ce2ec307767b9064e03e2fa46676dbcc7d0bf8",
    "AzureLLMInferenceTrace_code.csv": "54e9a6d2a4bd06ba1e060304b900abbc74cbea53de96506e60fe5bb4f2277fb6",
}
TRACE_URL = "https://raw.githubusercontent.com/Azure/AzurePublicDataset/master/data/{name}"
HF = "https://huggingface.co/datasets/phamquiluan/RCAEval/resolve/main/{path}"
RCAEVAL_DIR = REPO / "data" / "external" / "rcaeval"
RCAEVAL_SHA = REPO / "data" / "rcaeval_sha256.txt"
CASE_FILES = ("inject_time.txt", "traces.parquet", "metrics.parquet")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def fetch(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    with urllib.request.urlopen(url, timeout=600) as r, part.open("wb") as f:
        length = r.headers.get("Content-Length")
        expected, got = (int(length) if length else None), 0
        try:
            while block := r.read(1 << 20):
                f.write(block)
                got += len(block)
        except http.client.IncompleteRead as e:  # some Python versions raise instead
            got += len(e.partial)
    if expected is not None and got != expected:  # a cut-short transfer reads as a short file
        part.unlink(missing_ok=True)
        raise RuntimeError(f"{url}: received {got} of {expected} bytes (truncated download)")
    part.replace(dest)


def traces() -> None:
    for name, digest in TRACES.items():
        path = REPO / "data" / "traces" / name
        if path.exists() and sha256(path) != digest:  # a damaged earlier download: fetch again
            print(f"{name}: SHA-256 mismatch, downloading again")
            path.unlink()
        if not path.exists():
            print(f"downloading {name}")
            fetch(TRACE_URL.format(name=name), path)
        got = sha256(path)
        if got != digest:
            sys.exit(f"{name}: SHA-256 {got} does not match the expected {digest}")
        print(f"ok {name}")


def rcaeval(root: Path = RCAEVAL_DIR) -> None:
    import pandas as pd

    index = root / "cases.parquet"
    if not index.exists():
        fetch(HF.format(path="cases.parquet"), index)
    cases = pd.read_parquet(index)
    sel = cases[(cases["suite"] == "RE2") & cases["system"].isin(["ob", "tt"])]["case"]
    for i, case in enumerate(sorted(sel)):
        for f in CASE_FILES:
            dest = root / case / f
            if not (dest.exists() and dest.stat().st_size > 0):
                fetch(HF.format(path=f"{case}/{f}"), dest)
        if i % 20 == 0:
            print(f"rcaeval: {i + 1}/{len(sel)} cases")
    if RCAEVAL_SHA.exists():
        bad = []
        for line in RCAEVAL_SHA.read_text().splitlines():
            digest, rel = line.split(maxsplit=1)
            if sha256(root / rel) != digest:
                bad.append(rel)
        if bad:
            sys.exit(f"rcaeval: {len(bad)} files differ from {RCAEVAL_SHA.name}: {bad[:5]}")
        print(f"rcaeval: all files match {RCAEVAL_SHA.name}")


def write_manifest(root: Path = RCAEVAL_DIR) -> None:
    lines = [
        f"{sha256(p)}  {p.relative_to(root)}"
        for p in sorted(root.rglob("*"))
        if p.is_file() and p.name in (*CASE_FILES, "cases.parquet")
    ]
    RCAEVAL_SHA.write_text("\n".join(lines) + "\n")
    print(f"wrote {len(lines)} checksums to {RCAEVAL_SHA}")


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--traces-only", action="store_true")
    ap.add_argument("--rcaeval-dir", type=Path, default=RCAEVAL_DIR)
    ap.add_argument(
        "--write-manifest",
        action="store_true",
        help="record SHA-256 of the RCAEval files present (maintainers only)",
    )
    a = ap.parse_args()
    traces()
    if a.write_manifest:
        write_manifest(a.rcaeval_dir)
    elif not a.traces_only:
        rcaeval(a.rcaeval_dir)


if __name__ == "__main__":
    main()
