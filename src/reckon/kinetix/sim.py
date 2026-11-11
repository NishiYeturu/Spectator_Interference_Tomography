"""Kinetix levels and the released real-time-chunking policies, wired to the executor.

Needs the upstream repository (MIT) and its released checkpoints:

- ``RECKON_RTC_DIR``: a checkout of Physical-Intelligence/real-time-chunking-kinetix
  (with its Kinetix submodule), pinned in ``environments/kinetix/PINS.md``;
- ``RECKON_RTC_POLICIES``: a directory holding ``worlds_l_<level>.pkl`` from
  ``gs://rtc-assets/bc/<step>/policies/``.
"""

from __future__ import annotations

import os
import pickle
import sys
from pathlib import Path
from typing import Any

import numpy as np

LEVELS = (
    "grasp_easy", "catapult", "cartpole_thrust", "hard_lunar_lander", "mjc_half_cheetah", "mjc_swimmer",
    "mjc_walker", "h17_unicycle", "chain_lander", "catcher_v3", "trampoline", "car_launch",
)  # fmt: skip
NUM_FLOW_STEPS = 5  # upstream evaluation default
BLOCK = 32  # control steps simulated per compiled block
INFO_KEYS = ("returned_episode_solved", "returned_episode_lengths", "returned_episode_returns")


class _ArraysOnly(pickle.Unpickler):
    """The checkpoints hold only NumPy and JAX arrays; refuse anything else."""

    _OK = frozenset({
        ("jax._src.array", "_reconstruct_array"),
        ("numpy.core.multiarray", "_reconstruct"),
        ("numpy._core.multiarray", "_reconstruct"),
        ("numpy", "ndarray"),
        ("numpy", "dtype"),
    })  # fmt: skip

    def find_class(self, module: str, name: str) -> Any:
        if (module, name) not in self._OK:
            raise pickle.UnpicklingError(f"refusing to load {module}.{name}")
        return super().find_class(module, name)


def load_state_dict(path: str | Path) -> Any:
    with open(path, "rb") as f:
        return _ArraysOnly(f).load()


def make(level: str, batch: int, log_features: bool = False):
    """Return ``run(settings, seed) -> (logs, final_tau)`` for one level, compiled once."""
    import flax.nnx as nnx
    import jax

    rtc = Path(os.environ["RECKON_RTC_DIR"]).resolve()
    sys.path.insert(0, str(rtc / "src"))
    import kinetix.environment.env as kenv
    import kinetix.environment.env_state as kenv_state
    import kinetix.environment.wrappers as wrappers
    import model as _model  # upstream
    import train_expert  # upstream

    from reckon.kinetix.executor import rollout

    static = kenv_state.StaticEnvParams(**train_expert.LARGE_ENV_PARAMS, frame_skip=train_expert.FRAME_SKIP)
    env_params = kenv_state.EnvParams()
    levels = train_expert.load_levels([str(rtc / "worlds" / "l" / f"{level}.json")], static, env_params)
    lvl = jax.tree.map(lambda x: x[0], levels)
    static = static.replace(screen_dim=train_expert.SCREEN_DIM)
    env = kenv.make_kinetix_env_from_name("Kinetix-Symbolic-Continuous-v1", static_env_params=static)
    # the same wrapper stack as upstream's evaluation
    env = train_expert.BatchEnvWrapper(
        wrappers.LogWrapper(wrappers.AutoReplayWrapper(train_expert.NoisyActionWrapper(env))), batch
    )
    state_dict = load_state_dict(Path(os.environ["RECKON_RTC_POLICIES"]) / f"worlds_l_{level}.pkl")
    obs_dim = jax.eval_shape(env.reset_to_level, jax.random.key(0), lvl, env_params)[0].shape[-1]
    action_dim = env.action_space(env_params).shape[0]
    num_steps = int(env_params.max_timesteps)

    def build():
        policy = _model.FlowPolicy(
            obs_dim=obs_dim, action_dim=action_dim, config=_model.ModelConfig(), rngs=nnx.Rngs(0)
        )
        graphdef, state = nnx.split(policy)
        state.replace_by_pure_dict(state_dict)
        policy = nnx.merge(graphdef, state)

        def env_step(key, state, action):
            obs, state, _reward, done, info = env.step(key, state, action, env_params)
            return obs, state, done, {k: info[k] for k in INFO_KEYS}

        return (lambda key, obs: policy.action(key, obs, NUM_FLOW_STEPS)), env_step

    def first_block(p, rng):
        policy_fn, env_step = build()
        rng, key = jax.random.split(rng)
        obs0, env_state0 = env.reset_to_level(key, lvl, env_params)
        return rollout(policy_fn, env_step, rng, obs0, env_state0, p, BLOCK, INFO_KEYS, log_features,
                       return_carry=True)  # fmt: skip

    def next_block(p, carry):
        policy_fn, env_step = build()
        return rollout(policy_fn, env_step, None, None, None, p, BLOCK, INFO_KEYS, log_features,
                       carry=carry, return_carry=True)  # fmt: skip

    first_jit, next_jit = jax.jit(first_block), jax.jit(next_block)

    def call(p, seed: int):
        """Simulate in blocks and stop once every environment has finished its first episode
        (only the first episode is reported, as upstream does) or the time limit is reached."""
        logs, carry = first_jit(p, jax.random.key(seed))
        parts = [{k: np.asarray(v) for k, v in logs.items()}]
        finished = parts[0]["done"].any(axis=0)
        for _ in range(num_steps // BLOCK - 1):
            if finished.all():
                break
            logs, carry = next_jit(p, carry)
            parts.append({k: np.asarray(v) for k, v in logs.items()})
            finished |= parts[-1]["done"].any(axis=0)
        return {k: np.concatenate([q[k] for q in parts]) for k in parts[0]}, float(carry["tau"])

    return call


def summarize(logs: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    """Per-episode outcomes for the first episode of every environment (as upstream reports)."""
    done = logs["done"]
    t_len, b = done.shape
    has_done = done.any(axis=0)
    first = np.where(has_done, done.argmax(axis=0), t_len - 1)
    cols = np.arange(b)
    live = np.arange(t_len)[:, None] <= first[None, :]
    en = logs["eligible"] & logs["normal"] & live
    steps = first + 1
    return {
        "solved": np.where(has_done, logs["returned_episode_solved"][first, cols], 0.0).astype(np.float32),
        "steps": steps.astype(np.int32),
        "requests": (logs["request"] & live).sum(axis=0).astype(np.int32),
        "forced": (logs["forced"] & live).sum(axis=0).astype(np.int32),
        "eligible_normal": en.sum(axis=0).astype(np.int32),
        "false_triggers": (logs["alarm"] & en).sum(axis=0).astype(np.int32),
        "eligible": (logs["eligible"] & live).sum(axis=0).astype(np.int32),
        "stale_steps": (~logs["normal"] & live).sum(axis=0).astype(np.int32),
        "starved": (logs["starved"] & live).sum(axis=0).astype(np.int32),
    }
