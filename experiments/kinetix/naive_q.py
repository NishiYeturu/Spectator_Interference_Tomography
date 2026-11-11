"""Test Proposition 1 and determinism (gate G7) on the naive calibrator's held-out runs.

For each level and regime this script re-runs the ``tracknaive`` arm with the exact settings the
campaign used. It reads them back from ``eps.json`` and ``<regime>_cal.json``. It then checks three
things:

1. The re-run summary is byte-identical to the saved one (G7: same seed, same result).
2. It measures q, the probability that a non-alarm eligible normal step is labelled. Under the
   naive calibrator such a step is labelled only when it is requested, through an audit or a
   forced refresh.
3. It writes Proposition 1's prediction r = alpha*q / (1 - alpha + alpha*q), next to the measured
   false-trigger rate.

    python experiments/kinetix/naive_q.py --phase test --out results/kinetix/test_report/naive_prediction.json

q is measured over the same steps as the false-trigger rate: eligible, normal, before each
environment's first episode ends. The calibrator itself also updates on later steps, so the match
is approximate by construction.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from campaign import AUDIT, REGIMES, SEEDS, live_mask  # noqa: E402

from reckon.kinetix import sim  # noqa: E402
from reckon.kinetix.executor import settings  # noqa: E402

ALPHA = 0.2


def npz_digest(d: dict[str, np.ndarray]) -> str:
    h = hashlib.sha256()
    for k in sorted(d):
        a = np.ascontiguousarray(d[k])
        h.update(k.encode())
        h.update(str(a.dtype).encode())
        h.update(a.tobytes())
    return h.hexdigest()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", default="test")
    ap.add_argument("--root", default="results/kinetix")
    ap.add_argument("--out", required=True)
    ap.add_argument("--regimes", default="d1,burst")
    ap.add_argument("--batch", type=int, default=128)
    a = ap.parse_args()
    seed = SEEDS[a.phase]["eval"][0]
    out_path = Path(a.out)
    result = json.loads(out_path.read_text()) if out_path.exists() else {"alpha": ALPHA, "audit": AUDIT, "rows": []}
    have = {(r["level"], r["regime"]) for r in result["rows"]}
    for lvl_dir in sorted(p for p in (Path(a.root) / a.phase).iterdir() if (p / "DONE").exists()):
        level = lvl_dir.name
        run = None
        eps = json.loads((lvl_dir / "eps.json").read_text())["eps"]
        for regime in a.regimes.split(","):
            if (level, regime) in have:
                continue
            cal = json.loads((lvl_dir / f"{regime}_cal.json").read_text())
            base = dict(REGIMES[regime], eps=eps)
            kw = dict(base, w_trig=1, tau=cal["taus"][str(ALPHA)], alpha=ALPHA, eta=cal["eta"], cal_naive=1, audit=AUDIT)
            run = run or sim.make(level, a.batch)
            logs, tau = run(settings(**kw), seed)
            summ = sim.summarize(logs)
            saved = np.load(lvl_dir / f"{regime}_tracknaive_a{ALPHA}__s{seed}.npz")
            saved_summ = {k: saved[k] for k in saved.files if k != "final_tau"}
            identical = npz_digest(summ) == npz_digest(saved_summ) and float(saved["final_tau"]) == float(tau)

            live = live_mask(logs)
            en = logs["eligible"] & logs["normal"] & live
            quiet = en & ~logs["alarm"]
            q = float((quiet & logs["request"]).sum() / max(quiet.sum(), 1))
            q_audit_only = AUDIT  # what q would be with no forced refreshes
            r_meas = float((logs["alarm"] & en).sum() / max(en.sum(), 1))
            pred = ALPHA * q / (1 - ALPHA + ALPHA * q)
            row = {"level": level, "regime": regime, "q": q, "r_measured": r_meas, "r_predicted": pred,
                   "r_predicted_audit_only": ALPHA * q_audit_only / (1 - ALPHA + ALPHA * q_audit_only),
                   "eligible_normal_steps": int(en.sum()), "rerun_identical": bool(identical)}  # fmt: skip
            print(json.dumps(row), flush=True)
            result["rows"].append(row)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(json.dumps(result, indent=1))
        del run

    # pooled per regime: q and r weighted by eligible normal steps
    pooled = {}
    for regime in a.regimes.split(","):
        rs = [r for r in result["rows"] if r["regime"] == regime]
        if not rs:
            continue
        w = np.array([r["eligible_normal_steps"] for r in rs], float)
        q = float(np.average([r["q"] for r in rs], weights=w))
        pooled[regime] = {"levels": len(rs), "q": q, "r_predicted": ALPHA * q / (1 - ALPHA + ALPHA * q),
                          "r_measured": float(np.average([r["r_measured"] for r in rs], weights=w)),
                          "all_reruns_identical": all(r["rerun_identical"] for r in rs)}  # fmt: skip
    result["pooled"] = pooled
    out_path.write_text(json.dumps(result, indent=1))
    buf = io.StringIO()
    json.dump(pooled, buf, indent=1)
    print(buf.getvalue())


if __name__ == "__main__":
    main()
