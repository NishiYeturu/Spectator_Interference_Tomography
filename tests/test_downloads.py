"""Downloads: a transfer cut short must not become a short file at its final name, and a digest
that differs from the committed one must not overwrite it (remediation finding N33)."""

from __future__ import annotations

import hashlib
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from scripts.data import download_all, download_production

BODY = bytes(range(256)) * 4096  # 1 MiB


class _Cut(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("Content-Length", str(len(BODY)))
        self.end_headers()
        if self.path.endswith("/full"):
            self.wfile.write(BODY)
        else:
            self.wfile.write(BODY[: len(BODY) // 2])  # then the connection closes

    def log_message(self, *a: object) -> None:
        pass


@pytest.fixture()
def server():  # type: ignore[no-untyped-def]
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Cut)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


@pytest.mark.parametrize("module", [download_all, download_production])
def test_a_cut_short_transfer_raises_and_leaves_no_file(server, tmp_path: Path, module) -> None:  # type: ignore[no-untyped-def]
    dest = tmp_path / "f.bin"
    with pytest.raises(RuntimeError, match="truncated"):
        module.fetch(f"{server}/cut", dest)
    assert not dest.exists() and not list(tmp_path.glob("*.part"))
    module.fetch(f"{server}/full", dest)
    assert dest.read_bytes() == BODY


def test_a_different_digest_never_overwrites_the_committed_one(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(download_production, "DERIVED", tmp_path)
    good = hashlib.sha256(b"good").hexdigest()
    download_production.record("ds", {"file.csv": good})
    with pytest.raises(SystemExit, match="differ from the committed"):
        download_production.record("ds", {"file.csv": hashlib.sha256(b"half").hexdigest()})
    assert good in (tmp_path / "ds" / "files.sha256").read_text()
    download_production.record("ds", {"file.csv": "f" * 64}, update=True)  # explicit only
    assert "f" * 64 in (tmp_path / "ds" / "files.sha256").read_text()


def test_loaders_refuse_a_file_that_differs_from_its_committed_digest(
    tmp_path: Path, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    from experiments.production import provenance

    (tmp_path / "ds").mkdir()
    (tmp_path / "ds" / "files.sha256").write_text(f"{hashlib.sha256(b'abc').hexdigest()}  x.csv\n")
    monkeypatch.setattr(provenance, "DIGESTS", tmp_path)
    f = tmp_path / "x.csv"
    f.write_bytes(b"abc")
    provenance.verify("ds", "x.csv", f)
    f.write_bytes(b"ab")
    with pytest.raises(RuntimeError, match="does not match"):
        provenance.verify("ds", "x.csv", f)
