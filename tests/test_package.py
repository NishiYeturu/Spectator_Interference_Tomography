import sit


def test_version_is_pep440_like() -> None:
    parts = sit.__version__.split(".")
    assert parts[0] == "0"
    assert parts[1] == "1"
