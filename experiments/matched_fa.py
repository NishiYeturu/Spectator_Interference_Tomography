"""The primary comparison at matched realized false-alarm rates (post hoc, a sensitivity analysis).

    python -m experiments.matched_fa

The registered comparison gives SIT-forecast and SIT-level the same false-alarm target (per-run
tracking at alpha = 0.05) but not the same realized rate: on TEST their rates differ a little,
and a detector that alarms more often can catch more episodes early for that reason alone. This
check removes that difference. For each stratum it shifts each detector's tracked threshold by
the constant that makes the realized rate on the stratum's normal TEST windows equal for both:
the mean of their registered realized rates ("matched_mean", which keeps the operating point
near the registered one) or exactly 5% ("matched_nominal"). This is an oracle (it uses TEST
labels), so it is a check of the comparison, not a detector anyone could deploy. It recomputes the
alarms, and rescores every eligible episode with the library's own
``sit.metrics.evaluate_alarms``. Everything else is the registered pipeline's output
(``windows.parquet`` and ``episodes.csv`` of each TEST run). Sources: Campaign B and the four
production traces with TEST windows on file. Output: ``results/remediation/matched_fa.json``.

Limits (from the final AI review pass): the shifted margin score - threshold ignores windows in
which the registered tracker had a score above its threshold but raised no alarm (1,342 of
15,552 windows of one sparse FreeInference stratum); there the matched rules alarm, which turned
that stratum's single episode from detected by neither forecaster to detected by both without
changing any discordant count. "Exactly 5%" cannot be reached in strata with very few normal
windows (one FreeInference stratum has 14).
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from experiments.data import REPO
from experiments.dependence import cp_upper
from sit.labels import Episode, WindowClass
from sit.metrics import evaluate_alarms

RES = REPO / "results"
SOURCES = {
    "Campaign B": (RES / "testbed-b", 15.0),
    "FreeInference": (RES / "production" / "freeinference" / "test", 300.0),
    "BurstGPT": (RES / "production" / "burstgpt" / "test", 300.0),
    "Coding agent": (RES / "production" / "ghcp" / "test", 15.0),
    "One-year trace": (RES / "production" / "chutes" / "test", 300.0),
}
H, ALPHA, METHODS = 4, 0.05, ("sit-forecast", "sit-level")


def _dirs(root: Path) -> list[Path]:
    if (root / "windows.parquet").exists():
        return [root]
    return sorted(p for p in root.iterdir() if (p / "windows.parquet").exists())


def _mcnemar(f: np.ndarray, lv: np.ndarray) -> dict[str, float]:
    from scipy.stats import binomtest

    b, c = int((f & ~lv).sum()), int((~f & lv).sum())
    p = binomtest(b, b + c, 0.5).pvalue if b + c else 1.0
    return {"n": len(f), "only_forecast": b, "only_level": c, "mcnemar_p": float(p),
            "recall_forecast": float(f.mean()), "recall_level": float(lv.mean()),
            "upper95_p_only_forecast": cp_upper(b, len(f))}  # fmt: skip


KINDS = ("registered", "matched_mean", "matched_nominal")


def _alarms_at(margin: np.ndarray, normal: np.ndarray, rate: float) -> np.ndarray:
    """Alarms after the constant shift that makes the realized rate on normal windows ``rate``."""
    ok = normal & np.isfinite(margin)
    shift = float(np.quantile(margin[ok], 1 - rate, method="higher")) if ok.any() else 0.0
    out: np.ndarray = np.nan_to_num(margin, nan=-np.inf) > shift
    return out


def source(root: Path, width: float) -> dict[str, object]:
    early = {k: {m: [] for m in METHODS} for k in KINDS}  # type: dict[str, dict[str, list[bool]]]
    realized = {k: {m: [] for m in METHODS} for k in KINDS}  # type: dict[str, dict[str, list[float]]]
    for d in _dirs(root):
        w = pd.read_parquet(d / "windows.parquet")
        w = w[(w["rule"] == "track") & np.isclose(w["alpha"], ALPHA) & (w["seed"] == 0)]
        ep = pd.read_csv(d / "episodes.csv")
        ep = ep[(ep["rule"] == "track") & np.isclose(ep["alpha"], ALPHA) & (ep["seed"] == 0)]
        g = {m: w[w["method"] == m].sort_values(["run_id", "index"]) for m in METHODS}
        margin = {m: (g[m]["score"] - g[m]["threshold"]).to_numpy(float) for m in METHODS}
        normal = {m: (g[m]["class"] == WindowClass.NORMAL).to_numpy() for m in METHODS}
        reg = {m: g[m]["alarm"].to_numpy(bool) for m in METHODS}
        # matched_mean: both at the mean of their registered realized rates in this stratum, so
        # the operating point stays near the registered one; matched_nominal: both at ALPHA.
        mean_rate = float(np.mean([reg[m][normal[m]].mean() for m in METHODS]))
        for meth in METHODS:
            alarms = {"registered": reg[meth],
                      "matched_mean": _alarms_at(margin[meth], normal[meth], mean_rate),
                      "matched_nominal": _alarms_at(margin[meth], normal[meth], ALPHA)}  # fmt: skip
            for kind, alarm_all in alarms.items():
                realized[kind][meth].append(float(alarm_all[normal[meth]].mean()))
                g2 = g[meth].assign(a=alarm_all)
                for run_id, gr in g2.groupby("run_id", sort=True):
                    er = ep[(ep["method"] == meth) & (ep["run_id"] == run_id)]
                    eps = [Episode(onset=int(r.onset), end=int(r.end), eligible=bool(r.eligible))
                           for r in er.itertuples()]  # fmt: skip
                    if not eps:
                        continue
                    _, res = evaluate_alarms(
                        gr["a"].to_numpy(), gr["class"].to_numpy(), eps, H, width
                    )
                    if kind == "registered":  # the rescoring must reproduce the registered flags
                        assert [e.early for e in res] == list(er["early"].astype(bool)), run_id
                    early[kind][meth] += [
                        e.early for e, x in zip(res, eps, strict=True) if x.eligible
                    ]
    out: dict[str, object] = {}
    for kind in KINDS:
        f, lv = (np.array(early[kind][m], dtype=bool) for m in METHODS)
        out[kind] = _mcnemar(f, lv) | {
            "realized_fa_forecast_by_stratum": realized[kind]["sit-forecast"],
            "realized_fa_level_by_stratum": realized[kind]["sit-level"],
        }
    return out


def complete(root: Path) -> bool:
    """A production TEST run is read only once it has finished (its summary is written last);
    Campaign B's results are complete by construction."""
    return (
        root.exists()
        and bool(_dirs(root))
        and ((root / "summary.json").exists() or root.name == "testbed-b")
    )


def main() -> None:
    res: dict[str, object] = {"post_hoc": True, "target": ALPHA}
    for name, (root, width) in SOURCES.items():
        if not complete(root):
            continue
        res[name] = r = source(root, width)
        line = [f"{name}:"]
        for kind in KINDS:
            k = r[kind]  # type: ignore[index]
            line.append(f"{kind} {k['only_forecast']}/{k['only_level']} of {k['n']} "
                        f"(p {k['mcnemar_p']:.2f}, bound {100 * k['upper95_p_only_forecast']:.1f})")  # fmt: skip
        print("; ".join(line))
    out = RES / "remediation" / "matched_fa.json"
    out.write_text(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
