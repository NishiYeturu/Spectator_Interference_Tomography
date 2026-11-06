"""The z-score baseline (remediation finding N16): the registered one degenerates after runs of
undetermined windows, the library default does not, and the registry keeps the registered one so
that registered results reproduce."""

from __future__ import annotations

import pickle

import numpy as np

from sit.baselines import ZScore
from sit.windows import windows_from_requests

SLO, N_MIN = 2.0, 20


def _series() -> list:
    """Six determined windows near 1 s, three undetermined ones (two requests each), then a
    determined window 5% slower."""
    rng = np.random.default_rng(0)
    t, lat = [], []
    for k in range(10):
        n = 2 if k in (6, 7, 8) else 40
        level = 1.05 if k == 9 else 1.0
        t.extend(k + rng.uniform(0.0, 0.99, n))
        lat.extend(level * rng.uniform(0.9, 1.1, n) * (1 + 0.002 * k))
    return list(windows_from_requests(np.array(t), np.array(lat), 1.0, t0=0.0).summaries())


def _scores(model: ZScore) -> list[float]:
    stream = model.stream()
    return [stream.update(w) for w in _series()]


def test_the_registered_z_score_explodes_after_three_undetermined_windows() -> None:
    reg = ZScore(SLO, horizon=4, n_min=N_MIN, window=4, history="all", sd_floor=1e-6)
    s = _scores(reg)
    # windows 6-8 repeat the last level; window 9's 5% rise is then divided by the 1e-6 floor
    assert abs(s[9]) > 1e3


def test_the_default_z_score_ignores_undetermined_windows_and_stays_bounded() -> None:
    cor = ZScore(SLO, horizon=4, n_min=N_MIN, window=4)
    assert (cor.history, cor.sd_floor) == ("determined", 0.01)
    s = _scores(cor)
    assert s[6] == s[7] == s[8] == s[5]  # no new observation: the last z is repeated
    assert np.isfinite(s[9]) and abs(s[9]) < 20


def test_the_registry_pins_the_registered_behaviour() -> None:
    from experiments.registry import BY_NAME

    m = BY_NAME["zscore"]
    model = m.build(m.grid[0], SLO, 4, N_MIN)
    assert (model.history, model.sd_floor) == ("all", 1e-6)


def test_a_z_score_pickled_before_the_fields_existed_keeps_the_registered_behaviour() -> None:
    old = ZScore(SLO, horizon=4, n_min=N_MIN, window=4)
    state = dict(old.__dict__)
    del state["history"], state["sd_floor"]
    restored = ZScore.__new__(ZScore)
    restored.__setstate__(state)
    assert (restored.history, restored.sd_floor) == ("all", 1e-6)
    again = pickle.loads(pickle.dumps(old))
    assert (again.history, again.sd_floor) == ("determined", 0.01)
