"""The claims tracer lists every number in the sections and the workshop body, and flags gaps."""

import sys
from pathlib import Path

import pytest

import experiments.claims as cl


def test_claims_trace_sections_and_workshop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sec = tmp_path / "sections"
    sec.mkdir()
    (sec / "07_results.tex").write_text(r"Recall was \res{Rec}\%. \restab{tab_main}" + "\n")
    ws = tmp_path / "ws_body.tex"
    ws.write_text(r"Requests: \res{Num}; spread share \res{Missing}." + "\n")
    nums = tmp_path / "numbers.csv"
    nums.write_text('macro,value,source\nRec,52.4,results/a.csv\nNum,"3{,}000",results/b.csv\n')
    gen = tmp_path / "generated"
    gen.mkdir()
    (gen / "tab_main.tex").write_text("table\n")
    for name, value in {
        "SECTIONS": sec,
        "WORKSHOP": ws,
        "NUMBERS": nums,
        "HEADER": tmp_path / "none.md",
        "OUT": tmp_path / "CLAIMS.md",
        "GEN": gen,
        "FIGS": tmp_path,
        "REPO": tmp_path,
    }.items():
        monkeypatch.setattr(cl, name, value)
    monkeypatch.setattr(sys, "argv", ["claims", "--check"])
    with pytest.raises(SystemExit, match=r"workshop/ws_body\.tex: Missing"):
        cl.main()
    out = (tmp_path / "CLAIMS.md").read_text()
    assert "| 07_results.tex | `Rec` | 52.4 | `results/a.csv` |" in out
    assert "| workshop/ws_body.tex | `Num` |" in out
    assert "3 uses of 3 distinct numbers; 1 without a value." in out
