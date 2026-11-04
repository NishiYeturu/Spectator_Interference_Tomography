"""Development-period exploration of BurstGPT Mode A (trace days 0-76 only; PROTOCOL_P2 step 2).

    python -m experiments.production.bg_dev

Per (model, log type) stratum and window width: determined windows, the SLO the original rule
gives on TRAIN, breach episodes (all, eligible) in TRAIN, CAL-A and CAL-B; TEST-day traffic is
counted from submission times only. Output: ``results/production/burstgpt/dev.json``.
"""

from __future__ import annotations

import json

import numpy as np

from experiments.data import N_MIN, REPO
from experiments.evaluate import slo_rule
from experiments.production import burstgpt as bg
from experiments.production.fi_dev import split_summary

OUT = REPO / "results" / "production" / "burstgpt"


def main() -> None:
    raw_all = bg.read()
    t0 = float(raw_all.attrs["t0"])
    ok_all = raw_all["Response tokens"] > 0
    counts = {
        "rows": len(raw_all),
        "failures": int((~ok_all).sum()),
        "days": int(raw_all["day"].max() + 1),
        "zero_elapsed_share_of_successes": float((raw_all.loc[ok_all, "Elapsed time"] == 0).mean()),
        "models": raw_all["Model"].value_counts().to_dict(),
        "log_types": raw_all["Log Type"].value_counts().to_dict(),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "counts.json").write_text(json.dumps(counts, indent=1, default=int))
    test_counts = {}
    test = raw_all[raw_all["day"] >= bg.TEST_DAYS.start]
    for (m, lt), g in test.groupby(["Model", "Log Type"]):
        t = g["Timestamp"].to_numpy(float)
        row = {"requests": len(g)}
        for width in (60.0, 300.0):
            _, c = np.unique(np.floor(t / width).astype(np.int64), return_counts=True)
            row[f"determined_{int(width)}s_by_submission"] = int((c >= N_MIN).sum())
        test_counts[f"{m}/{lt}"] = row
    dev = raw_all[raw_all["day"] < bg.TEST_DAYS.start]
    rec = bg.to_records(dev)
    res: dict[str, object] = {"days": [0, bg.TEST_DAYS.start - 1], "test_traffic": test_counts}
    strata = []
    for (m, lt), n in rec[rec["status"] == "ok"].groupby(["service", "deployment"]).size().items():
        row: dict[str, object] = {"model": m, "log_type": lt, "dev_requests": int(n)}
        row["dev_errors"] = int(
            ((rec["service"] == m) & (rec["deployment"] == lt) & (rec["status"] == "error")).sum()
        )
        for width in (60.0, 300.0):
            runs = bg.stratum_runs(rec, t0, str(m), str(lt), width=width)
            train = [r for r in runs if r.split == "train"]
            if not train:
                row[f"w{int(width)}"] = "no TRAIN data"
                continue
            slo = slo_rule(train, 0.9)
            row[f"w{int(width)}"] = {"slo_s": slo, **split_summary(runs, slo)}
        strata.append(row)
    res["strata"] = strata
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "dev.json").write_text(json.dumps(res, indent=1, default=float))
    print(json.dumps(test_counts, indent=1))
    for r in strata:
        for w in ("w60", "w300"):
            v = r.get(w)
            if isinstance(v, dict):
                print(
                    f"{r['model']:>8} {r['log_type']:>17} {w:>5} slo={v['slo_s']:6.1f}s "
                    + " ".join(
                        f"{s}:{v[s]['determined']}w/{v[s]['episodes']}e/{v[s]['eligible']}el"
                        for s in ("train", "cal_a", "cal_b")
                    )
                )
            else:
                print(r["model"], r["log_type"], w, v)


if __name__ == "__main__":
    main()
