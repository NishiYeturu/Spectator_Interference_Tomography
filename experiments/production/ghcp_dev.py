"""Development-period exploration of the coding-agent trace (before PROTOCOL_P3 is registered).

    python -m experiments.production.ghcp_dev

Reads only the four development days (2026-06-01 to 06-04, TRAIN, CAL-A and CAL-B), converted
by ``python -m experiments.production.ghcp dev``, which left out every call observed in the TEST
period. For each model with enough development calls: integrity checks, request and error
counts, and at 15, 60 and 300 s windows the determined windows, SLO by the TRAIN rule, breach
windows, episodes and eligible episodes per split; the duration distribution and its relation to
output length on TRAIN. TEST-period traffic is judged from the published archive sizes only.
Output: ``results/production/ghcp/dev.json``.
"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

from experiments.data import REPO
from experiments.evaluate import slo_rule
from experiments.production.fi_dev import split_summary
from experiments.production.ghcp import DEV_DATES, RAW, T_TEST, load, stratum_runs, to_records
from sit.records import check_records

OUT = REPO / "results" / "production" / "ghcp"
MIN_DEV_CALLS = 50_000
WIDTHS = (15.0, 60.0, 300.0)


def main() -> None:
    calls = load(DEV_DATES)
    assert float(calls["t_obs"].max()) < T_TEST, "a TEST-period call reached the development data"
    rec = to_records(calls)
    report = check_records(rec)
    sizes = {p.name: p.stat().st_size for p in sorted(RAW.glob("date.*.tar.gz"))}
    res: dict[str, object] = {
        "dates": list(DEV_DATES),
        "checks": report.as_dict(),
        "calls": len(calls),
        "results": calls["result"].value_counts().head(8).to_dict(),
        "initiator": calls["initiator"].value_counts().to_dict(),
        "archive_bytes": sizes,
    }
    ok = rec[rec["status"] == "ok"]
    counts = ok.groupby("service").size().sort_values(ascending=False)
    rows = []
    for model, n in counts.items():
        if n < MIN_DEV_CALLS:
            continue
        row: dict[str, object] = {
            "model": model,
            "ok_calls": int(n),
            "error_calls": int(((rec["service"] == model) & (rec["status"] != "ok")).sum()),
        }
        for width in WIDTHS:
            runs = stratum_runs(rec, str(model), width=width)
            train = [r for r in runs if r.split == "train"]
            if not train:
                row[f"w{int(width)}"] = "no TRAIN data"
                continue
            slo = slo_rule(train, 0.9)
            windows = {s: sum(len(r.series) for r in runs if r.split == s)
                       for s in ("train", "cal_a", "cal_b")}  # fmt: skip
            row[f"w{int(width)}"] = {"slo_s": round(slo, 3), "windows": windows,
                                     **split_summary(runs, slo)}  # fmt: skip
        g = calls[(calls["model"] == model) & (calls["result"] == "Success")]
        tr = g[g["t_obs"] < pd.Timestamp("2026-06-03", tz="UTC").timestamp()]
        q = np.quantile(tr["latency_s"], [0.5, 0.9, 0.95, 0.99])
        row["train_duration_s"] = dict(zip(("p50", "p90", "p95", "p99"), q.round(3), strict=True))
        row["train_spearman_duration_completion"] = float(
            spearmanr(tr["latency_s"], tr["completion_tokens"], nan_policy="omit").statistic
        )
        row["train_spearman_duration_prompt"] = float(
            spearmanr(tr["latency_s"], tr["prompt_tokens"], nan_policy="omit").statistic
        )
        rows.append(row)
    res["strata"] = rows
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "dev.json").write_text(json.dumps(res, indent=1, default=float))
    print(json.dumps(res["checks"], indent=1))
    for r in rows:
        line = f"{r['model']:>9} ok={r['ok_calls']:>8} err={r['error_calls']:>6}"
        for width in WIDTHS:
            w = r.get(f"w{int(width)}")
            if isinstance(w, dict):
                line += f" | w{int(width)} slo={w['slo_s']}s " + " ".join(
                    f"{s}:{w[s]['determined']}/{w['windows'][s]}w/{w[s]['episodes']}e/"
                    f"{w[s]['eligible']}el"
                    for s in ("train", "cal_a", "cal_b")
                )
        print(line + f" rho_c={r['train_spearman_duration_completion']:.2f}")


if __name__ == "__main__":
    main()
