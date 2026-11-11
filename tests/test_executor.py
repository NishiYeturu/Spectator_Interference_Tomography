"""Executor semantics on a toy environment where every action reveals where it came from.

The toy policy returns chunk[i] = 1000 * t_obs + i, with t_obs the step of the observation it was
computed from. An action executed at step t must therefore satisfy t_obs + i == t.
"""

from __future__ import annotations

import jax
import jax.numpy as jnp
import numpy as np
import pytest

from reckon.kinetix.executor import rollout, settings

H, B, T = 8, 3, 40


def _policy(key, obs, prev, start, end):  # obs: [B, 1] holding the step index
    i = jnp.arange(H, dtype=jnp.float32)[None, :, None]
    return 1000.0 * obs[:, :, None] + i


def _env_step(key, state, action):
    t = state + 1
    return t[:, None].astype(jnp.float32), t, jnp.zeros(B, dtype=bool), {"action": action[:, 0]}


def _run(**kw):
    p = settings(**kw)
    obs0 = jnp.zeros((B, 1))
    logs, tau = rollout(_policy, _env_step, jax.random.key(0), obs0, jnp.zeros(B, jnp.int32), p, T, ("action",))
    return {k: np.asarray(v) for k, v in logs.items()}, float(tau)


def _decode(action):
    t_obs = np.round(action / 1000.0)
    return t_obs.astype(int), np.round(action - 1000.0 * t_obs).astype(int)


@pytest.mark.parametrize(("d", "s"), [(0, 1), (0, 8), (1, 1), (1, 4), (2, 2), (2, 6), (3, 5), (4, 4)])
def test_fixed_horizon_matches_the_upstream_schedule(d: int, s: int) -> None:
    logs, _ = _run(w_fixed=1, horizon=s, d_lo=d)
    t = np.arange(T)[:, None]
    t_obs, i = _decode(logs["action"])
    assert np.all(t_obs + i == t), "an executed action must be the one planned for this step"
    assert not logs["starved"].any()
    # a request every s steps, starting at step 0
    assert np.all(logs["request"] == (t % s == 0))
    # the action at step t comes from the newest request issued at or before t - d
    expect_obs = np.maximum(((t - d) // s) * s, 0)
    assert np.all(t_obs == expect_obs)
    assert np.all(logs["age"] == t - expect_obs)


def test_only_one_request_in_flight_and_forced_refresh_prevents_starvation() -> None:
    d = 3
    logs, _ = _run(d_lo=d)  # no rule at all: only forced requests
    assert not logs["starved"].any()
    req = logs["request"][:, 0]
    assert np.all(logs["forced"][:, 0] == req)
    # forced when the actions left equal the delay: the chunk is used to its end, H - d steps apart
    assert np.all(np.diff(np.flatnonzero(req)) == H - d)


def test_age_threshold_equals_a_fixed_horizon() -> None:
    d, s = 1, 3
    fixed, _ = _run(w_fixed=1, horizon=s, d_lo=d)
    # the chunk executing at a request step has age s + d - ... : request when age reaches s - 1 + d
    trig, _ = _run(w_trig=1, use_age=1, tau=s + d - 1.5, d_lo=d)
    assert np.array_equal(fixed["request"][s:], trig["request"][s:])


def test_bursty_delay_can_starve_and_is_counted() -> None:
    logs, _ = _run(w_fixed=1, horizon=6, d_lo=1, d_hi=7, p_enter=0.5, p_exit=0.5)
    t = np.arange(T)[:, None]
    t_obs, i = _decode(logs["action"])
    ok = ~logs["starved"]
    assert np.all((t_obs + i == t)[ok])
    assert logs["starved"].any()


def test_full_label_tracker_update_telescopes() -> None:
    """tau_end - tau_start == eta * sum(alarm - alpha) over eligible normal steps: the identity
    behind the long-run bound |rate - alpha| <= (range of tau) / (eta * K)."""
    alpha, eta = 0.2, 0.05
    logs, tau = _run(w_trig=1, tau=0.0, eps=np.inf, alpha=alpha, eta=eta, cal_full=1, d_lo=1)
    en = logs["eligible"] & logs["normal"]
    total = (logs["alarm"] & en).sum() - alpha * en.sum()
    assert tau == pytest.approx(eta * total, abs=1e-4)
    k = en.sum()
    # the score is the chunk age here, at most H: the bound on the rate follows
    assert abs((logs["alarm"] & en).sum() / k - alpha) <= (H + 1) / (eta * k) + 1e-6


def test_request_time_labels_are_applied_when_the_chunk_arrives() -> None:
    """Naive calibrator: only steps with a request contribute, and nothing else moves tau."""
    alpha, eta = 0.2, 0.05
    logs, tau = _run(w_trig=1, tau=0.0, eps=np.inf, alpha=alpha, eta=eta, cal_naive=1, d_lo=2)
    seen = logs["eligible"] & logs["normal"] & logs["request"]
    # requests still in flight at the end have not delivered their label yet
    delivered = seen.copy()
    delivered[-2:] = False
    lo = eta * ((logs["alarm"] & delivered).sum() - alpha * delivered.sum())
    hi = eta * ((logs["alarm"] & seen).sum() - alpha * seen.sum())
    assert min(lo, hi) - 1e-4 <= tau <= max(lo, hi) + 1e-4


def test_rate_tracking_needs_no_labels() -> None:
    """With cal_all the tracker drives the trigger rate over eligible steps to alpha."""
    alpha, eta = 0.25, 0.05
    logs, tau = _run(w_trig=1, tau=0.0, eps=0.0, alpha=alpha, eta=eta, cal_full=1, cal_all=1, d_lo=1)
    assert not logs["normal"].any()  # eps = 0: no step is labelled normal, yet tau still moves
    el = logs["eligible"]
    assert tau == pytest.approx(eta * ((logs["alarm"] & el).sum() - alpha * el.sum()), abs=1e-4)


def test_learned_score_is_a_linear_model_of_drift_and_age() -> None:
    logs, _ = _run(w_fixed=1, horizon=4, d_lo=1, use_learned=1, w_drift=[2.0], w_age=0.5, bias=1.0)
    # toy observation is the step index, so per-dimension drift equals the chunk age
    assert np.allclose(logs["score"], 2.0 * logs["age"] + 0.5 * logs["age"] + 1.0)
