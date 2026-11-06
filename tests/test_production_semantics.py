"""Known-answer checks of the measurement conventions behind post-hoc sensitivity analyses
(audit F11 and finding N17)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from experiments.production import ghcp


def test_reading_the_timestamp_as_the_call_start_moves_observation_to_the_call_end() -> None:
    t0 = ghcp.T_FIRST + 100.0
    calls = pd.DataFrame(
        {
            "t_obs": [t0, t0, t0, t0, ghcp.T_END - 1.0],
            "latency_s": [2.5, 0.0, np.nan, -1.0, 5.0],
            "model": ["m"] * 5,
        }
    )
    out = ghcp.as_call_start(calls)
    # a positive duration moves the call to timestamp + duration; others keep their timestamp
    assert out["t_obs"].tolist() == [t0 + 2.5, t0, t0, t0]
    # a call pushed past the end of the trace's period is dropped, as at load time
    assert len(out) == 4
    # the input is not modified
    assert calls["t_obs"].iloc[0] == t0
