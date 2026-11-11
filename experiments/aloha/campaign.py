"""Run every arm of the 3-D ALOHA study for one task. Resumable: finished runs are skipped.

    python experiments/aloha/campaign.py --task transfer_cube --phase dev --out results/aloha \\
        --policy-dir assets/aloha/act_aloha_sim_transfer_cube_human --batch 100 --workers 8

Same arms, calibration and file names as ``experiments/kinetix/campaign.py`` (so
``experiments/kinetix/analyze.py`` reads the results unchanged, with tasks in place of levels).
What differs, because the released ACT policies plan 100 steps ahead at 50 Hz instead of 8:
the fixed schedules are a grid of horizons rather than every horizon, and the random control and
rate targets include lower rates. Every numeric choice is fixed by ``docs/PROTOCOL.md``
(3-D amendment) before any test-seed run.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

from reckon.aloha import sim
from reckon.calibration import one_per_episode, split_conformal_threshold
from reckon.executor_np import settings
from reckon.staleness import fit_staleness_score

H = 100
HORIZONS = (1, 2, 3, 5, 8, 13, 20, 33, 50, 99)
ALPHAS = (0.1, 0.2, 0.4)
ONLINE_ALPHAS = (0.2,)
RANDOM_P = (0.02, 0.05, 0.1, 0.25, 0.5)
RATE_TARGETS = (0.05, 0.1, 0.2, 0.4)
FEATURE_BATCH = 32
AUDIT = 0.05
ETA_FRAC = 0.002
EPS_QUANTILE = 0.9
REGIMES = {
    "d1": {"d_lo": 1},
    "burst": {"d_lo": 1, "d_hi": 3, "p_enter": 0.1, "p_exit": 0.3},
}
SEEDS = {
    "dev": {"eval": (1000,), "cal": 500, "eps": 502, "feat": 503, "cal2": 504},
    "test": {"eval": (2000,), "cal": 3000, "eps": 3002, "feat": 3003, "cal2": 3004},
}


def live_mask(logs: dict[str, np.ndarray]) -> np.ndarray:
    done = logs["done"]
    first = np.where(done.any(axis=0), done.argmax(axis=0), done.shape[0] - 1)
    return np.arange(done.shape[0])[:, None] <= first[None, :]


def done_marker(regimes: str) -> str:
    return "DONE" if regimes == "d1,burst" else "DONE_" + regimes.replace(",", "_")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", required=True, choices=sim.TASKS)
    ap.add_argument("--phase", required=True, choices=sorted(SEEDS))
    ap.add_argument("--out", default="results/aloha")
    ap.add_argument("--policy-dir", required=True)
    ap.add_argument("--batch", type=int, default=100)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--regimes", default="d1,burst")
    ap.add_argument("--feature-batch", type=int, default=FEATURE_BATCH, help="smoke tests only")
    ap.add_argument("--only", default="", help="comma list of run-name prefixes to run (pilot timing only)")
    ap.add_argument("--max-minutes", type=float, default=1e9)
    a = ap.parse_args()

    out = Path(a.out) / a.phase / a.task
    out.mkdir(parents=True, exist_ok=True)
    seeds = SEEDS[a.phase]
    t_start = time.time()
    state: dict = {"run": None, "feat_run": None}

    def get_run(features: bool = False):
        key = "feat_run" if features else "run"
        if state[key] is None:
            state[key] = sim.make(a.task, a.feature_batch if features else a.batch, a.policy_dir, a.workers)
        return state[key]

    def execute(name: str, seed: int, keep_steps: bool = False, **kw):
        path = out / f"{name}__s{seed}.npz"
        steps_path = out / f"{name}__s{seed}.steps.npz"
        if path.exists() and (not keep_steps or steps_path.exists()):
            z = np.load(path)
            summ = {k: z[k] for k in z.files if k != "final_tau"}
            return summ, (dict(np.load(steps_path)) if keep_steps else None), float(z["final_tau"])
        if a.only and not any(name.startswith(x) for x in a.only.split(",")):
            raise LookupError(name)
        if (time.time() - t_start) / 60 > a.max_minutes:
            raise TimeoutError
        run = get_run()
        t = time.time()
        logs, tau = run(settings(**kw), seed)
        summ = sim.summarize(logs, run.solved)
        np.savez_compressed(path, final_tau=tau, **summ)
        if keep_steps:
            keep = {k: logs[k] for k in ("score", "label", "eligible", "normal", "done", "request", "age")}
            np.savez_compressed(steps_path, **keep)
        meta = {"name": name, "seed": seed, "settings": {k: float(v) for k, v in kw.items() if np.ndim(v) == 0},
                "batch": a.batch, "episode_steps": sim.EPISODE_STEPS, "seconds": round(time.time() - t, 1), "final_tau": tau,
                "solved": float(summ["solved"].mean()),
                "requests_per_step": float(summ["requests"].sum() / summ["steps"].sum())}  # fmt: skip
        with open(out / "runs.jsonl", "a") as f:
            f.write(json.dumps(meta) + "\n")
        print(json.dumps(meta), flush=True)
        return summ, (logs if keep_steps else None), tau

    try:
        _, steps, _ = execute("eps_sync", seeds["eps"], keep_steps=True, w_fixed=1, horizon=1, d_lo=0)
        lab = steps["label"][live_mask(steps)]
        eps = float(np.quantile(lab[np.isfinite(lab)], EPS_QUANTILE))
        (out / "eps.json").write_text(json.dumps({"eps": eps, "quantile": EPS_QUANTILE, "seed": seeds["eps"]}))

        for regime in a.regimes.split(","):
            delay = REGIMES[regime]
            d = int(delay["d_lo"])
            base = dict(delay, eps=eps)
            horizons = [s for s in HORIZONS if max(1, d) <= s <= H - d]

            for seed in seeds["eval"]:
                for s in horizons:
                    execute(f"{regime}_fixed_s{s}", seed, w_fixed=1, horizon=s, **base)

            _, steps, _ = execute(f"{regime}_cal", seeds["cal"], keep_steps=True, w_fixed=1, horizon=H - d, **base)
            usable = steps["eligible"] & steps["normal"] & live_mask(steps)
            cal_scores = one_per_episode(steps["score"], usable, np.random.default_rng(seeds["cal"]))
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
                for r in RATE_TARGETS:
                    execute(f"{regime}_rate_p{r}", seed, w_trig=1, tau=mid, alpha=r, eta=eta, cal_full=1, cal_all=1, **base)

            wpath = out / f"{regime}_learned.npz"
            if not wpath.exists():
                if a.only and "learned" not in a.only:
                    raise LookupError("learned")
                fr = get_run(features=True)
                logs, _ = fr(settings(w_fixed=1, horizon=H - d, **base), seeds["feat"], log_features=True)
                m = logs["eligible"] & live_mask(logs)
                w, w_age, bias = fit_staleness_score(logs["absdiff"][m], logs["age"][m], ~logs["normal"][m])
                np.savez(wpath, w=w, w_age=w_age, bias=bias, n=int(m.sum()), stale_frac=float((~logs["normal"][m]).mean()))
                fr.close()
                state["feat_run"] = None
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
                execute(f"{regime}_lrate_p0.2", seed, w_trig=1, tau=float(np.median(lscores)), alpha=0.2,
                        eta=leta, cal_full=1, cal_all=1, **lbase)  # fmt: skip
        (out / done_marker(a.regimes)).write_text(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
        print("task complete", flush=True)
    except TimeoutError:
        print("time budget reached; rerun the same command to continue", flush=True)
    except LookupError as e:
        print(f"stopped at {e} (--only)", flush=True)
    finally:
        for k in ("run", "feat_run"):
            if state[k] is not None:
                state[k].close()
    sys.exit(0)


if __name__ == "__main__":
    main()
