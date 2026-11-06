"""A paired comparison must never count a missing episode as a detection (statistics audit of the
remediation: ``astype(bool)`` turns the NaN of a missing cell into True)."""

from __future__ import annotations

import pandas as pd
import pytest

from experiments.production import analyze as an
from experiments.stats import cluster_bootstrap_recall_diff, complete_pivot, paired_comparisons


def _episodes(drop_level_episode: bool) -> pd.DataFrame:
    rows = []
    for method, early in (
        ("sit-forecast", [True, False, False]),
        ("sit-level", [True, False, True]),
    ):
        for onset, e in zip((10, 20, 30), early, strict=True):
            rows.append({"dataset": "d", "method": method, "rule": "track", "alpha": 0.05,
                         "seed": 0, "run_id": "r1", "onset": onset, "eligible": True,
                         "early": e, "lead_s": 15.0 if e else 0.0})  # fmt: skip
    ep = pd.DataFrame(rows)
    if drop_level_episode:  # SIT-level's row for the episode at onset 20 is lost upstream
        ep = ep[~((ep["method"] == "sit-level") & (ep["onset"] == 20))]
    return ep


def test_complete_tables_give_the_known_answer() -> None:
    eq = an.equivalence(_episodes(False))
    assert (eq["n"], eq["only_forecast"], eq["only_level"], eq["both"]) == (3, 0, 1, 1)


@pytest.mark.parametrize(
    "call",
    [
        lambda ep: an.equivalence(ep),
        lambda ep: paired_comparisons(ep, "sit-forecast", ["sit-level"]),
        lambda ep: cluster_bootstrap_recall_diff(ep, "sit-forecast", "sit-level", n_boot=10),
    ],
)
def test_a_missing_episode_is_refused_not_counted_as_detected(call) -> None:  # type: ignore[no-untyped-def]
    # Without the guard, the lost row became a detection by SIT-level ("only level" 1 -> 2).
    with pytest.raises(ValueError, match="missing"):
        call(_episodes(True))


def test_complete_pivot_names_the_method_with_the_gap() -> None:
    piv = pd.DataFrame({"a": [True, None], "b": [True, False]})
    with pytest.raises(ValueError, match=r"\['a'\]"):
        complete_pivot(piv, ["a", "b"])
