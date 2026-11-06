"""Download, at pinned revisions, the production latency traces of the v0.2 extension.

    python -m scripts.data.download_production freeinference [--tables requests]
    python -m scripts.data.download_production burstgpt

Raw files go to ``data/external/<dataset>/`` (git-ignored); every file is checked against the
publisher's own checksum when one is published (Hugging Face LFS SHA-256) and its SHA-256 is
written to ``data/production/<dataset>/files.sha256`` (committed). The analysis never reads a file
whose digest is not in that list.

- **FreeInference Agentic Trace** (Nixon et al. 2026, CC BY 4.0), Hugging Face dataset
  ``harvardMadsys/freeinference_agentic_trace`` at revision ``FI_REVISION``. The request table is
  fetched column by column with HTTP range reads (``--tables requests``), because each weekly
  ``requests.parquet`` also carries per-request prefix-block ids (8.3 GB in total) that SIT does not
  use.
- **BurstGPT** (Wang et al., KDD 2025, CC BY 4.0), GitHub release ``v2.0`` of ``HPMLL/BurstGPT``.
"""

from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import sys
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
EXTERNAL = REPO / "data" / "external"
DERIVED = REPO / "data" / "production"

FI_REPO = "harvardMadsys/freeinference_agentic_trace"
FI_REVISION = "bb26cf72c9c20f2b05f765d88548156a74d3c253"
FI_API = f"https://huggingface.co/api/datasets/{FI_REPO}/revision/{FI_REVISION}?blobs=true"
FI_FILE = f"https://huggingface.co/datasets/{FI_REPO}/resolve/{FI_REVISION}/{{path}}"
#: Request columns SIT needs (timing, stratum, status, size, session); block ids, role-token
#: breakdowns, tool definitions and input mutations are not fetched.
FI_REQUEST_COLUMNS = (
    "session_id",
    "step",
    "link_reason",
    "step_trigger",
    "start_ms",
    "end_ms",
    "ttft_ms",
    "model",
    "provider",
    "stream",
    "prompt_tokens",
    "completion_tokens",
    "cache_read_tokens",
    "n_messages",
    "finish_reason",
)

BURST_TAG = "v2.0"
BURST_FILES = ("BurstGPT_1.csv", "BurstGPT_2.csv", "BurstGPT_3.csv")
BURST_URL = f"https://github.com/HPMLL/BurstGPT/releases/download/{BURST_TAG}/{{name}}"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def fetch(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "sit-research-download"})
    with urllib.request.urlopen(req, timeout=900) as r, part.open("wb") as f:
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


UPDATE = [False]


def record(dataset: str, rows: dict[str, str], update: bool = False) -> None:
    """Add new digests; a digest that differs from the committed one is an error unless
    ``update`` (``--update-digests``) says the publisher's file really changed."""
    out = DERIVED / dataset / "files.sha256"
    out.parent.mkdir(parents=True, exist_ok=True)
    old = {}
    if out.exists():
        for line in out.read_text().splitlines():
            digest, name = line.split(maxsplit=1)
            old[name] = digest
    changed = {n: d for n, d in rows.items() if n in old and old[n] != d}
    if changed and not update:
        sys.exit(
            f"{dataset}: {sorted(changed)} differ from the committed SHA-256 (a truncated or "
            "replaced download?). Delete them and download again; pass --update-digests only if "
            "the publisher's files changed."
        )
    old.update(rows)
    out.write_text("".join(f"{d}  {n}\n" for n, d in sorted(old.items())))


def freeinference_listing() -> list[dict[str, object]]:
    req = urllib.request.Request(FI_API, headers={"User-Agent": "sit-research-download"})
    with urllib.request.urlopen(req, timeout=120) as r:
        meta = json.load(r)
    if meta.get("sha") != FI_REVISION:
        sys.exit(f"revision mismatch: {meta.get('sha')}")
    return list(meta["siblings"])


def freeinference(small_only: bool = True) -> None:
    """Metadata, session tables and per-week manifests (small files), verified by LFS SHA-256."""
    root = EXTERNAL / "freeinference"
    rows = {}
    for s in freeinference_listing():
        name = str(s["rfilename"])
        small = (
            name == "README.md"
            or name.endswith("manifest.json")
            or name.endswith("tables.json")
            or name.endswith("sessions.parquet")
        )
        if small_only and not small:
            continue
        dest = root / name
        lfs = s.get("lfs") or {}
        if not dest.exists() or (lfs and dest.stat().st_size != lfs.get("size")):
            fetch(FI_FILE.format(path=name), dest)
        digest = sha256(dest)
        if lfs and digest != lfs.get("sha256"):
            sys.exit(f"{name}: SHA-256 {digest} differs from the published {lfs.get('sha256')}")
        rows[name] = digest
    record("freeinference", rows, UPDATE[0])
    print(f"freeinference: {len(rows)} files verified")


def freeinference_requests(columns: tuple[str, ...] = FI_REQUEST_COLUMNS) -> None:
    """The SIT columns of every weekly request table, read by HTTP range requests."""
    import fsspec
    import pyarrow.parquet as pq

    root = EXTERNAL / "freeinference" / "requests_sit"
    root.mkdir(parents=True, exist_ok=True)
    fs = fsspec.filesystem("https")
    rows = {}
    for s in freeinference_listing():
        name = str(s["rfilename"])
        if not name.endswith("processed/requests.parquet"):
            continue
        week = name.split("/")[1]
        dest = root / f"{week}.parquet"
        if not dest.exists():
            with fs.open(FI_FILE.format(path=name), "rb", block_size=1 << 22) as f:
                pf = pq.ParquetFile(f)
                present = [c for c in columns if c in pf.schema_arrow.names]
                table = pf.read(columns=present)
            pq.write_table(table, dest)
        rows[f"requests_sit/{week}.parquet"] = sha256(dest)
        print(f"{week}: {pq.ParquetFile(dest).metadata.num_rows} requests")
    record("freeinference", rows, UPDATE[0])


def burstgpt() -> None:
    root = EXTERNAL / "burstgpt"
    rows = {}
    for name in BURST_FILES:
        dest = root / name
        if not dest.exists():
            fetch(BURST_URL.format(name=name), dest)
        rows[name] = sha256(dest)
        print(f"ok {name}")
    record("burstgpt", rows, UPDATE[0])


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("dataset", choices=["freeinference", "burstgpt"])
    ap.add_argument("--tables", nargs="*", default=[], choices=["requests"])
    ap.add_argument(
        "--update-digests",
        action="store_true",
        help="accept digests that differ from the committed ones (publisher changed)",
    )
    a = ap.parse_args()
    UPDATE[0] = a.update_digests
    if a.dataset == "freeinference":
        freeinference()
        if "requests" in a.tables:
            freeinference_requests()
    else:
        burstgpt()


if __name__ == "__main__":
    main()
