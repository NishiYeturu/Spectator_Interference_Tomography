"""The re-run comparison separates byte identity, equal content, floating-point noise and real
differences, and never calls a changed decision or count 'close' (experiments/reverify/rerun.py)."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from experiments.reverify.rerun import RTOL, _compare_file, compare_tree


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
    assert set(r["columns"]) == {"x"} and r["columns"]["x"]["cells"] == 0  # within tolerance


def test_float_beyond_tolerance_is_different(tmp_path: Path) -> None:
    a = _csv(tmp_path / "a.csv", x=[1.0, 2.0])
    b = _csv(tmp_path / "b.csv", x=[1.0, 2.0 * (1 + 100 * RTOL)])
    r = _compare_file(a, b)
    assert r["status"] == "different" and r["columns"]["x"]["cells"] == 1


def test_a_changed_count_or_decision_is_never_close(tmp_path: Path) -> None:
    a = _csv(tmp_path / "a.csv", alarms=[3, 4], early=[True, False], x=[0.5, 0.5])
    b = _csv(tmp_path / "b.csv", alarms=[3, 5], early=[True, False], x=[0.5, 0.5])
    assert _compare_file(a, b)["status"] == "different"
    c = _csv(tmp_path / "c.csv", alarms=[3, 4], early=[True, True], x=[0.5, 0.5])
    r = _compare_file(a, c)
    assert r["status"] == "different" and set(r["columns"]) == {"early"}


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
    assert r["status"] == "different" and r["keys"] == ["n"]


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
