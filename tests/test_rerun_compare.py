"""The re-run comparison separates byte identity, equal content, floating-point noise, larger float
differences and real differences, and never calls a changed decision, count or missing value
'close' or 'floats differ' (experiments/reverify/rerun.py)."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from experiments.reverify.rerun import RTOL, _compare_file, _overlay, compare_tree


def _csv(path: Path, **cols: list[object]) -> Path:
    pd.DataFrame(cols).to_csv(path, index=False)
    return path


def test_identical_bytes(tmp_path: Path) -> None:
    a = _csv(tmp_path / "a.csv", x=[1.0, 2.0])
    b = _csv(tmp_path / "b.csv", x=[1.0, 2.0])
    assert _compare_file(a, b) == {"status": "identical"}


def test_same_content_in_different_bytes_is_equal(tmp_path: Path) -> None:
    a, b = tmp_path / "a.csv", tmp_path / "b.csv"
    a.write_text("x,y\n1.0,2\n")
    b.write_text("x,y\n1.00,2\n")
    assert _compare_file(a, b) == {"status": "equal"}


def test_last_bit_float_noise_is_close_and_reported(tmp_path: Path) -> None:
    v = 0.1 + 0.2
    a = _csv(tmp_path / "a.csv", x=[v, 1.0], n=[3, 4])
    b = _csv(tmp_path / "b.csv", x=[v * (1 + 4e-16), 1.0], n=[3, 4])
    r = _compare_file(a, b)
    assert r["status"] == "close"
    assert set(r["columns"]) == {"x"}
    assert r["columns"]["x"]["cells"] == 1 and r["columns"]["x"]["beyond_tolerance"] == 0


def test_float_beyond_tolerance_is_reported_as_floats_differ(tmp_path: Path) -> None:
    a = _csv(tmp_path / "a.csv", x=[1.0, 2.0], n=[1, 2])
    b = _csv(tmp_path / "b.csv", x=[1.0, 2.0 * (1 + 100 * RTOL)], n=[1, 2])
    r = _compare_file(a, b)
    assert r["status"] == "floats differ"
    assert r["columns"]["x"]["beyond_tolerance"] == 1
    assert abs(r["columns"]["x"]["max_rel"] - 100 * RTOL) < 1e-12


def test_a_value_turning_missing_or_infinite_is_different(tmp_path: Path) -> None:
    a, b, c = tmp_path / "a.csv", tmp_path / "b.csv", tmp_path / "c.csv"
    a.write_text("x,n\n1.0,1\n2.0,2\n")
    b.write_text("x,n\n1.0,1\n,2\n")  # an empty cell is read as NaN
    r = _compare_file(a, b)
    assert r["status"] == "different" and r["columns"]["x"]["missing_changed"] == 1
    c.write_text("x,n\n1.0,1\ninf,2\n")
    assert _compare_file(a, c)["status"] == "different"


def test_shape_or_columns_differ(tmp_path: Path) -> None:
    a = _csv(tmp_path / "a.csv", x=[1.0, 2.0])
    assert _compare_file(a, _csv(tmp_path / "b.csv", x=[1.0]))["status"] == "different"
    assert _compare_file(a, _csv(tmp_path / "c.csv", y=[1.0, 2.0]))["status"] == "different"


def test_nan_matches_nan(tmp_path: Path) -> None:
    a, b = tmp_path / "a.csv", tmp_path / "b.csv"
    a.write_text("x,n\n,1\n1.0,2\n")  # an empty cell is read as NaN
    b.write_text("x,n\nNaN,1\n1.0,2\n")
    assert _compare_file(a, b)["status"] == "equal"


def test_json_close_and_different(tmp_path: Path) -> None:
    a, b, c = tmp_path / "a.json", tmp_path / "b.json", tmp_path / "c.json"
    a.write_text(json.dumps({"p": 0.3, "n": 5, "nested": {"q": [0.1, 0.2]}}))
    b.write_text(json.dumps({"p": 0.3 * (1 + 2e-16), "n": 5, "nested": {"q": [0.1, 0.2]}}))
    c.write_text(json.dumps({"p": 0.3, "n": 6, "nested": {"q": [0.1, 0.2]}}))
    assert _compare_file(a, b)["status"] == "close"
    r = _compare_file(a, c)
    assert r["status"] == "different" and r["keys"] == {"n": "different"}
    d = tmp_path / "d.json"
    d.write_text(json.dumps({"p": 0.31, "n": 5, "nested": {"q": [0.1, 0.2]}}))
    r = _compare_file(a, d)
    assert r["status"] == "floats differ" and r["keys"] == {"p": "floats differ"}


def test_missing_file_and_extra_files(tmp_path: Path) -> None:
    committed, fresh = tmp_path / "c", tmp_path / "f"
    committed.mkdir()
    fresh.mkdir()
    _csv(committed / "a.csv", x=[1.0])
    _csv(fresh / "b.csv", x=[1.0])
    (committed / "timing.json").write_text("{}")  # wall-clock time: skipped
    res = compare_tree(committed, fresh)
    assert res["files"] == {"a.csv": {"status": "missing"}}
    assert res["only_in_rerun"] == ["b.csv"]


def test_overlay_replaces_one_folder_and_links_the_rest(tmp_path: Path) -> None:
    src = tmp_path / "results"
    (src / "production" / "fi" / "test").mkdir(parents=True)
    (src / "production" / "fi" / "dev").mkdir()
    (src / "production" / "bg").mkdir()
    (src / "testbed-b").mkdir()
    (src / "production" / "fi" / "test" / "x.csv").write_text("committed")
    fresh = tmp_path / "fresh"
    fresh.mkdir()
    (fresh / "x.csv").write_text("re-run")
    dst = tmp_path / "overlay"
    _overlay(src, dst, Path("production/fi/test"), fresh)
    assert (dst / "production" / "fi" / "test" / "x.csv").read_text() == "re-run"
    assert (dst / "testbed-b").resolve() == (src / "testbed-b").resolve()
    assert (dst / "production" / "bg").is_symlink() and (
        dst / "production" / "fi" / "dev"
    ).is_symlink()
    assert not (dst / "production").is_symlink()  # only folders on the way are real


def test_every_committed_rerun_record_covers_the_current_manuscript() -> None:
    """Each re-run record in results/reverify/ says how many of the manuscript's macros and tables
    it regenerated and compared. A record written before macros or tables were added understates
    what was checked: the review passes added 278 macros and 3 tables after the records were first
    written, and only re-running them showed it (finding N48). When this fails, re-run the records
    (``python -m experiments.reverify.rerun <name>``; results/reverify/env-newest/README.md)."""
    repo = Path(__file__).resolve().parents[1]
    gen = repo / "paper" / "generated"
    lines = (gen / "numbers_v2.tex").read_text().splitlines()
    macros = sum(1 for s in lines if s.startswith("\\newcommand{\\"))
    tables = len(list(gen.glob("v2_*.tex")))
    records = sorted((repo / "results" / "reverify").rglob("rerun_*.json"))
    assert len(records) == 10  # five sources (P4 added), authoring and newest libraries
    for r in records:
        rep = json.loads(r.read_text())["reported"]
        where = r.relative_to(repo)
        assert (rep["macros_compared"], rep["tables_compared"]) == (macros, tables), where
        assert rep["reported_numbers_reproduced"], where
