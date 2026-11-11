"""Guided chunk generation matches upstream's ``FlowPolicy.realtime_action`` exactly.

Needs the upstream checkout and the released policies (``RECKON_RTC_DIR``,
``RECKON_RTC_POLICIES``); skipped otherwise.
"""

from __future__ import annotations

import os

import numpy as np
import pytest

pytestmark = pytest.mark.skipif(
    not (os.environ.get("RECKON_RTC_DIR") and os.environ.get("RECKON_RTC_POLICIES")),
    reason="needs the upstream checkout and policies",
)


@pytest.mark.parametrize(("start", "end"), [(1, 6), (2, 4), (0, 8)])
def test_guided_matches_upstream_for_a_shared_delay(start: int, end: int) -> None:
    import jax
    import jax.numpy as jnp

    from reckon.kinetix import sim

    probe = sim._policy_for_tests("grasp_easy")
    policy, policy_fn, obs = probe["policy"], probe["policy_fn"], probe["obs"]
    b = obs.shape[0]
    prev = jax.random.normal(jax.random.key(7), (b, policy.action_chunk_size, policy.action_dim))
    key = jax.random.key(3)
    ours = policy_fn(key, obs, prev, jnp.full(b, start, jnp.int32), jnp.full(b, end, jnp.int32))
    theirs = policy.realtime_action(key, obs, sim.NUM_FLOW_STEPS, prev, start, end, "exp", sim.MAX_GUIDANCE)
    np.testing.assert_allclose(np.asarray(ours), np.asarray(theirs), rtol=1e-4, atol=1e-4)
