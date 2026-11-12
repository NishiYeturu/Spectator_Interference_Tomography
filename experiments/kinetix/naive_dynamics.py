"""Exploratory: why does the naive calibrator's measured false-trigger rate sit above Proposition 1?

Proposition 1 gives the rate at which the naive calibrator's expected update is zero, at a stationary
threshold. The run starts from the split-conformal threshold, whose deployed rate is far higher, and
lasts a fixed number of steps. If the gap is a start-up transient, the rate in the last part of the
run should be close to the prediction made with that part's own q, and the threshold should still be
rising (or have stopped) accordingly.

This script re-runs the ``tracknaive`` arm with the campaign's exact settings (the same run that
``naive_q.py`` checks byte for byte), and reports, per quarter of the run: the false-trigger rate on
eligible normal steps of live first episodes, the measured q, the prediction from that q, and the
threshold at the end of the quarter. Not pre-registered; no test.

    python experiments/kinetix/naive_dynamics.py --phase test --out results/kinetix/test_report/naive_dynamics.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from campaign import AUDIT, REGIMES, SEEDS, live_mask  # noqa: E402

from reckon.kinetix import sim  # noqa: E402
from reckon.kinetix.executor import settings  # noqa: E402

ALPHA = 0.2
PARTS = 4


def prop1(q: float) -> float:
    return ALPHA * q / (1 - ALPHA + ALPHA * q)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", default="test")
    ap.add_argument("--root", default="results/kinetix")
    ap.add_argument("--out", required=True)
    ap.add_argument("--regimes", default="d1,burst")
    ap.add_argument("--batch", type=int, default=128)
    ap.add_argument("--levels", default="", help="comma list; default all levels with a DONE file")
    a = ap.parse_args()
    seed = SEEDS[a.phase]["eval"][0]
    out_path = Path(a.out)
    result = json.loads(out_path.read_text()) if out_path.exists() else {"alpha": ALPHA, "parts": PARTS, "rows": []}
    have = {(r["level"], r["regime"]) for r in result["rows"]}
    dirs = sorted(p for p in (Path(a.root) / a.phase).iterdir() if (p / "DONE").exists())
    if a.levels:
        dirs = [p for p in dirs if p.name in a.levels.split(",")]
    for lvl_dir in dirs:
        level = lvl_dir.name
        run = None
        eps = json.loads((lvl_dir / "eps.json").read_text())["eps"]
        for regime in a.regimes.split(","):
            if (level, regime) in have:
                continue
            cal = json.loads((lvl_dir / f"{regime}_cal.json").read_text())
            kw = dict(REGIMES[regime], eps=eps, w_trig=1, tau=cal["taus"][str(ALPHA)], alpha=ALPHA, eta=cal["eta"],
                      cal_naive=1, audit=AUDIT)  # fmt: skip
            run = run or sim.make(level, a.batch)
            logs, final_tau = run(settings(**kw), seed)
            saved = np.load(lvl_dir / f"{regime}_tracknaive_a{ALPHA}__s{seed}.npz")
            en = logs["eligible"] & logs["normal"] & live_mask(logs)
            alarm, req = logs["alarm"], logs["request"]
            tau = np.asarray(logs["tau"])
            tau = tau if tau.ndim == 1 else tau[:, 0]
            t_steps = en.shape[0]
            last_live = int(np.max(np.nonzero(en.any(axis=1))[0])) + 1 if en.any() else t_steps
            edges = np.linspace(0, last_live, PARTS + 1).astype(int)
            parts = []
            for i in range(PARTS):
                sl = slice(edges[i], edges[i + 1])
                e, al, rq = en[sl], alarm[sl], req[sl]
                quiet = e & ~al
                q = float((quiet & rq).sum() / max(quiet.sum(), 1))
                parts.append({"steps": [int(edges[i]), int(edges[i + 1])], "eligible_normal": int(e.sum()),
                              "r": float((al & e).sum() / max(e.sum(), 1)), "q": q, "pred": prop1(q),
                              "tau_end": float(tau[edges[i + 1] - 1])})  # fmt: skip
            quiet = en & ~alarm
            q_all = float((quiet & req).sum() / max(quiet.sum(), 1))
            row = {"level": level, "regime": regime, "tau_start": float(cal["taus"][str(ALPHA)]), "eta": cal["eta"],
                   "final_tau": float(final_tau), "final_tau_matches_saved": float(saved["final_tau"]) == float(final_tau),
                   "r": float((alarm & en).sum() / max(en.sum(), 1)), "q": q_all, "pred": prop1(q_all),
                   "parts": parts}  # fmt: skip
            print(json.dumps(row), flush=True)
            result["rows"].append(row)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(json.dumps(result, indent=1))
        del run

    pooled = {}
    for regime in a.regimes.split(","):
        rs = [r for r in result["rows"] if r["regime"] == regime]
        if not rs:
            continue
        agg = []
        for i in range(PARTS):
            w = np.array([r["parts"][i]["eligible_normal"] for r in rs], float)
            r_ = float(np.average([r["parts"][i]["r"] for r in rs], weights=w))
            q_ = float(np.average([r["parts"][i]["q"] for r in rs], weights=w))
            agg.append({"part": i + 1, "r": r_, "q": q_, "pred": prop1(q_),
                        "levels_tau_rising": sum(r["parts"][i]["tau_end"] > (r["parts"][i - 1]["tau_end"] if i else r["tau_start"]) for r in rs)})  # fmt: skip
        pooled[regime] = {"levels": len(rs), "parts": agg}
    result["pooled"] = pooled
    out_path.write_text(json.dumps(result, indent=1))
    print(json.dumps(pooled, indent=1))


if __name__ == "__main__":
    main()
