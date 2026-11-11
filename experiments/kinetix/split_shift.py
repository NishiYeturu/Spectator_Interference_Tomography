"""Exploratory: why do deployed split-conformal thresholds fire less often than nominal?

Not a pre-registered analysis. It decomposes the gap between the nominal rate alpha and the
deployed false-trigger rate of the ``split_a0.2`` (drift) and ``lsplit_a0.2`` (learned) triggers
into three parts:

1. ``r_cal_step``: the exceedance rate of the threshold on every eligible normal step of the
   calibration run itself (no feedback). The split threshold is calibrated on one random step per
   episode, while the false-trigger rate weights every step equally, so these can differ.
2. ``r_age_reweighted``: the calibration-run exceedance rate by chunk age, reweighted to the age
   distribution the deployed trigger produces. The trigger refreshes earlier than the
   longest fixed schedule, so deployed normal steps are younger, and drift grows with age.
3. ``r_deployed``: the measured deployed rate.

The script also re-runs each arm and checks that the summary is byte-identical to the saved
one (a second G7 check, on a different arm from ``naive_q.py``).

    python experiments/kinetix/split_shift.py --phase test --out results/kinetix/test_report/split_shift.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from campaign import REGIMES, SEEDS, live_mask  # noqa: E402
from naive_q import npz_digest  # noqa: E402

from reckon.kinetix import sim  # noqa: E402
from reckon.kinetix.executor import settings  # noqa: E402

ALPHA = 0.2


def age_table(score: np.ndarray, age: np.ndarray, tau: float) -> dict[int, tuple[int, int]]:
    """Per chunk age: (steps, steps with score above tau)."""
    out = {}
    for a in np.unique(age):
        m = age == a
        out[int(a)] = (int(m.sum()), int((score[m] > tau).sum()))
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", default="test")
    ap.add_argument("--root", default="results/kinetix")
    ap.add_argument("--out", required=True)
    ap.add_argument("--regimes", default="d1,burst")
    ap.add_argument("--batch", type=int, default=128)
    ap.add_argument("--arms", default="split,lsplit", help="split (drift score) and/or lsplit (learned score)")
    a = ap.parse_args()
    seeds = SEEDS[a.phase]
    out_path = Path(a.out)
    result = json.loads(out_path.read_text()) if out_path.exists() else {"alpha": ALPHA, "rows": []}
    have = {(r["level"], r["regime"], r.get("arm", "split")) for r in result["rows"]}
    for lvl_dir in sorted(p for p in (Path(a.root) / a.phase).iterdir() if (p / "DONE").exists()):
        level = lvl_dir.name
        run = None
        eps = json.loads((lvl_dir / "eps.json").read_text())["eps"]
        for regime, arm in [(g, m) for g in a.regimes.split(",") for m in a.arms.split(",")]:
            if (level, regime, arm) in have:
                continue
            kw = dict(REGIMES[regime], eps=eps, w_trig=1, alpha=ALPHA)
            if arm == "split":
                cal = json.loads((lvl_dir / f"{regime}_cal.json").read_text())
                cs = dict(np.load(lvl_dir / f"{regime}_cal__s{seeds['cal']}.steps.npz"))
            else:  # learned score: same settings the campaign used (campaign.py, lbase)
                cal = json.loads((lvl_dir / f"{regime}_callearned.json").read_text())
                cs = dict(np.load(lvl_dir / f"{regime}_callearned__s{seeds['cal2']}.steps.npz"))
                z = np.load(lvl_dir / f"{regime}_learned.npz")
                kw.update(use_learned=1, w_drift=z["w"], w_age=float(z["w_age"]), bias=float(z["bias"]))
            tau = cal["taus"][str(ALPHA)]
            kw["tau"] = tau
            cm = cs["eligible"] & cs["normal"] & live_mask(cs)
            cal_tab = age_table(cs["score"][cm], cs["age"][cm], tau)

            run = run or sim.make(level, a.batch)
            logs, ftau = run(settings(**kw), seeds["eval"][0])
            summ = sim.summarize(logs)
            saved = np.load(lvl_dir / f"{regime}_{arm}_a{ALPHA}__s{seeds['eval'][0]}.npz")
            identical = npz_digest(summ) == npz_digest({k: saved[k] for k in saved.files if k != "final_tau"})

            dm = logs["eligible"] & logs["normal"] & live_mask(logs)
            dep_tab = age_table(logs["score"][dm], logs["age"][dm], tau)
            n_dep = sum(n for n, _ in dep_tab.values())
            # reweight calibration exceedance by age to the deployed age mix (ages unseen in calibration
            # contribute nothing and are reported)
            rw, covered = 0.0, 0
            for age, (n, _) in dep_tab.items():
                if age in cal_tab and cal_tab[age][0] > 0:
                    rw += n * cal_tab[age][1] / cal_tab[age][0]
                    covered += n
            row = {
                "level": level, "regime": regime, "arm": arm, "tau": tau,
                "r_cal_step": sum(k for _, k in cal_tab.values()) / max(sum(n for n, _ in cal_tab.values()), 1),
                "r_age_reweighted": rw / max(covered, 1),
                "r_deployed": sum(k for _, k in dep_tab.values()) / max(n_dep, 1),
                "age_coverage": covered / max(n_dep, 1),
                "mean_age_cal": float(np.mean(cs["age"][cm])) if cm.any() else None,
                "mean_age_deployed": float(np.mean(logs["age"][dm])) if dm.any() else None,
                "cal_steps": int(cm.sum()), "deployed_steps": int(n_dep),
                "cal_by_age": cal_tab, "deployed_by_age": dep_tab,
                "rerun_identical": bool(identical),
            }  # fmt: skip
            print(json.dumps({k: v for k, v in row.items() if not k.endswith("_by_age")}), flush=True)
            result["rows"].append(row)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(json.dumps(result, indent=1))
        del run

    pooled = {}
    for regime, arm in [(g, m) for g in a.regimes.split(",") for m in a.arms.split(",")]:
        rs = [r for r in result["rows"] if r["regime"] == regime and r.get("arm", "split") == arm]
        if not rs:
            continue
        wc = np.array([r["cal_steps"] for r in rs], float)
        wd = np.array([r["deployed_steps"] for r in rs], float)
        pooled[regime if arm == "split" else f"{regime}@{arm}"] = {
            "levels": len(rs),
            "r_cal_step": float(np.average([r["r_cal_step"] for r in rs], weights=wc)),
            "r_age_reweighted": float(np.average([r["r_age_reweighted"] for r in rs], weights=wd)),
            "r_deployed": float(np.average([r["r_deployed"] for r in rs], weights=wd)),
            "mean_age_cal": float(np.average([r["mean_age_cal"] for r in rs], weights=wc)),
            "mean_age_deployed": float(np.average([r["mean_age_deployed"] for r in rs], weights=wd)),
            "all_reruns_identical": all(r["rerun_identical"] for r in rs),
        }
    result["pooled"] = pooled
    out_path.write_text(json.dumps(result, indent=1))
    print(json.dumps(pooled, indent=1))


if __name__ == "__main__":
    main()
