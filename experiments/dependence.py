"""Inference under dependence for the registered paired comparisons (audit F06, F07; post hoc).

    python -m experiments.dependence

Every registered analysis bounds p = P(only SIT-forecast detects an eligible episode), an upper
bound on SIT-forecast's incremental early-recall gain over SIT-level, with the exact one-sided
Clopper-Pearson bound, which assumes independent episodes. Episodes cluster by run, by day and by
model-day, so this module:

1. recomputes, from the committed per-episode results, the registered bound and the
   dependence-aware alternatives, each labelled with what it assumes:

   - ``cp_independent``: exact Clopper-Pearson under independent Bernoulli episodes (registered);
   - ``cp_kish``: Clopper-Pearson on fractional effective counts after a Kish design effect with an
     ANOVA intra-cluster correlation truncated at zero (an approximation: not exact under
     clustering; registered for hours in PROTOCOL_P3, post hoc elsewhere);
   - ``bootstrap``: 95th percentile of p over a bootstrap of whole clusters (approximate);
   - ``cr_t``: ratio estimator plus t(k-1) times its cluster-robust (CR1) standard error
     (approximate, Wald type);
   - ``bb_profile``: a hierarchical (beta-binomial) model of cluster rates, upper end of the
     one-sided 95% profile-likelihood interval for the mean rate (model-based, asymptotic);
   - ``hoeffding_clusters``: the mean of cluster proportions plus sqrt(log(20) / 2k), valid under
     any dependence within clusters if clusters are independent, for the cluster-averaged estimand;

2. simulates the one-sided coverage of each bound at the 10-point margin (p = 0.10) under clustered
   data with each analysis's own cluster sizes: beta-binomial intra-cluster correlation, persistence
   from episode to episode within a cluster, and two heterogeneous strata. A bound "keeps coverage"
   if in every setting at most 5% of simulated bounds, plus two Monte Carlo standard errors, fall
   below the true p (the decision rule "bound below 10 points" then wrongly excludes a 10-point
   gain at most about 5% of the time). 10,000 replications per setting, each setting with its own
   random stream (the first version used 1,000 and one stream per analysis; statistics review
   B5). The simulation generates dependence within clusters only, never between clusters;

3. writes ``results/dependence/{bounds.csv, coverage.csv, summary.json}``.

Nothing here replaces or relabels a registered result. Estimands are kept apart: the registered
statement is about an episode drawn from the observed trace period (episode-weighted); a statement
about a new, independent day or deployment needs the day-level (cluster) analysis, and a statement
about future operation needs stationarity on top.
"""

from __future__ import annotations

import argparse
import glob
import json
import zlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from scipy.special import betaln
from scipy.stats import beta, t

from experiments.stats import complete_pivot

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "results" / "dependence"
MARGIN = 0.10
LEVEL = 0.95
REF, LVL = "sit-forecast", "sit-level"

#: name -> (episode files, description). Primary configuration: per-run tracking, alpha 0.05.
ANALYSES = {
    "campaign_b": ("results/testbed-b/episodes.csv", "CPU testbed, Campaign B (registered)"),
    "freeinference": ("results/production/freeinference/test/*/episodes.csv",
                      "FreeInference TTFT (registered)"),
    "burstgpt": ("results/production/burstgpt/test/*/episodes.csv", "BurstGPT end to end"),
    "coding_agent_15s": ("results/production/ghcp/test/*/episodes.csv",
                         "coding agent, 15 s windows (registered)"),
    "coding_agent_60s": ("results/production/ghcp/test-w60/*/episodes.csv",
                         "coding agent, 60 s windows (registered secondary)"),
}  # fmt: skip


def paired_episodes(pattern: str) -> pd.DataFrame:
    """One row per eligible episode: discordance indicators and cluster identifiers."""
    files = sorted(glob.glob(str(REPO / pattern)))
    if not files:
        raise FileNotFoundError(pattern)
    eps = pd.concat([pd.read_csv(f) for f in files], ignore_index=True)
    widths = {}
    for f in files:
        meta = Path(f).parent / "meta.json"
        if meta.exists():
            widths[Path(f).parent.name] = float(json.loads(meta.read_text()).get("width_s", 15.0))
    prim = eps[(eps["rule"] == "track") & np.isclose(eps["alpha"], 0.05) & (eps["seed"] == 0)]
    prim = prim[prim["eligible"].astype(bool) & prim["method"].isin([REF, LVL])]
    piv = prim.pivot_table(index=["dataset", "run_id", "onset"], columns="method", values="early",
                           aggfunc="first").reset_index()  # fmt: skip
    complete_pivot(piv, [REF, LVL])
    f_, l_ = piv[REF].astype(bool), piv[LVL].astype(bool)
    run = piv["run_id"].astype(str)
    day = run.str.rsplit("/", n=1).str[-1]
    width = piv["dataset"].map(widths).fillna(15.0)
    hour = (piv["onset"].astype(float) * width // 3600).astype(int)
    return pd.DataFrame(
        {
            "only_forecast": (f_ & ~l_).to_numpy(),
            "only_level": (l_ & ~f_).to_numpy(),
            "run": run.to_numpy(),
            "day": day.to_numpy(),
            "hour": (day + "T" + hour.astype(str).str.zfill(2)).to_numpy(),
        }
    )


# --- upper bounds --------------------------------------------------------------------------


def cp_upper(k: float, n: float) -> float:
    return 1.0 if n <= 0 or k >= n else float(beta.ppf(LEVEL, k + 1, n - k))


def _sums(y: np.ndarray, c: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    _, inv = np.unique(c, return_inverse=True)
    return np.bincount(inv, weights=y.astype(float)), np.bincount(inv).astype(float)


def kish(s: np.ndarray, m: np.ndarray) -> tuple[float, float]:
    """ANOVA ICC (truncated at 0) and Kish design effect from cluster sums and sizes."""
    n, k = m.sum(), len(m)
    if k < 2 or n <= k:
        return 0.0, 1.0
    ybar = s.sum() / n
    msb = ((s / m - ybar) ** 2 * m).sum() / (k - 1)
    msw = (s - s**2 / m).sum() / (n - k)
    m0 = (n - (m**2).sum() / n) / (k - 1)
    den = msb + (m0 - 1) * msw
    icc = max(0.0, (msb - msw) / den) if den > 0 else 0.0
    return icc, 1.0 + ((m**2).sum() / n - 1.0) * icc


P_GRID = np.linspace(0.0005, 0.6, 400)
RHO_GRID = np.array([0.0, 0.01, 0.02, 0.05, 0.1, 0.15, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9])
CHI2_1_90 = 2.705543454095404  # one-sided 95%: chi-square(1) at 0.90


def _bb_decision(ll_bin: np.ndarray, ll_bb: np.ndarray) -> float:
    """The profile bound from the binomial log-likelihood over ``P_GRID`` and the beta-binomial one
    over ``P_GRID`` x ``RHO_GRID[1:]``."""
    prof = np.maximum(ll_bin, ll_bb.max(1))
    p_hat_idx = int(np.argmax(prof))
    ok = np.nonzero(2 * (prof.max() - prof) <= CHI2_1_90)[0]
    ok = ok[ok >= p_hat_idx]
    return float(P_GRID[ok.max()]) if len(ok) else float(P_GRID[p_hat_idx])


def bb_profile_upper(s: np.ndarray, m: np.ndarray) -> float:
    """Upper end of the one-sided 95% profile-likelihood interval for the mean of a beta-binomial
    model of cluster sums (the intra-cluster correlation profiled out over a grid)."""
    p = P_GRID[:, None, None]
    rho = RHO_GRID[None, 1:, None]
    a, b = p * (1 - rho) / rho, (1 - p) * (1 - rho) / rho
    ll_bb = (betaln(s + a, m - s + b) - betaln(a, b)).sum(-1)
    ll_bin = (s * np.log(P_GRID[:, None]) + (m - s) * np.log1p(-P_GRID[:, None])).sum(-1)
    return _bb_decision(ll_bin, ll_bb)


class BBTable:
    """``bb_profile_upper`` for many integer cluster-sum vectors with the same cluster sizes, as the
    coverage simulation needs: the beta-binomial log-likelihood of every possible (sum, size) pair
    over the grid is computed once, and each call adds the rows its clusters select, weighted by how
    many clusters select them. The same quantity summed in another order, so the bound can differ
    from ``bb_profile_upper`` only when the profile sits within rounding of the chi-square cut-off;
    ``tests/test_dependence.py`` checks that the two agree. (Speed: ``bb_profile_upper`` evaluates
    5,200 grid points per cluster per call, which made 10,000 replications take hours.)"""

    def __init__(self, m: np.ndarray) -> None:
        self.m = np.asarray(m).astype(np.int64)
        p = P_GRID[:, None]
        rho = RHO_GRID[None, 1:]
        a, b = p * (1 - rho) / rho, (1 - p) * (1 - rho) / rho
        base = betaln(a, b)
        self.sizes = [int(x) for x in np.unique(self.m)]
        self.members = {mm: np.flatnonzero(self.m == mm) for mm in self.sizes}
        self.table = {}
        for mm in self.sizes:
            k = np.arange(mm + 1, dtype=float)[:, None, None]
            self.table[mm] = betaln(k + a, mm - k + b) - base
        self.n = float(self.m.sum())
        self.log_p, self.log_q = np.log(P_GRID), np.log1p(-P_GRID)

    def upper(self, s: np.ndarray) -> float:
        si = np.asarray(s).astype(np.int64)
        ll_bb = np.zeros((len(P_GRID), len(RHO_GRID) - 1))
        for mm in self.sizes:
            cnt = np.bincount(si[self.members[mm]], minlength=mm + 1)
            nz = np.nonzero(cnt)[0]
            ll_bb += np.tensordot(cnt[nz].astype(float), self.table[mm][nz], axes=1)
        total = float(si.sum())
        ll_bin = total * self.log_p + (self.n - total) * self.log_q
        return _bb_decision(ll_bin, ll_bb)


def bounds_from_sums(
    s: np.ndarray,
    m: np.ndarray,
    rng: np.random.Generator,
    n_boot: int,
    bb: Callable[[np.ndarray], float] | None = None,
) -> dict:
    n, k = m.sum(), len(m)
    p_hat = s.sum() / n
    _, deff = kish(s, m)
    idx = rng.integers(0, k, size=(n_boot, k))
    boot = s[idx].sum(1) / m[idx].sum(1)
    resid = s - p_hat * m
    se = np.sqrt(k / (k - 1) * (resid**2).sum()) / n if k > 1 else np.inf
    return {
        "cp_independent": cp_upper(s.sum(), n),
        "cp_kish": cp_upper(s.sum() / deff, n / deff),
        "bootstrap": float(np.quantile(boot, LEVEL)),
        "cr_t": float(min(1.0, p_hat + t.ppf(LEVEL, max(k - 1, 1)) * se)),
        "bb_profile": bb(s) if bb is not None else bb_profile_upper(s, m),
        "hoeffding_clusters": float(
            min(1.0, (s / m).mean() + np.sqrt(np.log(1 / (1 - LEVEL)) / (2 * k)))
        ),
    }


METHODS = ("cp_independent", "cp_kish", "bootstrap", "cr_t", "bb_profile", "hoeffding_clusters")


def observed_bounds(n_boot: int = 10_000, seed: int = 0) -> pd.DataFrame:
    rows = []
    for name, (pattern, desc) in ANALYSES.items():
        try:
            ep = paired_episodes(pattern)
        except FileNotFoundError:
            continue
        y = ep["only_forecast"].to_numpy()
        seen: list[np.ndarray] = []
        for cl in ("episode", "run", "day", "hour"):
            c = np.arange(len(y)) if cl == "episode" else ep[cl].to_numpy()
            codes = np.unique(c, return_inverse=True)[1]
            if any(len(np.unique(np.c_[codes, x], axis=0)) == max(codes.max(), x.max()) + 1
                   and len(np.unique(codes)) == len(np.unique(x)) for x in seen):  # fmt: skip
                continue  # the same partition as a definition already listed
            seen.append(codes)
            s, m = _sums(y, c)
            icc, deff = kish(s, m)
            b = bounds_from_sums(s, m, np.random.default_rng(seed), n_boot)
            rows.append({"analysis": name, "description": desc, "cluster": cl,
                         "episodes": len(y), "only_forecast": int(y.sum()),
                         "only_level": int(ep["only_level"].sum()), "clusters": len(m),
                         "largest_cluster": int(m.max()),
                         "clusters_with_only_forecast": int((s > 0).sum()), "icc": icc,
                         "design_effect": deff, **b})  # fmt: skip
    return pd.DataFrame(rows)


# --- coverage simulation -----------------------------------------------------------------------


def _bb(m: np.ndarray, p: np.ndarray, rho: float, rng: np.random.Generator) -> np.ndarray:
    """Cluster sums (sims x clusters): cluster rates drawn from a beta with mean p, ICC rho."""
    p = np.asarray(p, dtype=float)
    if rho <= 0:
        return rng.binomial(m.astype(int), p).astype(float)
    q = np.clip(p, 1e-9, 1 - 1e-9)
    pc = rng.beta(q * (1 - rho) / rho, (1 - q) * (1 - rho) / rho)
    pc = np.where(p <= 0, 0.0, np.where(p >= 1, 1.0, pc))
    return rng.binomial(m.astype(int), pc).astype(float)


def sim_beta_binomial(
    m: np.ndarray, p: float, rho: float, n: int, rng: np.random.Generator
) -> np.ndarray:
    return _bb(m, np.full((n, len(m)), p), rho, rng)


def sim_markov(m: np.ndarray, p: float, phi: float, n: int, rng: np.random.Generator) -> np.ndarray:
    """Persistence within a cluster: a two-state chain, stationary mean p, lag-1 correlation phi."""
    p11, p01 = p + phi * (1 - p), p * (1 - phi)
    out = np.zeros((n, len(m)))
    for i, mi in enumerate(m.astype(int)):
        y = rng.random(n) < p
        tot = y.astype(float)
        for _ in range(mi - 1):
            u = rng.random(n)
            y = np.where(y, u < p11, u < p01)
            tot += y
        out[:, i] = tot
    return out


def sim_strata(m: np.ndarray, p: float, rho: float, n: int, rng: np.random.Generator) -> np.ndarray:
    """Two strata of clusters: a random fifth with three times the rate, overall mean p."""
    k = len(m)
    n_min = max(1, round(0.2 * k))
    minority = np.argsort(rng.random((n, k)), axis=1) < n_min
    w = (minority * m).sum(1) / m.sum()
    p_hi = np.minimum(0.95, np.full(n, 3 * p))
    p_lo = (p - w * p_hi) / np.maximum(1 - w, 1e-12)
    neg = p_lo < 0
    p_hi = np.where(neg, p / w, p_hi)
    p_lo = np.where(neg, 0.0, p_lo)
    pc = np.where(minority, p_hi[:, None], p_lo[:, None])
    return _bb(m, pc, rho, rng)


DGPS: dict[str, tuple[Callable[..., np.ndarray], tuple[float, ...]]] = {
    "beta_binomial_icc": (sim_beta_binomial, (0.0, 0.05, 0.1, 0.2, 0.4)),
    "markov_persistence": (sim_markov, (0.3, 0.6, 0.9)),
    "two_strata_icc": (sim_strata, (0.0, 0.1)),
}


def coverage(
    sizes: np.ndarray, p_true: float, n_sims: int, n_boot: int, seed: int
) -> list[dict[str, Any]]:
    rows = []
    table = BBTable(sizes)
    for dgp, (gen, params) in DGPS.items():
        for par in params:
            # An independent stream per setting (statistics review B5): with one seed for every
            # setting the Monte Carlo errors of the "max over settings" rule were correlated.
            rng = np.random.default_rng([seed, zlib.crc32(f"{dgp}/{par}".encode())])
            sums = gen(sizes, p_true, par, n_sims, rng)
            below = dict.fromkeys(METHODS, 0)
            for s in sums:
                for k_, v in bounds_from_sums(s, sizes, rng, n_boot, bb=table.upper).items():
                    below[k_] += v < p_true
            rows.append({"dgp": dgp, "param": par, "p_true": p_true, "sims": n_sims,
                         **{f"exclusion_rate_{k_}": below[k_] / n_sims for k_ in METHODS},
                         **{f"mc_se_{k_}": float(np.sqrt(max(below[k_], 0.5) / n_sims
                                                         * (1 - below[k_] / n_sims) / n_sims))
                            for k_ in METHODS}})  # fmt: skip
    return rows


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--sims", type=int, default=10_000)
    ap.add_argument(
        "--boot-sim", type=int, default=1000, help="bootstrap resamples per simulated bound"
    )
    ap.add_argument("--out", type=Path, default=OUT)
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    obs = observed_bounds()
    obs.to_csv(a.out / "bounds.csv", index=False)
    cov = []
    for name, (pattern, _) in ANALYSES.items():
        try:
            ep = paired_episodes(pattern)
        except FileNotFoundError:
            continue
        listed = set(obs.loc[obs["analysis"] == name, "cluster"])
        for cl in ("run", "day", "hour"):
            _, m = _sums(ep["only_forecast"].to_numpy(), ep[cl].to_numpy())
            if cl not in listed:
                continue
            seed = zlib.crc32(f"{name}/{cl}".encode())
            for r in coverage(m, MARGIN, a.sims, a.boot_sim, seed):
                cov.append({"analysis": name, "cluster": cl, "clusters": len(m), **r})
    cv = pd.DataFrame(cov)
    cv.to_csv(a.out / "coverage.csv", index=False)
    tol = 0.05 + 2 * np.sqrt(0.05 * 0.95 / a.sims)
    summary: dict[str, Any] = {"post_hoc": True, "margin": MARGIN, "level": LEVEL, "sims": a.sims,
                               "tolerance": float(tol), "analyses": {}}  # fmt: skip
    for name in obs["analysis"].unique():
        o = obs[obs["analysis"] == name].set_index("cluster")
        c = cv[cv["analysis"] == name]
        keeps = {}
        for meth in METHODS:
            col = f"exclusion_rate_{meth}"
            keeps[meth] = {cl: bool((g[col] <= tol).all())
                           for cl, g in c.groupby("cluster")} if len(c) else {}  # fmt: skip
        summary["analyses"][name] = {
            "registered_cp_independent": float(o.loc["episode", "cp_independent"]),
            "bounds": {cl: {m_: float(o.loc[cl, m_]) for m_ in METHODS} for cl in o.index},
            "keeps_coverage_in_every_setting": keeps,
        }
    (a.out / "summary.json").write_text(json.dumps(summary, indent=1))
    print(obs[["analysis", "cluster", "clusters", "only_forecast", "episodes", "icc",
               *METHODS]].round(4).to_string(index=False))  # fmt: skip


if __name__ == "__main__":
    main()
