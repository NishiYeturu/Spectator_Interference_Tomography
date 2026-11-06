"""Campaign B: the registered evaluation and hypotheses HB1-HB5 (docs/PROTOCOL_B.md).

    python -m experiments.campaign_b            # after the last TEST run, once
    python -m experiments.campaign_b --stage analysis   # re-run the analysis of saved results

Stage ``evaluate`` runs the unchanged testbed pipeline on ``data/testbed/campaign-2026-11b``
(``experiments.run_eval.testbed``) at the primary SLO rule and the registered sensitivity rules
(80th and 95th percentile, and three times the quiet-window median), writing
``results/testbed-b*``. Stage ``analysis`` computes, from those files only:

- HB1: chained false-alarm rate per detector and alpha with a run-level bootstrap interval, and
  whether it is within 3 points (``calibration.csv``);
- HB2 and HB2-equivalence: exact McNemar of SIT-forecast against SIT-level on eligible TEST
  episodes under per-run tracking at alpha = 0.05, the one-sided 95% upper bound on P(only
  SIT-forecast), the first-episode-per-run versions, and a 2000-resample run bootstrap of the
  recall difference (``equivalence.json``, ``paired.csv``);
- HB2-lead and HB3: Wilcoxon on leads, Holm-corrected McNemar against every detector, AUROC;
- HB4: for each injected disturbance with four clean windows before it, which of the p95 and
  the spread first exceeds its own normal 95th percentile; sign test overall and by ramp
  (0-15 s against 30-60 s) (``hb4.csv``, ``hb4.json``);
- HB5: alarm decisions of SIT-forecast at alpha = 0.05 replayed with DDSketch window quantiles
  (1% relative accuracy) instead of exact ones (``hb5.json``).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import binomtest

from experiments.data import REPO, WIDTH_S, load_campaign
from experiments.evaluate import Splits, fit, make_calibrator, slo_rule
from experiments.production import analyze as an
from experiments.registry import BY_NAME
from sit.detector import Detector
from sit.records import to_windows

ROOT = REPO / "data" / "testbed" / "campaign-2026-11b"
RESULTS = REPO / "results"
NAMES = {"train": "train", "cal_a": "cal_a", "cal_b": "cal_b", "test": "test"}


def evaluate(root: Path = ROOT) -> None:
    from experiments.run_eval import testbed

    testbed(out="testbed-b", root=root)
    for q, tag in ((0.8, "slo80"), (0.95, "slo95")):
        testbed(slo_q=q, alphas=(0.05,), out=f"testbed-b-{tag}", root=root)
    runs = load_campaign(root, on_excluded="skip")
    splits = Splits.from_runs(runs, NAMES)
    quiet = []
    for r in splits.train:
        p95 = r.series.quantile(0.95)
        t0 = np.arange(len(p95)) * WIDTH_S
        inside = np.zeros(len(p95), dtype=bool)
        for e in r.episodes:
            inside |= (t0 + WIDTH_S > float(e["start"])) & (t0 < float(e["end"]))
        quiet.append(p95[(r.series.n >= 20) & ~inside])
    slo3 = 3.0 * float(np.nanmedian(np.concatenate(quiet)))
    testbed(alphas=(0.05,), out="testbed-b-quiet3", root=root, slo_s=slo3,
            slo_source="3 x median p95 of TRAIN windows away from any disturbance "
            "(PROTOCOL_B section 5 sensitivity)")  # fmt: skip


def _ramps(root: Path, runs) -> dict[tuple[str, int], float]:  # type: ignore[no-untyped-def]
    """Ramp duration of each logged disturbance, keyed by (run, onset window)."""
    out = {}
    for r in runs:
        t0 = float(r.extra["t_load_start"]) + 150.0
        for line in (root / r.run_id / "interference.jsonl").read_text().splitlines():
            ev = json.loads(line)
            if ev["event"] == "start":
                k0 = int(np.floor((float(ev["wall"]) - t0) / WIDTH_S))
                out[(r.run_id, k0)] = float(ev["ramp_s"])
    return out


def hb4(root: Path, out: Path) -> dict[str, object]:
    from experiments.event_study import first_summary, injection_profiles

    runs = load_campaign(root, on_excluded="skip")
    splits = Splits.from_runs(runs, NAMES)
    slo = slo_rule(splits.train)
    _, first = injection_profiles(splits.test, slo)
    ramp = _ramps(root, splits.test)
    first["ramp_s"] = [
        ramp.get((r, int(o)), np.nan) for r, o in zip(first["run_id"], first["onset"], strict=True)
    ]
    first.to_csv(out / "hb4.csv", index=False)
    res: dict[str, object] = {"all": first_summary(first, "campaign-b")}
    for name, sel in (("ramp_0_15", first["ramp_s"] <= 15), ("ramp_30_60", first["ramp_s"] >= 30)):
        res[name] = first_summary(first[sel], name)
    return res


def hb5(root: Path) -> dict[str, object]:
    runs = load_campaign(root, on_excluded="skip")
    splits = Splits.from_runs(runs, NAMES)
    slo = slo_rule(splits.train)
    chosen = json.loads((RESULTS / "testbed-b" / "meta.json").read_text())["chosen"]
    method = BY_NAME["sit-forecast"]
    model = fit(method, chosen["sit-forecast"], splits.train, slo, seed=0)
    cal = make_calibrator("track", 0.05, method, model, splits, slo)
    from experiments.data import read_testbed_requests

    n = diff = 0
    for r in splits.test:
        obs, man = read_testbed_requests(root / r.run_id)
        t0 = float(man["t_load_start"]) + 150.0
        t1 = float(man["t_load_start"]) + float(man["duration_s"])
        rec = pd.DataFrame({"request_id": np.arange(len(obs)).astype(str), "t_start": obs["t_obs"] - obs["ttft"],
                            "t_obs": obs["t_obs"], "latency_s": obs["ttft"], "latency_type": "ttft",
                            "service": "", "deployment": "", "status": "ok", "origin": "b", "session": ""})  # fmt: skip
        sk = to_windows(rec, WIDTH_S, t0=t0, t1=t1, method="sketch")
        a = [d.alarm for d in Detector(model, cal, slo=slo, n_min=20, horizon=4).run(r.series)]
        b = [d.alarm for d in Detector(model, cal, slo=slo, n_min=20, horizon=4).run(sk)]
        m = min(len(a), len(b))
        n += m
        diff += int(np.sum(np.asarray(a[:m]) != np.asarray(b[:m])))
    return {"windows": n, "decisions_differing": diff, "share": diff / max(n, 1),
            "hb5_holds": bool(diff / max(n, 1) <= 0.01)}  # fmt: skip


def analysis(root: Path = ROOT) -> None:
    out = RESULTS / "testbed-b"
    ep = pd.read_csv(out / "episodes.csv")
    runs = pd.read_csv(out / "runs.csv")
    prim = an._primary(ep)
    others = [m for m in prim["method"].unique() if m != an.REF]
    an.paired_comparisons(prim, an.REF, others).to_csv(out / "paired.csv", index=False)
    firsts = an.first_per_run(prim[prim["method"] == an.REF]).set_index(["run_id", "onset"]).index
    is_first = prim.set_index(["run_id", "onset"]).index.isin(firsts)
    eq = {"pooled": an.equivalence(prim), "first_episode_per_run": an.equivalence(prim[is_first])}
    d = eq["pooled"]
    if d.get("n"):
        k = int(d["only_forecast"]) + int(d["only_level"])
        d["binom_p"] = binomtest(int(d["only_forecast"]), k).pvalue if k else 1.0
    (out / "equivalence.json").write_text(json.dumps(eq, indent=1, default=float))
    # Not registered in PROTOCOL_B (added after the production review): the design effect of
    # clustering by run, beside the registered first-episode-per-run analysis.
    (out / "robustness.json").write_text(
        json.dumps(an.robustness(ep, prim), indent=1, default=float)
    )
    an.calibration(runs).to_csv(out / "calibration.csv", index=False)
    wins = out / "windows.parquet"
    if wins.exists():
        an.auroc(pd.read_parquet(wins)).to_csv(out / "auroc.csv", index=False)
    (out / "hb4.json").write_text(json.dumps(hb4(root, out), indent=1, default=float))
    (out / "hb5.json").write_text(json.dumps(hb5(root), indent=1, default=float))
    print(json.dumps(eq, indent=1, default=float))


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--stage", choices=["all", "evaluate", "analysis"], default="all")
    a = ap.parse_args()
    if a.stage in ("all", "evaluate"):
        evaluate()
    if a.stage in ("all", "analysis"):
        analysis()


if __name__ == "__main__":
    main()
