"""The NumPy executor (used for the 3-D ALOHA study) against the JAX executor (Kinetix).

On a deterministic toy problem (no random rule, no audits, no burst) both must produce the same
requests, labels, scores, thresholds and actions for every arm that does not draw random numbers.
"""

from __future__ import annotations

import jax
import jax.numpy as jnp
import numpy as np
import pytest

from reckon import executor_np as xn
from reckon.kinetix import executor as xj

H, B, A, T = 8, 4, 2, 60
PHASE = np.linspace(0.3, 1.7, B, dtype=np.float32)


def _chunk(obs):  # [B, A] -> [B, H, A], smooth in obs so the label varies
    i = np.arange(1, H + 1, dtype=np.float32)[None, :, None]
    return np.sin(obs[:, None, :] * 0.7 + 0.1 * i) * 0.5


def _jax_policy(key, obs, prev, start, end):
    i = jnp.arange(1, H + 1, dtype=jnp.float32)[None, :, None]
    return jnp.sin(obs[:, None, :] * 0.7 + 0.1 * i) * 0.5


def _jax_env(key, state, action):
    t, obs = state
    nxt = 0.9 * obs + 0.4 * action + 0.15 * jnp.sin(0.2 * t[:, None] * jnp.asarray(PHASE)[:, None])
    return nxt, (t + 1, nxt), jnp.zeros(B, bool), {"action": action[:, 0]}


class _NpEnv:
    num_envs = B

    def reset(self, seed):
        self.t = np.zeros(B, np.float32)
        self.obs = np.zeros((B, A), np.float32)
        return self.obs, self.obs

    def step(self, action, active):
        self.actions.append(action[:, 0].copy())
        self.obs = (0.9 * self.obs + 0.4 * action + 0.15 * np.sin(0.2 * self.t[:, None] * PHASE[:, None])).astype(np.float32)
        self.t = self.t + 1
        return self.obs, self.obs, np.zeros(B, bool)


ARMS = {
    "fixed": dict(w_fixed=1, horizon=3, d_lo=1),
    "drift": dict(w_trig=1, tau=0.05, d_lo=1),
    "oracle": dict(w_oracle=1, eps=0.02, d_lo=2),
    "trackfull": dict(w_trig=1, tau=0.05, eps=0.02, alpha=0.2, eta=0.01, cal_full=1, d_lo=1),
    "tracknaive": dict(w_trig=1, tau=0.05, eps=0.02, alpha=0.2, eta=0.01, cal_naive=1, d_lo=1),
    "rate": dict(w_trig=1, tau=0.05, alpha=0.3, eta=0.01, cal_full=1, cal_all=1, d_lo=1),
    "learned": dict(w_trig=1, use_learned=1, w_drift=[2.0, -1.0], w_age=0.3, bias=-1.0, tau=0.2, d_lo=1),
    "forced_only": dict(d_lo=3),
}


@pytest.mark.parametrize("arm", sorted(ARMS))
def test_numpy_executor_matches_jax(arm: str) -> None:
    kw = ARMS[arm]
    lj, tj = xj.rollout(
        _jax_policy, _jax_env, jax.random.key(0), jnp.zeros((B, A)), (jnp.zeros(B), jnp.zeros((B, A))),
        xj.settings(**{k: v for k, v in kw.items()}), T, ("action",),
    )  # fmt: skip
    lj = {k: np.asarray(v) for k, v in lj.items()}
    env = _NpEnv()
    env.actions = []
    ln, tn = xn.rollout(lambda obs, active: _chunk(obs), env, xn.settings(**dict(kw)), T, seed=0)
    for k in ("request", "forced", "eligible", "normal", "alarm", "starved", "age"):
        assert np.array_equal(lj[k], ln[k]), k
    for k in ("label", "score", "tau"):
        fin = np.isfinite(lj[k])
        assert np.array_equal(fin, np.isfinite(ln[k])), k
        assert np.allclose(lj[k][fin], ln[k][fin], atol=1e-5), k
    assert np.allclose(lj["action"], np.stack(env.actions), atol=1e-5)
    assert (tj == tn) or abs(float(tj) - tn) < 1e-4
    assert ln["request"].any()
