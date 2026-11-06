"""Development-period exploration of FreeInference (PROTOCOL_P step 2): weeks 1-12 only.

    python -m experiments.production.fi_dev

For every (model, provider) stratum with enough development traffic: determined windows, the SLO
that the original rule gives on TRAIN, and breach episodes (all, eligible) in TRAIN, CAL-A and
CAL-B, at the primary 300 s width and at 900 s; plus how strongly TTFT depends on the uncached
prompt length. No TEST week is read. Output: ``results/production/freeinference/dev.json``.
"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

from experiments.data import N_MIN, REPO
from experiments.evaluate import labels, slo_rule
from experiments.production.freeinference import DEV_WEEKS, load, read_week, stratum_runs
from sit.records import check_records

OUT = REPO / "results" / "production" / "freeinference"
MIN_DEV_REQUESTS = 5000


def split_summary(runs, slo):  # type: ignore[no-untyped-def]
    out = {}
    for split in ("train", "cal_a", "cal_b"):
        rs = [r for r in runs if r.split == split]
        det = sum(int((r.series.n >= N_MIN).sum()) for r in rs)
        brw = eps = elig = 0
        for r in rs:
            lab = labels(r.series, slo)
            p95 = r.series.quantile(0.95)
            brw += int(((r.series.n >= N_MIN) & (p95 > slo)).sum())
            eps += len(lab.episodes)
            elig += sum(e.eligible for e in lab.episodes)
        out[split] = {
            "days": len(rs),
            "determined": det,
            "breach_windows": brw,
            "episodes": eps,
            "eligible": elig,
        }
    return out


def main() -> None:
    rec = load(DEV_WEEKS)
    report = check_records(rec)
    res: dict[str, object] = {"weeks": list(DEV_WEEKS), "checks": report.as_dict()}
    ok = rec[rec["status"] == "ok"]
    counts = ok.groupby(["service", "deployment"]).size().sort_values(ascending=False)
    strata = [k for k, v in counts.items() if v >= MIN_DEV_REQUESTS]
    raw = pd.concat([read_week(w) for w in DEV_WEEKS], ignore_index=True)
    rows = []
    for model, prov in strata:
        row: dict[str, object] = {
            "model": model,
            "provider": prov,
            "requests": int(counts[(model, prov)]),
        }
        for width in (300.0, 900.0):
            runs = stratum_runs(rec, model, prov, width=width)
            train = [r for r in runs if r.split == "train"]
            if not train:
                row[f"w{int(width)}"] = "no TRAIN data"
                continue
            slo = slo_rule(train, 0.9)
            row[f"w{int(width)}"] = {"slo_s": round(slo, 3), **split_summary(runs, slo)}
        g = raw[(raw["model"] == model) & (raw["provider"] == prov) & raw["ttft_ms"].notna()]
        tr = g[g["start_ms"] < pd.Timestamp("2026-07-26", tz="UTC").timestamp() * 1000]
        if len(tr) > 100:
            uncached = tr["prompt_tokens"] - tr["cache_read_tokens"].fillna(0)
            rho = spearmanr(tr["ttft_ms"], uncached).statistic
            q = np.quantile(tr["ttft_ms"] / 1000.0, [0.5, 0.95, 0.99])
            row["train_ttft_s"] = {"p50": q[0], "p95": q[1], "p99": q[2]}
            row["train_spearman_ttft_uncached_prompt"] = float(rho)
            row["train_spearman_ttft_prompt"] = float(
                spearmanr(tr["ttft_ms"], tr["prompt_tokens"]).statistic
            )
        rows.append(row)
    res["strata"] = rows
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "dev.json").write_text(json.dumps(res, indent=1, default=float))
    print(json.dumps(res["checks"], indent=1))
    for r in rows:
        w = r.get("w300")
        if isinstance(w, dict):
            print(
                f"{r['model']:>18} {r['provider']} req={r['requests']:>6} slo={w['slo_s']:>7}s "
                + " ".join(
                    f"{s}:{w[s]['determined']}w/{w[s]['episodes']}e/{w[s]['eligible']}el"
                    for s in ("train", "cal_a", "cal_b")
                )
                + f"  rho={r.get('train_spearman_ttft_uncached_prompt', float('nan')):.2f}"
            )
        else:
            print(f"{r['model']:>18} {r['provider']} req={r['requests']:>6} {w}")


if __name__ == "__main__":
    main()
