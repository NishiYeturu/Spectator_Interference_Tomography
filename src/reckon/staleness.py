"""Learned staleness score (a copy of ``fit_staleness_score`` in ``experiments/kinetix/campaign.py``,
which imports JAX; the 3-D study runs without JAX). ``tests/test_staleness_copy.py`` checks that the
two copies are identical."""

from __future__ import annotations

import numpy as np


def fit_staleness_score(absdiff: np.ndarray, age: np.ndarray, stale: np.ndarray, l2: float = 1.0):
    """Logistic regression of "this step is stale" on per-dimension drift and chunk age.

    Features are scaled by their standard deviation for the fit and the weights are returned in
    raw units, so the executor can apply them directly.
    """
    from scipy.optimize import minimize

    x = np.concatenate([absdiff.astype(np.float64), age[:, None].astype(np.float64)], axis=1)
    sd = x.std(axis=0)
    keep = sd > 1e-8
    xs = x[:, keep] / sd[keep]
    y = stale.astype(np.float64)

    def loss(theta: np.ndarray):
        w, b = theta[:-1], theta[-1]
        z = xs @ w + b
        pr = 1.0 / (1.0 + np.exp(-np.clip(z, -30, 30)))
        val = np.mean(np.logaddexp(0, z) - y * z) + 0.5 * l2 * np.mean(w**2)
        g = xs.T @ (pr - y) / len(y) + l2 * w / len(w)
        return val, np.append(g, np.mean(pr - y))

    res = minimize(loss, np.zeros(xs.shape[1] + 1), jac=True, method="L-BFGS-B", options={"maxiter": 200})
    w_full = np.zeros(x.shape[1])
    w_full[keep] = res.x[:-1] / sd[keep]
    return w_full[:-1].astype(np.float32), float(w_full[-1]), float(res.x[-1])
