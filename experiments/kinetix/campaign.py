"""Run every arm of the Kinetix study for one level. Resumable: finished runs are skipped.

    python experiments/kinetix/campaign.py --level grasp_easy --phase test --out results/kinetix

The list of runs and every numeric choice below is fixed by ``docs/PROTOCOL.md``. ``--phase dev``
uses development seeds; ``--phase test`` uses seeds no development run touched.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import numpy as np

from reckon.calibration import one_per_episode, split_conformal_threshold
from reckon.kinetix import sim
from reckon.kinetix.executor import settings

H = 8  # chunk length of the released policies
ALPHAS = (0.1, 0.2, 0.4)
ONLINE_ALPHAS = (0.2,)
RANDOM_P = (0.1, 0.25, 0.5)
RATE_TARGETS = (0.1, 0.2, 0.4)  # target trigger rate over eligible steps, label-free tracking
FEATURE_BATCH = 64
AUDIT = 0.05
ETA_FRAC = 0.002  # threshold step per label, as a fraction of the calibration score range
EPS_QUANTILE = 0.9
REGIMES = {
    "d1": {"d_lo": 1},
    "d2": {"d_lo": 2},
    "d3": {"d_lo": 3},
    "burst": {"d_lo": 1, "d_hi": 3, "p_enter": 0.1, "p_exit": 0.3},
}
SEEDS = {  # eval blocks, calibration, recalibration
    "dev": {"eval": (1000,), "cal": 500, "recal": 501, "eps": 502, "feat": 503, "cal2": 504},
    "test": {"eval": (2000,), "cal": 3000, "recal": 3001, "eps": 3002, "feat": 3003, "cal2": 3004},
}


def live_mask(logs: dict[str, np.ndarray]) -> np.ndarray:
    done = logs["done"]
    first = np.where(done.any(axis=0), done.argmax(axis=0), done.shape[0] - 1)
    return np.arange(done.shape[0])[:, None] <= first[None, :]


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


def done_marker(regimes: str) -> str:
    """``DONE`` for the primary regimes; ``DONE_d2`` etc. for a secondary study."""
    return "DONE" if regimes == "d1,burst" else "DONE_" + regimes.replace(",", "_")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--level", required=True, choices=sim.LEVELS)
    ap.add_argument("--phase", required=True, choices=sorted(SEEDS))
    ap.add_argument("--out", default="results/kinetix")
    ap.add_argument("--batch", type=int, default=128)
    ap.add_argument("--regimes", default="d1,burst")
    ap.add_argument("--max-minutes", type=float, default=1e9, help="stop cleanly after this long")
    a = ap.parse_args()

    out = Path(a.out) / a.phase / a.level
    out.mkdir(parents=True, exist_ok=True)
    seeds = SEEDS[a.phase]
    t_start = time.time()
    run = None

    def execute(name: str, seed: int, keep_steps: bool = False, **kw: float):
        """Run once (or load the saved result). Returns (summary, step logs or None, final tau)."""
        nonlocal run
        path = out / f"{name}__s{seed}.npz"
        steps_path = out / f"{name}__s{seed}.steps.npz"
        if path.exists() and (not keep_steps or steps_path.exists()):
            z = np.load(path)
            summ = {k: z[k] for k in z.files if k not in ("final_tau",)}
            return summ, (dict(np.load(steps_path)) if keep_steps else None), float(z["final_tau"])
        if (time.time() - t_start) / 60 > a.max_minutes:
            raise TimeoutError
        if run is None:
            run = sim.make(a.level, a.batch)
        t = time.time()
        logs, tau = run(settings(**kw), seed)
        summ = sim.summarize(logs)
        np.savez_compressed(path, final_tau=tau, **summ)
        if keep_steps:
            keep = {k: logs[k] for k in ("score", "label", "eligible", "normal", "done", "request", "age")}
            np.savez_compressed(steps_path, **keep)
        meta = {"name": name, "seed": seed, "settings": {k: float(v) for k, v in kw.items() if np.ndim(v) == 0}, "batch": a.batch,
                "seconds": round(time.time() - t, 1), "final_tau": tau, "solved": float(summ["solved"].mean()),
                "requests_per_step": float(summ["requests"].sum() / summ["steps"].sum())}  # fmt: skip
        with open(out / "runs.jsonl", "a") as f:
            f.write(json.dumps(meta) + "\n")
        print(json.dumps(meta), flush=True)
        return summ, ({k: logs[k] for k in logs} if keep_steps else None), tau

    try:
        # staleness tolerance: the label's spread when the policy is re-queried at every step
        _, steps, _ = execute("eps_sync", seeds["eps"], keep_steps=True, w_fixed=1, horizon=1, d_lo=0)
        lab = steps["label"][live_mask(steps)]
        eps = float(np.quantile(lab[np.isfinite(lab)], EPS_QUANTILE))
        (out / "eps.json").write_text(json.dumps({"eps": eps, "quantile": EPS_QUANTILE, "seed": seeds["eps"]}))

        for regime in a.regimes.split(","):
            delay = REGIMES[regime]
            d = int(delay["d_lo"])
            base = dict(delay, eps=eps)
            horizons = list(range(max(1, d), H - d + 1))

            for seed in seeds["eval"]:
                for s in horizons:
                    execute(f"{regime}_fixed_s{s}", seed, w_fixed=1, horizon=s, **base)

            # calibration data: the longest fixed schedule, on its own seed
            _, steps, _ = execute(f"{regime}_cal", seeds["cal"], keep_steps=True, w_fixed=1, horizon=H - d, **base)
            usable = steps["eligible"] & steps["normal"] & live_mask(steps)
            rng = np.random.default_rng(seeds["cal"])
            cal_scores = one_per_episode(steps["score"], usable, rng)
            lo, hi = float(np.min(cal_scores)), float(np.max(cal_scores))
            eta = ETA_FRAC * max(hi - lo, 1e-9)
            taus = {al: split_conformal_threshold(cal_scores, al) for al in ALPHAS}
            (out / f"{regime}_cal.json").write_text(json.dumps(
                {"n": len(cal_scores), "lo": lo, "hi": hi, "eta": eta, "taus": {str(k): v for k, v in taus.items()}}))  # fmt: skip

            for seed in seeds["eval"]:
                for al in ALPHAS:
                    execute(f"{regime}_split_a{al}", seed, w_trig=1, tau=taus[al], alpha=al, **base)
                for p in RANDOM_P:
                    execute(f"{regime}_random_p{p}", seed, w_rand=1, p_rand=p, **base)
                execute(f"{regime}_oracle", seed, w_oracle=1, **base)

            for al in ONLINE_ALPHAS:
                for seed in seeds["eval"]:
                    common = dict(base, w_trig=1, tau=taus[al], alpha=al, eta=eta)
                    execute(f"{regime}_trackfull_a{al}", seed, cal_full=1, **common)
                    execute(f"{regime}_trackipw_a{al}", seed, cal_ipw=1, audit=AUDIT, **common)
                    execute(f"{regime}_tracknaive_a{al}", seed, cal_naive=1, audit=AUDIT, **common)
            mid = float(np.median(cal_scores))
            for seed in seeds["eval"]:
                for r in RATE_TARGETS:  # no labels: the threshold tracks a target trigger rate
                    execute(f"{regime}_rate_p{r}", seed, w_trig=1, tau=mid, alpha=r, eta=eta,
                            cal_full=1, cal_all=1, **base)  # fmt: skip

            # learned staleness score: fit on its own rollouts, calibrate on another seed
            wpath = out / f"{regime}_learned.npz"
            if not wpath.exists():
                feat_run = sim.make(a.level, FEATURE_BATCH, log_features=True)
                logs, _ = feat_run(settings(w_fixed=1, horizon=H - d, **base), seeds["feat"])
                m = logs["eligible"] & live_mask(logs)
                w, w_age, bias = fit_staleness_score(logs["absdiff"][m], logs["age"][m], ~logs["normal"][m])
                np.savez(wpath, w=w, w_age=w_age, bias=bias, n=int(m.sum()), stale_frac=float((~logs["normal"][m]).mean()))
                del feat_run, logs
            z = np.load(wpath)
            lbase = dict(base, use_learned=1, w_drift=z["w"], w_age=float(z["w_age"]), bias=float(z["bias"]))
            _, steps, _ = execute(f"{regime}_callearned", seeds["cal2"], keep_steps=True, w_fixed=1, horizon=H - d, **lbase)
            usable = steps["eligible"] & steps["normal"] & live_mask(steps)
            lscores = one_per_episode(steps["score"], usable, np.random.default_rng(seeds["cal2"]))
            leta = ETA_FRAC * max(float(np.max(lscores) - np.min(lscores)), 1e-9)
            ltaus = {al: split_conformal_threshold(lscores, al) for al in ALPHAS}
            (out / f"{regime}_callearned.json").write_text(json.dumps(
                {"n": len(lscores), "eta": leta, "taus": {str(k): v for k, v in ltaus.items()}}))  # fmt: skip
            for seed in seeds["eval"]:
                for al in ALPHAS:
                    execute(f"{regime}_lsplit_a{al}", seed, w_trig=1, tau=ltaus[al], alpha=al, **lbase)
                for r in (0.2,):
                    execute(f"{regime}_lrate_p{r}", seed, w_trig=1, tau=float(np.median(lscores)), alpha=r,
                            eta=leta, cal_full=1, cal_all=1, **lbase)  # fmt: skip
        (out / done_marker(a.regimes)).write_text(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
        print("level complete", flush=True)
    except TimeoutError:
        print("time budget reached; rerun the same command to continue", flush=True)


if __name__ == "__main__":
    main()
