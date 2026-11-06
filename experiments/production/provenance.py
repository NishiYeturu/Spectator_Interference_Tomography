"""Check a raw production file against the SHA-256 committed when it was first downloaded.

The committed digests (``data/production/<dataset>/files.sha256``) pin our copy: a check shows the
file has not changed since then (it cannot show equality with the publisher's release; see
``docs/DATASETS.md``). Loaders call :func:`verify` so that a truncated or replaced download stops
an analysis instead of silently changing its result (remediation finding N33).
"""

from __future__ import annotations

import hashlib
from functools import cache
from pathlib import Path

from experiments.data import REPO

DIGESTS = REPO / "data" / "production"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def committed(dataset: str) -> dict[str, str]:
    out = {}
    for line in (DIGESTS / dataset / "files.sha256").read_text().splitlines():
        digest, name = line.split(maxsplit=1)
        out[name] = digest
    return out


@cache
def _verified(path: str, mtime_ns: int, size: int, expected: str) -> bool:
    return sha256(Path(path)) == expected


def verify(dataset: str, name: str, path: Path) -> None:
    """Raise if ``path`` differs from the digest committed for ``name`` (cached per file state)."""
    expected = committed(dataset).get(name)
    if expected is None:
        raise RuntimeError(f"no committed SHA-256 for {dataset}/{name}")
    st = path.stat()
    if not _verified(str(path), st.st_mtime_ns, st.st_size, expected):
        raise RuntimeError(
            f"{path} does not match its committed SHA-256 ({dataset}/{name}): a truncated or "
            "replaced download; delete it and download again"
        )
