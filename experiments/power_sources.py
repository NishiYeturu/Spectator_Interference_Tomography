"""How informative each source's primary comparison could be (post hoc, a design property).

    python -m experiments.power_sources

For each source, from its number of eligible TEST episodes n and the observed share q of episodes
that only SIT-level detects early (the registered results' ``equivalence.json``), under the
registered analysis's own assumption of independent episodes:

- ``k_max``: the largest number of forecast-only episodes for which the one-sided 95%
  Clopper-Pearson bound is still below 10 points (the equivalence conclusion); -1 if none.
- ``p_conclude_no_gain``: the probability that the bound concludes when the spread adds nothing
  (only-forecast and only-level shares both q).
- ``mde80``: the smallest gain d (points) that the exact two-sided McNemar test at 0.05 detects
  with probability 0.8 when only-forecast has share q + d and only-level q (simulation,
  20,000 draws per d, seed fixed).

These describe the designs; they do not change any result. Output:
``results/remediation/power_sources.json``.
"""

from __future__ import annotations

import json

import numpy as np
from scipy.stats import beta, binom, binomtest

from experiments.data import REPO

RES = REPO / "results"
SOURCES = {
    "Campaign B": RES / "testbed-b" / "equivalence.json",
    "FreeInference": RES / "production" / "freeinference" / "test" / "equivalence.json",
    "BurstGPT": RES / "production" / "burstgpt" / "test" / "equivalence.json",
    "Coding agent": RES / "production" / "ghcp" / "test" / "equivalence.json",
    "One-year trace": RES / "production" / "chutes" / "test" / "equivalence.json",
}
MARGIN, DRAWS, SEED = 0.10, 20_000, 20261106


def cp_upper(k: int, n: int) -> float:
    return 1.0 if k >= n else float(beta.ppf(0.95, k + 1, n - k))


def k_max(n: int) -> int:
    k = -1
    while k + 1 < n and cp_upper(k + 1, n) < MARGIN:
        k += 1
    return k


def mcnemar_power(n: int, q: float, d: float, rng: np.random.Generator) -> float:
    pf = min(q + d, 1.0 - q)
    draws = rng.multinomial(n, [pf, q, 1.0 - pf - q], size=DRAWS)
    b, c = draws[:, 0], draws[:, 1]
    cache: dict[tuple[int, int], bool] = {}
    hits = 0
    for bi, ci in zip(b, c, strict=True):
        key = (int(bi), int(ci))
        if key not in cache:
            cache[key] = bool(bi + ci) and binomtest(key[0], key[0] + key[1], 0.5).pvalue < 0.05
        hits += cache[key]
    return hits / DRAWS


def main() -> None:
    rng = np.random.default_rng(SEED)
    out: dict[str, object] = {"post_hoc": True, "margin": MARGIN}
    for name, p in SOURCES.items():
        if not p.exists():
            continue
        eq = json.loads(p.read_text())
        e = eq.get("pooled", eq)
        n, q = int(e["n"]), e["only_level"] / e["n"]
        km = k_max(n)
        p_no_gain = float(binom.cdf(km, n, q)) if km >= 0 else 0.0
        mde = None
        for d in np.arange(0.01, 0.51, 0.01):
            if mcnemar_power(n, q, float(d), rng) >= 0.8:
                mde = round(float(d), 2)
                break
        out[name] = {"n": n, "q_only_level": q, "k_max": km, "p_conclude_no_gain": p_no_gain,
                     "mde80": mde}  # fmt: skip
        print(name, out[name])
    (RES / "remediation" / "power_sources.json").write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
