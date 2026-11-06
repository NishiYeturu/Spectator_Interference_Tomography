import sit


def test_version_is_pep440_like() -> None:
    parts = sit.__version__.split(".")
    assert parts[0] == "0"
    assert parts[1] == "1"


def test_the_floors_file_pins_exactly_the_declared_floors() -> None:
    """requirements-floors.txt (CI job dependency-floors) must pin the oldest versions
    pyproject.toml declares, so the versions CI tests are the ones users are promised. (Python
    3.10 has no tomllib, and this test runs there, so the file is read with patterns.)"""
    import re
    from pathlib import Path

    from packaging.version import Version

    root = Path(__file__).resolve().parents[1]
    text = (root / "pyproject.toml").read_text()
    declared: dict[str, str] = {}
    for section in ("dependencies", "eval", "testbed", "dev"):
        block = re.search(rf"(?ms)^{section} = \[(.*?)^\]", text)
        assert block, section
        for name, floor in re.findall(r'"([A-Za-z0-9_.-]+)>=([0-9][0-9.]*)"', block.group(1)):
            declared[name.lower()] = floor
    declared.pop("pre-commit")  # a developer tool the tests do not use
    lines = (root / "requirements-floors.txt").read_text().splitlines()
    pins = dict(s.split("==") for s in lines if s.strip() and not s.startswith("#"))
    assert set(pins) == set(declared)
    for name, floor in declared.items():
        assert Version(pins[name]) == Version(floor), (name, pins[name], floor)


def test_public_api_is_importable_from_the_top_level() -> None:
    for name in sit.__all__:
        assert getattr(sit, name) is not None, name
    assert {"Detector", "SITForecast", "DelayedQuantileTracker", "StreamingWindower"} <= set(
        sit.__all__
    )
