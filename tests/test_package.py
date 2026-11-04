import sit


def test_version_is_pep440_like() -> None:
    parts = sit.__version__.split(".")
    assert parts[0] == "0"
    assert parts[1] == "1"


def test_public_api_is_importable_from_the_top_level() -> None:
    for name in sit.__all__:
        assert getattr(sit, name) is not None, name
    assert {"Detector", "SITForecast", "DelayedQuantileTracker", "StreamingWindower"} <= set(
        sit.__all__
    )
