"""The efficiency analysis: stand-alone SNRs and what the spread adds to the level (H2)."""

import numpy as np
import pytest
from scipy import stats

from experiments.theory import MODELS, asymptotic, joint_gain


def test_normal_values_by_hand() -> None:
    # z_.95 f(z_.95) / sqrt(.95 * .05) for the standard normal, and the joint gain computed by
    # hand from the Bahadur covariances (docs/REVIEW_2.md, finding 1.1).
    level, spread = asymptotic(stats.norm())
    z, f = stats.norm.ppf(0.95), stats.norm.pdf(stats.norm.ppf(0.95))
    assert level == pytest.approx(z * f / np.sqrt(0.95 * 0.05))
    assert level > spread
    gain, corr, sign = joint_gain(stats.norm())
    assert gain == pytest.approx(0.0124, abs=5e-4)
    assert 0 < corr < 1 and sign == 1.0


@pytest.mark.parametrize("name,dist", [(m[0], m[1]) for m in MODELS])
def test_adding_the_spread_gains_little(name: str, dist: stats.rv_continuous) -> None:
    gain, corr, _ = joint_gain(dist)
    # Adding a variable cannot lower the best linear SNR; for p90-p75 it adds only a few percent.
    assert -1e-12 <= gain < 0.10, (name, gain)
    assert -1 < corr < 1
    gain50, _, _ = joint_gain(dist, p_lo=0.50)
    assert gain50 >= -1e-12, (name, gain50)

