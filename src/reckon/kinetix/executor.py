"""Per-step asynchronous executor for an action-chunking policy (JAX).

The released real-time-chunking evaluation fixes the execution horizon for a whole run. A refresh
trigger needs a decision at every control step, so this module runs one state machine per
environment inside ``jax.lax.scan``.

Timeline for one environment (control step ``t``, delay ``d`` steps, chunk length ``H``):

- A request issued at step ``t`` is computed from the observation at ``t``. Its chunk arrives at
  step ``t + d``. Entry ``i`` of that chunk is the action for step ``t + i``, so on arrival the
  first ``d`` entries are already in the past and are dropped.
- Until it arrives, the previously received chunk keeps being executed.
- Only one request is in flight at a time.
- If no action is left (the chunk ran out before the next one arrived) the last action is held
  and the step is counted as *starved*.
- A request is *forced* when the actions left would not cover the delay (``left <= d``).

Every numeric setting is a traced value, so one compiled function serves every rule, threshold
and delay regime for a given environment and batch size.

One fresh chunk is sampled at every step. It serves two purposes: it is the chunk delivered if a
request is issued at that step, and it gives the staleness label ``D`` (the distance between the
actions about to be executed and what the policy would do now). A step is *normal* when
``D < eps``. Labels exist at every step only in simulation; the ``ipw`` and ``naive`` calibrators
use only the labels a deployed system would see (at steps where a request was issued).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import jax
import jax.numpy as jnp

Array = jax.Array

#: default values of every traced setting; a run overrides the ones it needs
DEFAULTS: dict[str, float] = {
    # request rule: any enabled term can issue a request at an eligible step
    "w_fixed": 0.0,  # 1 enables "request when `horizon` steps passed since the last request"
    "horizon": 1.0,
    "w_trig": 0.0,  # 1 enables "request when score > tau"
    "w_rand": 0.0,  # 1 enables "request with probability p_rand"
    "p_rand": 0.0,
    "w_oracle": 0.0,  # 1 enables "request when the step is not normal" (uses the label)
    "min_prefix": 1.0,  # steps after a request before the next one may be issued
    "use_age": 0.0,  # 1: score is the age of the executing chunk; 0: observation drift
    # threshold and calibration
    "tau": jnp.inf,
    "eps": jnp.inf,
    "label_window": 2.0,  # actions compared for the label
    "alpha": 0.1,
    "eta": 0.0,  # threshold step per label; 0 keeps tau fixed
    "cal_full": 0.0,  # 1: update from every eligible normal step (simulation only)
    "cal_ipw": 0.0,  # 1: update from request-time labels with audit refreshes, weighted
    "cal_naive": 0.0,  # 1: update from request-time labels, unweighted
    "audit": 0.0,  # probability of an audit request at an eligible step
    # delay: two-state Markov chain per environment (p_enter = 0 gives a fixed delay d_lo)
    "d_lo": 0.0,
    "d_hi": 0.0,
    "p_enter": 0.0,
    "p_exit": 1.0,
}

LOG_KEYS = (
    "done", "request", "forced", "eligible", "normal", "alarm", "starved", "label", "score", "age", "tau",
)  # fmt: skip


def settings(**overrides: float) -> dict[str, Array]:
    """The traced settings with ``overrides`` applied."""
    unknown = set(overrides) - set(DEFAULTS)
    if unknown:
        raise KeyError(f"unknown settings: {sorted(unknown)}")
    return {k: jnp.asarray(overrides.get(k, v), dtype=jnp.float32) for k, v in DEFAULTS.items()}


def _shift_left(chunk: Array, by: Array) -> Array:
    """Drop the first ``by[b]`` actions of each chunk and pad with zeros. chunk: [B, H, A]."""
    h = chunk.shape[1]
    idx = jnp.arange(h)[None, :] + by[:, None]
    taken = jnp.take_along_axis(chunk, jnp.clip(idx, 0, h - 1)[:, :, None], axis=1)
    return jnp.where((idx < h)[:, :, None], taken, 0.0)


def rollout(
    policy_fn: Callable[[Array, Array], Array],
    env_step: Callable[[Array, Any, Array], tuple[Array, Any, Array, dict[str, Array]]],
    rng: Array,
    obs0: Array,
    env_state0: Any,
    p: dict[str, Array],
    num_steps: int,
    info_keys: tuple[str, ...] = (),
) -> tuple[dict[str, Array], Array]:
    """Run ``num_steps`` control steps for a batch of environments.

    ``policy_fn(key, obs) -> [B, H, A]`` samples one chunk per environment.
    ``env_step(key, state, action) -> (obs, state, done, info)``.
    Returns per-step logs (each ``[T, B]``, ``tau`` is ``[T]``) and the final threshold.
    """
    b = obs0.shape[0]
    rng, key = jax.random.split(rng)
    chunk0 = policy_fn(key, obs0)
    h, a = chunk0.shape[1], chunk0.shape[2]
    zi = jnp.zeros(b, dtype=jnp.int32)
    carry0 = {
        "rng": rng, "obs": obs0, "env_state": env_state0,
        "chunk": chunk0, "left": zi + h, "obs_ref": obs0, "age": zi,
        "since_req": zi + h,  # so a fixed-horizon rule requests at the first step, as upstream does
        "pending": jnp.zeros(b, dtype=bool), "countdown": zi, "p_chunk": chunk0, "p_obs": obs0,
        "p_delay": zi, "p_gain": jnp.zeros(b), "burst": jnp.zeros(b, dtype=bool),
        "last_action": jnp.zeros((b, a)), "tau": p["tau"],
    }  # fmt: skip

    def arrive(c: dict[str, Any]) -> dict[str, Any]:
        now = c["pending"] & (c["countdown"] <= 0)
        c = dict(c)
        c["chunk"] = jnp.where(now[:, None, None], _shift_left(c["p_chunk"], c["p_delay"]), c["chunk"])
        c["left"] = jnp.where(now, h - c["p_delay"], c["left"])
        c["obs_ref"] = jnp.where(now[:, None], c["p_obs"], c["obs_ref"])
        c["age"] = jnp.where(now, c["p_delay"], c["age"])
        c["pending"] = c["pending"] & ~now
        # request-time labels become known when the requested chunk arrives
        c["tau"] = c["tau"] + p["eta"] * jnp.sum(jnp.where(now, c["p_gain"], 0.0))
        return c

    def step(c: dict[str, Any], _: None) -> tuple[dict[str, Any], dict[str, Array]]:
        rng, k_pol, k_rand, k_aud, k_env, k_del = jax.random.split(c["rng"], 6)
        obs = c["obs"]
        c = arrive(c)
        fresh = policy_fn(k_pol, obs)

        u = jax.random.uniform(k_del, (b,))
        burst = jnp.where(c["burst"], u >= p["p_exit"], u < p["p_enter"])
        d_now = jnp.where(burst, p["d_hi"], p["d_lo"]).astype(jnp.int32)

        # staleness label: what is about to be executed against what the policy would do now
        idx = jnp.arange(h)[None, :]
        m = (idx < p["label_window"]) & (idx < c["left"][:, None])
        dist = jnp.sqrt(jnp.mean((c["chunk"] - fresh) ** 2, axis=-1))
        label = jnp.sum(dist * m, axis=1) / jnp.maximum(jnp.sum(m, axis=1), 1)
        label = jnp.where(c["left"] > 0, label, jnp.inf)
        normal = label < p["eps"]

        drift = jnp.sqrt(jnp.mean((obs - c["obs_ref"]) ** 2, axis=-1))
        score = jnp.where(p["use_age"] > 0, c["age"].astype(jnp.float32), drift)
        tau = c["tau"]
        alarm = score > tau

        eligible = (~c["pending"]) & (c["since_req"] >= p["min_prefix"])
        forced = (~c["pending"]) & (c["left"] <= d_now)
        audit = jax.random.uniform(k_aud, (b,)) < p["audit"]
        rule = (
            ((p["w_fixed"] > 0) & (c["since_req"] >= p["horizon"]))
            | ((p["w_trig"] > 0) & alarm)
            | ((p["w_rand"] > 0) & (jax.random.uniform(k_rand, (b,)) < p["p_rand"]))
            | ((p["w_oracle"] > 0) & ~normal)
        )
        request = (eligible & (rule | audit)) | forced

        # calibrator feedback for this step, in units of (alarm - alpha) over eligible normal steps
        en = eligible & normal
        al = alarm.astype(jnp.float32)
        gain_full = jnp.where(en, al - p["alpha"], 0.0)
        # deployable: an alarm always issues a request, so its label is seen; a non-alarm step is
        # labelled only when audited, with known probability `audit`
        w_audit = jnp.where(p["audit"] > 0, 1.0 / jnp.maximum(p["audit"], 1e-9), 0.0)
        gain_ipw = jnp.where(en, al * (1 - p["alpha"]) - (1 - al) * audit * w_audit * p["alpha"], 0.0)
        gain_naive = jnp.where(en & request, al - p["alpha"], 0.0)
        gain_req = p["cal_ipw"] * gain_ipw + p["cal_naive"] * gain_naive
        tau = tau + p["eta"] * p["cal_full"] * jnp.sum(gain_full)

        c = dict(c)
        c["tau"] = tau
        c["p_chunk"] = jnp.where(request[:, None, None], fresh, c["p_chunk"])
        c["p_obs"] = jnp.where(request[:, None], obs, c["p_obs"])
        c["p_delay"] = jnp.where(request, d_now, c["p_delay"])
        c["p_gain"] = jnp.where(request, gain_req, c["p_gain"])
        c["countdown"] = jnp.where(request, d_now, c["countdown"])
        c["pending"] = c["pending"] | request
        c["since_req"] = jnp.where(request, 0, c["since_req"])
        c = arrive(c)  # a request with zero delay is delivered in the same step

        starved = c["left"] <= 0
        action = jnp.where(starved[:, None], c["last_action"], c["chunk"][:, 0])
        next_obs, env_state, done, info = env_step(k_env, c["env_state"], action)

        log = {
            "done": done, "request": request, "forced": forced & ~(eligible & (rule | audit)),
            "eligible": eligible, "normal": normal, "alarm": alarm, "starved": starved,
            "label": label, "score": score, "age": c["age"], "tau": tau,
        }  # fmt: skip
        for k in info_keys:
            log[k] = info[k]

        c.update(
            rng=rng, obs=next_obs, env_state=env_state, last_action=action, burst=burst,
            chunk=jnp.concatenate([c["chunk"][:, 1:], jnp.zeros((b, 1, a))], axis=1),
            left=jnp.maximum(c["left"] - 1, 0), age=c["age"] + 1, since_req=c["since_req"] + 1,
            countdown=jnp.where(c["pending"], c["countdown"] - 1, c["countdown"]),
        )  # fmt: skip
        return c, log

    final, logs = jax.lax.scan(step, carry0, None, length=num_steps)
    return logs, final["tau"]
