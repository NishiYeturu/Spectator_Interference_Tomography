"""Per-step asynchronous executor in NumPy, for simulators that are not written in JAX.

Same state machine, settings and logs as :mod:`reckon.kinetix.executor`; read that module's
docstring for the timeline. ``tests/test_executor_np_parity.py`` checks that both give the same
logs on a deterministic toy problem. Differences, all forced by the simulator:

- An environment stops at the end of its first episode (success or time limit) and is not
  stepped again; its later log entries are zeros. Analyses only use steps up to the first
  ``done`` (``live_mask``), so this changes no result and saves compute.
- Random numbers come from a NumPy generator. Three uniform draws per step and environment, in a
  fixed order (delay, random rule, audit), so arms run with the same seed share them.
- ``policy(obs, active) -> [B, H, A]`` receives the simulator's observation and the mask of
  environments still running. It may ignore the executing chunk (the released ACT policies do).
- ``env`` has ``reset(seed) -> (obs, feat)`` and ``step(action, active) -> (obs, feat, done)``.
  ``feat`` ``[B, F]`` is the vector the drift and learned scores use.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Protocol

import numpy as np

DEFAULTS: dict[str, float] = {
    "w_fixed": 0.0, "horizon": 1.0, "w_trig": 0.0, "w_rand": 0.0, "p_rand": 0.0, "w_oracle": 0.0,
    "min_prefix": 1.0, "use_age": 0.0, "use_learned": 0.0, "w_age": 0.0, "bias": 0.0,
    "tau": np.inf, "eps": np.inf, "label_window": 2.0, "alpha": 0.1, "eta": 0.0,
    "cal_full": 0.0, "cal_ipw": 0.0, "cal_naive": 0.0, "cal_all": 0.0, "audit": 0.0,
    "d_lo": 0.0, "d_hi": 0.0, "p_enter": 0.0, "p_exit": 1.0,
}  # fmt: skip

LOG_KEYS = ("done", "request", "forced", "eligible", "normal", "alarm", "starved", "label", "score", "age", "tau")

F32 = np.float32


class VecEnv(Protocol):
    num_envs: int

    def reset(self, seed: int) -> tuple[Any, np.ndarray]: ...

    def step(self, action: np.ndarray, active: np.ndarray) -> tuple[Any, np.ndarray, np.ndarray]: ...


def settings(**overrides: Any) -> dict[str, Any]:
    """The settings with ``overrides`` applied (same names as the JAX executor)."""
    w_drift = overrides.pop("w_drift", None)
    unknown = set(overrides) - set(DEFAULTS)
    if unknown:
        raise KeyError(f"unknown settings: {sorted(unknown)}")
    out: dict[str, Any] = {k: F32(overrides.get(k, v)) for k, v in DEFAULTS.items()}
    out["w_drift"] = np.zeros(1, F32) if w_drift is None else np.asarray(w_drift, F32)
    return out


def _shift_left(chunk: np.ndarray, by: np.ndarray) -> np.ndarray:
    h = chunk.shape[1]
    idx = np.arange(h)[None, :] + by[:, None]
    taken = np.take_along_axis(chunk, np.clip(idx, 0, h - 1)[:, :, None], axis=1)
    return np.where((idx < h)[:, :, None], taken, F32(0.0)).astype(F32)


def rollout(
    policy: Callable[[Any, np.ndarray], np.ndarray],
    env: VecEnv,
    p: dict[str, Any],
    num_steps: int,
    seed: int,
    log_features: bool = False,
) -> tuple[dict[str, np.ndarray], float]:
    """Run until every environment has finished its first episode or ``num_steps`` steps.

    Returns per-step logs (``[T, B]``; ``tau`` is ``[T]``) and the final threshold.
    """
    rng = np.random.default_rng(seed)
    b = env.num_envs
    obs, feat = env.reset(seed)
    active = np.ones(b, bool)
    chunk = np.asarray(policy(obs, active), F32)
    h, a = chunk.shape[1], chunk.shape[2]
    zi = np.zeros(b, np.int32)
    c: dict[str, Any] = {
        "chunk": chunk, "left": zi + h, "obs_ref": feat.astype(F32), "age": zi.copy(), "since_req": zi + h,
        "pending": np.zeros(b, bool), "countdown": zi.copy(), "p_chunk": chunk.copy(), "p_obs": feat.astype(F32),
        "p_delay": zi.copy(), "p_gain": np.zeros(b, F32), "burst": np.zeros(b, bool),
        "last_action": np.zeros((b, a), F32), "tau": F32(p["tau"]),
    }  # fmt: skip
    logs: dict[str, list] = {k: [] for k in LOG_KEYS}
    if log_features:
        logs["absdiff"] = []

    def arrive() -> None:
        now = c["pending"] & (c["countdown"] <= 0)
        if not now.any():
            return
        c["chunk"] = np.where(now[:, None, None], _shift_left(c["p_chunk"], c["p_delay"]), c["chunk"])
        c["left"] = np.where(now, h - c["p_delay"], c["left"])
        c["obs_ref"] = np.where(now[:, None], c["p_obs"], c["obs_ref"])
        c["age"] = np.where(now, c["p_delay"], c["age"])
        c["pending"] = c["pending"] & ~now
        c["tau"] = F32(c["tau"] + p["eta"] * np.sum(np.where(now, c["p_gain"], F32(0.0)), dtype=F32))

    for _ in range(num_steps):
        if not active.any():
            break
        u_del, u_rand, u_aud = rng.random((3, b), dtype=np.float32)
        arrive()
        burst = np.where(c["burst"], u_del >= p["p_exit"], u_del < p["p_enter"])
        d_now = np.where(burst, p["d_hi"], p["d_lo"]).astype(np.int32)
        fresh = np.asarray(policy(obs, active), F32)

        idx = np.arange(h)[None, :]
        m = (idx >= d_now[:, None]) & (idx < d_now[:, None] + p["label_window"]) & (idx < c["left"][:, None])
        dist = np.sqrt(np.mean((c["chunk"] - fresh) ** 2, axis=-1))
        cnt = m.sum(axis=1)
        label = np.where(cnt > 0, (dist * m).sum(axis=1) / np.maximum(cnt, 1), np.inf).astype(F32)
        normal = label < p["eps"]

        absdiff = np.abs(feat - c["obs_ref"]).astype(F32)
        drift = np.sqrt(np.mean(absdiff**2, axis=-1))
        age_f = c["age"].astype(F32)
        learned = (absdiff * p["w_drift"]).sum(axis=-1) + p["w_age"] * age_f + p["bias"]
        score = np.where(p["use_learned"] > 0, learned, np.where(p["use_age"] > 0, age_f, drift)).astype(F32)
        tau = c["tau"]
        alarm = score > tau

        eligible = (~c["pending"]) & (c["since_req"] >= p["min_prefix"])
        forced = (~c["pending"]) & (c["left"] <= d_now)
        audit = u_aud < p["audit"]
        rule = (
            ((p["w_fixed"] > 0) & (c["since_req"] >= p["horizon"]))
            | ((p["w_trig"] > 0) & alarm)
            | ((p["w_rand"] > 0) & (u_rand < p["p_rand"]))
            | ((p["w_oracle"] > 0) & ~normal)
        )
        request = ((eligible & (rule | audit)) | forced) & active

        en = eligible & (normal | (p["cal_all"] > 0)) & active
        al = alarm.astype(F32)
        gain_full = np.where(en, al - p["alpha"], F32(0.0))
        w_audit = F32(1.0 / max(float(p["audit"]), 1e-9)) if p["audit"] > 0 else F32(0.0)
        gain_ipw = np.where(en, al * (1 - p["alpha"]) - (1 - al) * audit * w_audit * p["alpha"], F32(0.0))
        gain_naive = np.where(en & request, al - p["alpha"], F32(0.0))
        gain_req = (p["cal_ipw"] * gain_ipw + p["cal_naive"] * gain_naive).astype(F32)
        tau = F32(tau + p["eta"] * p["cal_full"] * np.sum(gain_full, dtype=F32))

        c["tau"] = tau
        c["p_chunk"] = np.where(request[:, None, None], fresh, c["p_chunk"])
        c["p_obs"] = np.where(request[:, None], feat, c["p_obs"]).astype(F32)
        c["p_delay"] = np.where(request, d_now, c["p_delay"])
        c["p_gain"] = np.where(request, gain_req, c["p_gain"])
        c["countdown"] = np.where(request, d_now, c["countdown"])
        c["pending"] = c["pending"] | request
        c["since_req"] = np.where(request, 0, c["since_req"])
        arrive()

        starved = c["left"] <= 0
        action = np.where(starved[:, None], c["last_action"], c["chunk"][:, 0]).astype(F32)
        obs, feat_next, done = env.step(action, active)
        done = done & active

        rec = {
            "done": done, "request": request, "forced": forced & ~(eligible & (rule | audit)) & active,
            "eligible": eligible & active, "normal": normal, "alarm": alarm & active, "starved": starved & active,
            "label": label, "score": score, "age": c["age"].copy(), "tau": tau,
        }  # fmt: skip
        for k in LOG_KEYS:
            logs[k].append(rec[k])
        if log_features:
            logs["absdiff"].append(absdiff.astype(np.float16))

        c.update(
            last_action=action, burst=burst,
            chunk=np.concatenate([c["chunk"][:, 1:], np.zeros((b, 1, a), F32)], axis=1),
            left=np.maximum(c["left"] - 1, 0), age=c["age"] + 1, since_req=c["since_req"] + 1,
            countdown=np.where(c["pending"], c["countdown"] - 1, c["countdown"]),
        )  # fmt: skip
        feat = feat_next
        active = active & ~done
    out = {k: np.stack(v) for k, v in logs.items()}
    return out, float(c["tau"])


def summarize(logs: dict[str, np.ndarray], solved: np.ndarray) -> dict[str, np.ndarray]:
    """Per-episode outcomes, same keys as :func:`reckon.kinetix.sim.summarize`.

    ``solved[b]`` is whether environment ``b``'s first episode succeeded."""
    done = logs["done"]
    t_len, _ = done.shape
    has_done = done.any(axis=0)
    first = np.where(has_done, done.argmax(axis=0), t_len - 1)
    live = np.arange(t_len)[:, None] <= first[None, :]
    en = logs["eligible"] & logs["normal"] & live
    return {
        "solved": solved.astype(np.float32),
        "steps": (first + 1).astype(np.int32),
        "requests": (logs["request"] & live).sum(axis=0).astype(np.int32),
        "forced": (logs["forced"] & live).sum(axis=0).astype(np.int32),
        "eligible_normal": en.sum(axis=0).astype(np.int32),
        "false_triggers": (logs["alarm"] & en).sum(axis=0).astype(np.int32),
        "eligible": (logs["eligible"] & live).sum(axis=0).astype(np.int32),
        "stale_steps": (~logs["normal"] & live).sum(axis=0).astype(np.int32),
        "starved": (logs["starved"] & live).sum(axis=0).astype(np.int32),
    }
