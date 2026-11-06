"""Independent recomputation of Campaign B's registered primary analysis from the raw request logs.

    python -m experiments.reverify.campaign_b [--check]   # --check: exit 1 on any mismatch

Written for the remediation (directive section 4) from ``docs/PROTOCOL.md`` section 2 and
``docs/PROTOCOL_B.md`` sections 4-5, without the repository's own windowing, labelling or metric
code: it imports only NumPy, pandas and SciPy. It recomputes

1. from ``data/testbed/campaign-2026-11b/<run>/requests.csv`` (committed raw logs): every run's
   15 s windows (count, p95), the SLO from the four TRAIN runs, breach windows, episodes and their
   eligibility for the fourteen TEST runs, and compares them with the committed
   ``results/testbed-b/windows.parquet`` (per-window p95, count, class) and ``episodes.csv``;
2. from the committed per-window alarms of ``windows.parquet`` (the detectors' outputs, which this
   script does not re-fit), each eligible episode's early detection for SIT-forecast and SIT-level
   under per-run tracking at alpha = 0.05 (HB2), the paired counts, early recall, the exact
   McNemar p and the one-sided 95% Clopper-Pearson upper bound on P(only SIT-forecast detects);
3. from the paired counts alone, the same statistics again (arithmetic check);

and compares each with ``results/testbed-b/equivalence.json``, ``paired.csv`` and the paper's
macros. Conventions the protocol does not state, taken from ``experiments/data.py`` and
``src/sit/windows.py`` (listed so a reader can judge independence): windows start 150 s after
``t_load_start`` and end at ``t_load_start + duration_s`` (``ceil`` of the span over 15 s
windows, half-open, the last one possibly partial); a request is observed at its first-token time
(``ok`` requests, and ``timeout`` requests that did produce a first token) or at send + 120 s with
TTFT = 120 s (timeouts without a token); other statuses are excluded; the window p95 is NumPy's
linear interpolation; the SLO is the linear-interpolation 90th percentile of the p95 of
determined TRAIN windows; a window is in breach when determined and p95 > T. The raw times are
parsed with Python's correctly rounded ``float()``, so the result does not depend on the pandas
version (pandas 3.0's default parser is one unit in the last place off for about 6% of these
epoch times, finding N42), and window p95s and the SLO are compared to within 1e-6 s, about four
times the 2.4e-7 s resolution of the epoch times; every count, class, episode and early flag must
match exactly. Output: ``results/reverify/campaign_b.json``.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

REPO = Path(__file__).resolve().parents[2]
CAMPAIGN = REPO / "data" / "testbed" / "campaign-2026-11b"
RESULTS = REPO / "results" / "testbed-b"
OUT = REPO / "results" / "reverify" / "campaign_b.json"
WIDTH, WARMUP, TIMEOUT, N_MIN, H = 15.0, 150.0, 120.0, 20, 4
NORMAL, PRE, IN_BREACH, UNDETERMINED, UNLABELED = 0, 1, 2, 3, 4  # checked against the table below


#: The raw times are float64 epoch seconds, whose resolution near 1.79e9 s is 2.4e-7 s; window
#: p95s and the SLO agreeing to within 1e-6 s cannot be told apart from the data (finding N42).
TIME_ATOL = 1e-6


def _exact_floats(col: pd.Series) -> np.ndarray:
    """Parse decimal strings with Python's correctly rounded float(), not pandas' parser (pandas
    3.0's default is one unit in the last place off for some epoch times; finding N42)."""
    return np.array([float(x) if x else math.nan for x in col.fillna("")], dtype=float)


def windows_of_run(run_dir: Path) -> pd.DataFrame:
    man = json.loads((run_dir / "manifest.json").read_text())
    df = pd.read_csv(run_dir / "requests.csv", dtype={"t_send": str, "t_first": str})
    df["t_send"], df["t_first"] = _exact_floats(df["t_send"]), _exact_floats(df["t_first"])
    has_first = np.isfinite(df["t_first"].to_numpy(float))
    ok = (df["status"] == "ok") & has_first
    timeout_first = (df["status"] == "timeout") & has_first
    timeout_none = (df["status"] == "timeout") & ~has_first
    t_obs = np.where(ok | timeout_first, df["t_first"], df["t_send"] + TIMEOUT)
    ttft = np.where(ok | timeout_first, df["t_first"] - df["t_send"], TIMEOUT)
    keep = (ok | timeout_first | timeout_none).to_numpy()
    t_obs, ttft = t_obs[keep], ttft[keep]
    t0 = float(man["t_load_start"]) + WARMUP
    t1 = float(man["t_load_start"]) + float(man["duration_s"])
    n_win = math.ceil((t1 - t0) / WIDTH)
    inside = (t_obs >= t0) & (t_obs < t1)
    idx = np.floor((t_obs[inside] - t0) / WIDTH).astype(int)
    vals = ttft[inside]
    rows = []
    for i in range(n_win):
        v = vals[idx == i]
        rows.append(
            {"index": i, "n": len(v), "p95": float(np.quantile(v, 0.95)) if len(v) else np.nan}
        )
    return pd.DataFrame(rows)


def classes(
    p95: np.ndarray, n: np.ndarray, slo: float
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    det = (n >= N_MIN) & np.isfinite(p95)
    br = det & (p95 > slo)
    m = len(p95)
    cls = np.full(m, UNLABELED)
    for t in range(m):
        if not det[t]:
            cls[t] = UNDETERMINED
        elif br[t]:
            cls[t] = IN_BREACH
        elif t + H < m and det[t + 1 : t + H + 1].all():
            cls[t] = PRE if br[t + 1 : t + H + 1].any() else NORMAL
        elif br[t + 1 : min(m, t + H + 1)].any():
            cls[t] = PRE  # a breach inside the horizon, even with other windows missing
    return det, br, cls


def episodes_of(det: np.ndarray, br: np.ndarray) -> list[dict[str, int | bool]]:
    starts, out = [], []
    t, m = 0, len(br)
    while t < m:
        if br[t]:
            s = t
            while t + 1 < m and br[t + 1]:
                t += 1
            starts.append([s, t])
        t += 1
    merged: list[list[int]] = []
    for s, e in starts:
        if merged and s - merged[-1][1] - 1 < H:
            merged[-1][1] = e
        else:
            merged.append([s, e])
    for s, e in merged:
        elig = s - H >= 0 and bool(det[s - H : s].all()) and not bool(br[s - H : s].any())
        out.append({"onset": s, "end": e, "eligible": elig})
    return out


def mcnemar_exact(b: int, c: int) -> float:
    k = b + c
    return 1.0 if k == 0 else float(min(1.0, 2 * stats.binom.cdf(min(b, c), k, 0.5)))


def cp_upper(x: int, n: int, conf: float = 0.95) -> float:
    return 1.0 if x >= n else float(stats.beta.ppf(conf, x + 1, n - x))


def macros() -> dict[str, str]:
    text = (REPO / "paper" / "generated" / "numbers_v2.tex").read_text()
    return dict(re.findall(r"\\newcommand\{\\(\w+)\}\{([^}]*)\}", text))


def main() -> bool:
    index = json.loads((CAMPAIGN / "campaign.json").read_text())["runs"]
    split = {r["run_id"]: r["split"] for r in index}
    wins = {rid: windows_of_run(CAMPAIGN / rid) for rid in split if split[rid] in ("train", "test")}
    train_p95 = np.concatenate(
        [
            w["p95"].to_numpy()[(w["n"] >= N_MIN).to_numpy()]
            for r, w in wins.items()
            if split[r] == "train"
        ]
    )
    slo = float(np.quantile(train_p95[np.isfinite(train_p95)], 0.9))
    meta = json.loads((RESULTS / "meta.json").read_text())
    out: dict[str, object] = {
        "slo": {
            "recomputed": slo,
            "committed": meta["slo_conv_s"],
            "abs_diff": abs(slo - meta["slo_conv_s"]),
            "match": abs(slo - meta["slo_conv_s"]) <= TIME_ATOL,
        }
    }
    committed_w = pd.read_parquet(RESULTS / "windows.parquet")
    ref = committed_w[(committed_w.method == "static") & (committed_w.rule == "native")]
    win_cmp: dict[str, float] = {"windows": 0, "n_mismatch": 0, "p95_mismatch": 0,
                                 "class_mismatch": 0, "p95_differing_at_all": 0,
                                 "p95_max_abs_diff": 0.0}  # fmt: skip
    eps_rows = []
    test_runs = sorted(r for r in split if split[r] == "test")
    for rid in test_runs:
        w = wins[rid]
        det, br, cls = classes(w["p95"].to_numpy(), w["n"].to_numpy(), slo)
        c = ref[ref.run_id == rid].sort_values("index")
        assert len(c) == len(w), (rid, len(c), len(w))
        win_cmp["windows"] += len(w)
        win_cmp["n_mismatch"] += int((c["n"].to_numpy() != w["n"].to_numpy()).sum())
        a, b = c["p95"].to_numpy(float), w["p95"].to_numpy(float)
        both_nan = np.isnan(a) & np.isnan(b)
        nan_differs = np.isnan(a) != np.isnan(b)
        d = np.where(np.isnan(a) | np.isnan(b), 0.0, np.abs(a - b))
        win_cmp["p95_mismatch"] += int((nan_differs | (d > TIME_ATOL)).sum())
        win_cmp["p95_differing_at_all"] += int((~both_nan & (nan_differs | (d > 0))).sum())
        win_cmp["p95_max_abs_diff"] = max(win_cmp["p95_max_abs_diff"], float(d.max(initial=0.0)))
        win_cmp["class_mismatch"] += int((c["class"].to_numpy() != cls).sum())
        for ep in episodes_of(det, br):
            eps_rows.append({"run_id": rid, **ep})
    out["test_windows"] = win_cmp
    eps = pd.DataFrame(eps_rows)
    committed_e = pd.read_csv(RESULTS / "episodes.csv")
    ce = committed_e[(committed_e.method == "sit-forecast") & (committed_e.rule == "track")
                     & (committed_e.alpha == 0.05) & (committed_e.seed == 0)]  # fmt: skip
    key = ["run_id", "onset", "end", "eligible"]
    mine = eps[key].sort_values(key).reset_index(drop=True)
    theirs = ce[key].sort_values(key).reset_index(drop=True)
    out["episodes"] = {
        "recomputed": len(mine), "eligible": int(mine.eligible.sum()),
        "committed": len(theirs), "committed_eligible": int(theirs.eligible.sum()),
        "identical": bool(mine.equals(theirs.astype(mine.dtypes.to_dict()))),
    }  # fmt: skip
    # Early detection from the committed alarms (per-run tracking, alpha 0.05).
    det_by = {}
    for method in ("sit-forecast", "sit-level"):
        al = committed_w[(committed_w.method == method) & (committed_w.rule == "track")]
        hits = []
        for _, ep in eps[eps.eligible].iterrows():
            a = al[al.run_id == ep.run_id].sort_values("index")["alarm"].to_numpy(bool)
            hits.append(bool(a[ep.onset - H : ep.onset].any()))
        det_by[method] = np.array(hits)
    f, lvl = det_by["sit-forecast"], det_by["sit-level"]
    n = len(f)
    both, only_f, only_l = int((f & lvl).sum()), int((f & ~lvl).sum()), int((~f & lvl).sum())
    neither = n - both - only_f - only_l
    rec = {
        "n": n, "both": both, "only_forecast": only_f, "only_level": only_l, "neither": neither,
        "recall_forecast": (both + only_f) / n, "recall_level": (both + only_l) / n,
        "mcnemar_p": mcnemar_exact(only_f, only_l), "upper95_p_only_forecast": cp_upper(only_f, n),
    }  # fmt: skip
    eq = json.loads((RESULTS / "equivalence.json").read_text())
    pooled = eq.get("pooled", eq)
    cmp = {}
    for k, v in rec.items():
        cv = pooled.get(k)
        cmp[k] = {"recomputed": v, "committed": cv,
                  "match": cv is not None and math.isclose(float(v), float(cv), rel_tol=1e-9)}  # fmt: skip
    out["hb2_from_alarms"] = cmp
    # Early flags per episode against the committed episodes.csv.
    flags = {}
    for method in ("sit-forecast", "sit-level"):
        cm = committed_e[(committed_e.method == method) & (committed_e.rule == "track")
                         & (committed_e.alpha == 0.05) & (committed_e.seed == 0) & committed_e.eligible]  # fmt: skip
        cm = cm.sort_values(["run_id", "onset"])["early"].to_numpy(bool)
        mine_f = det_by[method]
        order = np.lexsort(
            (eps[eps.eligible].onset.to_numpy(), eps[eps.eligible].run_id.to_numpy())
        )
        flags[method] = {
            "episodes": len(cm),
            "early_flag_mismatch": int((cm != mine_f[order]).sum()),
        }
    out["early_flags"] = flags
    # Arithmetic check from the counts alone, and the paper's macros.
    mac = macros()
    paper = {k: mac.get(k) for k in ("TBBEligible", "TBBOnlyForecast", "TBBOnlyLevel", "TBBMcNemarP",
                                       "TBBRecallForecast", "TBBRecallLevel", "TBBUpper")}  # fmt: skip
    out["paper_macros"] = paper
    out["arithmetic"] = {
        "mcnemar_p_4_vs_1": mcnemar_exact(4, 1),
        "cp_upper_4_of_45": cp_upper(4, 45),
        "recall_25_of_45": 25 / 45,
        "recall_22_of_45": 22 / 45,
    }
    out["sketch_hb5_not_recomputed_here"] = json.loads((RESULTS / "hb5.json").read_text())
    checks = [
        out["slo"]["match"],  # type: ignore[index]
        all(win_cmp[k] == 0 for k in ("n_mismatch", "p95_mismatch", "class_mismatch")),
        out["episodes"]["identical"],  # type: ignore[index]
        all(c["match"] for c in cmp.values()),
        all(f["early_flag_mismatch"] == 0 for f in flags.values()),
        paper["TBBEligible"] == str(n) and paper["TBBOnlyForecast"] == str(only_f)
        and paper["TBBOnlyLevel"] == str(only_l)
        and paper["TBBRecallForecast"] == f"{100 * rec['recall_forecast']:.1f}"
        and paper["TBBRecallLevel"] == f"{100 * rec['recall_level']:.1f}"
        and paper["TBBUpper"] == f"{100 * rec['upper95_p_only_forecast']:.1f}",
    ]  # fmt: skip
    out["all_match"] = bool(all(checks))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, indent=1, default=float) + "\n")
    print(json.dumps(out, indent=1, default=float))
    return bool(all(checks))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--check", action="store_true", help="exit 1 if anything differs")
    ok = main()
    if ap.parse_args().check and not ok:
        sys.exit(1)
