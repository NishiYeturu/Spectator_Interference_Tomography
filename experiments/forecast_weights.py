"""How much does the fitted SIT-forecast rely on the spread? (exploratory, deviation D3 item 9)

    python -m experiments.forecast_weights

Refits SIT-forecast exactly as the evaluation did (the same TRAIN runs in the same order, the
SLO rule, the configuration chosen on CAL-A, read from ``results/<dataset>/meta.json``; the script
checks that the SLO and the TRAIN set match the evaluation's) and reports its standardized ridge
coefficients: the share of the coefficient vector's squared norm on spread features, and the
correlation between the current level and spread features on the rows the forecaster was fit on.
A strong correlation means the spread mostly re-measures the level, which is what the efficiency
analysis predicts for a proportional slowdown. Only TRAIN runs are read. Output:
``results/summary/forecast_weights.csv``.
"""

from __future__ import annotations

import argparse
import json
import os
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from experiments.data import REPO, TESTBED_DIR, Run, load_campaign, load_rcaeval_case
from experiments.evaluate import fit, slo_rule
from experiments.registry import BY_NAME
from sit.features import feature_matrix
from sit.models import SITForecast, horizon_max_target

RESULTS = REPO / "results"


def _rcaeval_dir() -> Path:
    return Path(os.environ.get("SIT_RCAEVAL_DIR", str(REPO / "data" / "external" / "rcaeval")))


def _fit_rows(model: SITForecast, train: list[Run]) -> np.ndarray:
    """The feature rows ``SITForecast.fit`` used: finite features and a finite target."""
    level_cfg = replace(model.features, use_level=True, use_spread=False, lags=1)
    rows = []
    for r in train:
        x = feature_matrix(r.series, model.features)
        level = feature_matrix(r.series, level_cfg)[:, 0]
        raw = np.where(r.series.n >= model.features.n_min, level, np.nan)
        y = horizon_max_target(raw, model.horizon)
        rows.append(x[np.all(np.isfinite(x), axis=1) & np.isfinite(y)])
    return np.vstack(rows)


def weights(
    train: list[Run], chosen: dict[str, Any], dataset: str, expected_slo: float | None = None
) -> list[dict[str, Any]]:
    slo = slo_rule(train)
    if expected_slo is not None and not np.isclose(slo, expected_slo, rtol=1e-12, atol=0.0):
        raise RuntimeError(f"{dataset}: SLO {slo} differs from the evaluation's {expected_slo}")
    model = fit(BY_NAME["sit-forecast"], chosen, train, slo, seed=0)
    assert isinstance(model, SITForecast)
    coef = model.coefficients
    w2 = {k: v * v for k, v in coef.items()}
    total = sum(w2.values())
    spread_share = sum(v for k, v in w2.items() if k.startswith("spread")) / total
    x = _fit_rows(model, train)
    names = model.features.names()
    lv, sp = x[:, names.index("level_lag0")], x[:, names.index("spread_lag0")]
    corr = float(np.corrcoef(lv, sp)[0, 1])
    rows = [
        {
            "dataset": dataset,
            "feature": k,
            "coef": v,
            "spread_share_sq": spread_share,
            "corr_level_spread": corr,
            "fit_rows": len(x),
            "config": json.dumps(chosen, sort_keys=True),
        }
        for k, v in coef.items()
    ]
    return rows


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.parse_args()
    rows: list[dict[str, Any]] = []
    tb_meta = RESULTS / "testbed" / "meta.json"
    if tb_meta.exists() and (TESTBED_DIR / "campaign.json").exists():
        meta = json.loads(tb_meta.read_text())
        train = load_campaign(TESTBED_DIR, splits={"train"})
        if [r.run_id for r in train] != meta["splits"]["train"]:
            raise RuntimeError("TRAIN runs differ from the evaluation's (meta.json)")
        rows += weights(
            train, meta["chosen"]["sit-forecast"], "testbed-conv", float(meta["slo_conv_s"])
        )
    rc_meta = RESULTS / "rcaeval" / "meta.json"
    root = _rcaeval_dir()
    if rc_meta.exists() and (root / "cases.parquet").exists():
        meta = json.loads(rc_meta.read_text())
        cases = pd.read_parquet(root / "cases.parquet")
        for system in ("ob", "tt"):
            if system not in meta:
                continue
            sub = cases[(cases["suite"] == "RE2") & (cases["system"] == system)]
            # Same TRAIN cases in the same (time) order as experiments/run_eval.rcaeval.
            tr = sub[sub["repetition"] == 1].sort_values(["time_start", "case"])
            names = [c for c in tr["case"] if (root / c / "traces.parquet").exists()]
            if len(names) != int(meta[system]["n_cases"]["train"]):
                raise RuntimeError(f"rcaeval-{system}: TRAIN cases differ from the evaluation's")
            train = [load_rcaeval_case(root / c, "train", system) for c in names]
            rows += weights(
                train,
                meta[system]["chosen"]["sit-forecast"],
                f"rcaeval-{system}",
                float(meta[system]["slo_s"]),
            )
    if not rows:
        print("no evaluation results")
        return
    out = pd.DataFrame(rows)
    (RESULTS / "summary").mkdir(parents=True, exist_ok=True)
    out.to_csv(RESULTS / "summary" / "forecast_weights.csv", index=False)
    print(
        out.groupby("dataset")[["spread_share_sq", "corr_level_spread", "fit_rows"]]
        .first()
        .round(3)
        .to_string()
    )


if __name__ == "__main__":
    main()
