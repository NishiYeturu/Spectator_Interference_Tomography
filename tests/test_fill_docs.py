"""The document filler renders generated numbers between markers and flags missing ones."""

from pathlib import Path

import pytest

import experiments.fill_docs as fd


def test_render_and_fill(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "x.md").write_text("Recall {Rec}% over {Num} requests; {Missing}.\n")
    monkeypatch.setattr(fd, "TEMPLATES", tmp_path)
    numbers = {"Rec": "52.4", "Num": "84,000"}
    missing: list[str] = []
    text = "head\n<!-- BEGIN:x -->\nold text\n<!-- END:x -->\ntail\n"
    out = fd.fill(text, numbers, missing)
    assert out == (
        "head\n<!-- BEGIN:x -->\nRecall 52.4% over 84,000 requests; NOT YET RUN (Missing).\n"
        "<!-- END:x -->\ntail\n"
    )
    assert missing == ["Missing"]
    # Idempotent: filling the output again changes nothing.
    assert fd.fill(out, numbers, []) == out


def test_plain_converts_latex_values(tmp_path: Path) -> None:
    csv = tmp_path / "numbers.csv"
    csv.write_text('macro,value,source\nA,"3{,}000",s\nB,4.5\\%,s\n')
    assert fd.load_numbers(csv) == {"A": "3,000", "B": "4.5%"}
