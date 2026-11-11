"""The learned-score fit used by the 3-D study is the same code as the Kinetix one."""

from pathlib import Path


def _body(text: str) -> str:
    start = text.index("def fit_staleness_score")
    rest = text[start:]
    stop = [i for i in (rest.find("\n\n\ndef ", 10),) if i > 0]
    return rest[: stop[0]] if stop else rest


def test_fit_staleness_score_is_an_exact_copy() -> None:
    root = Path(__file__).resolve().parents[1]
    a = _body((root / "experiments/kinetix/campaign.py").read_text()).strip()
    b = _body((root / "src/reckon/staleness.py").read_text()).strip()
    assert a == b
