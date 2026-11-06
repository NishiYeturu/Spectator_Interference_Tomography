"""Independent recomputation of the registered production-trace results from the raw data.

    nice -n 19 python -B -m experiments.reverify.production              # fi, ghcp, bg, gentd26
    nice -n 19 python -B -m experiments.reverify.production fi bg        # a subset (about 25 s
                                                                         # and 2.4 GB for all)

Written for the v2 audit from the protocol documents (``docs/PROTOCOL_P.md`` with its deviation
log, ``docs/PROTOCOL_P2.md``, ``docs/PROTOCOL_P3.md``, ``docs/PROTOCOL.md`` section 2 and
``docs/GUARANTEE.md`` section 1), without the repository's adapters, windowing, labelling, metric
or statistics code: it imports only NumPy, pandas, SciPy and PyArrow. For every registered TEST
stratum of FreeInference (300 s windows), the coding-agent trace (15 s, Models A and B) and
BurstGPT (300 s) it

1. rebuilds, from the raw request tables, every day's window series (count and p95), the SLO from
   TRAIN, breach windows, window classes, episodes (merge gap H = 4) and their eligibility, and
   compares them with the committed ``windows.parquet`` (p95, n, class), ``episodes.csv``
   (onset, end, eligible) and ``meta.json`` (SLO, per-split counts, run lists);
2. takes the detectors' committed per-window alarms from ``windows.parquet`` (it does not re-fit
   any detector) and recomputes each eligible episode's early detection (an alarm in the H windows
   before onset) for SIT-forecast and SIT-level under per-run tracking at alpha = 0.05 (the
   registered HP2 setting, ``PRIMARY`` in ``experiments/production/analyze.py``) and under chained
   tracking, the paired 2x2 counts, early recall, the exact two-sided McNemar p, the one-sided 95%
   Clopper-Pearson upper bound on P(only SIT-forecast detects), the first-episode-per-day and
   per-stratum (Holm) versions, the Wilcoxon test on leads and the Kish design-effect bounds;
3. compares each with ``paired.csv``, ``equivalence.json``, ``robustness.json``,
   ``calibration.csv`` (alpha = 0.05 rows) and the FI*, GH* and BG* macros of
   ``paper/generated/numbers_v2.tex``;
4. checks the registered development tables of the three protocols (determined windows, episodes
   and eligible episodes of TRAIN, CAL-A and CAL-B, the printed SLOs, the TEST traffic column)
   against the same raw data;

and, exploratory only, recomputes the GenTD26 headline numbers (``results/production/gentd26/
summary.json``) from the committed ``windows_300s.csv`` and from the raw files.

Conventions the protocols leave unstated are taken from the repository's code and listed in
``CONVENTIONS`` (written to the output with the file each one comes from). Output:
``results/reverify/production.json``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from scipy import stats

REPO = Path(__file__).resolve().parents[2]
EXT = REPO / "data" / "external"
PROD = REPO / "results" / "production"
OUT = REPO / "results" / "reverify" / "production.json"
MACRO_FILE = REPO / "paper" / "generated" / "numbers_v2.tex"

H = 4  # horizon and episode merge gap, in windows (PROTOCOL.md section 2)
N_MIN = 20  # a window is determined with at least this many observations
Q_WINDOW, Q_SLO = 0.95, 0.90
MARGIN = 0.10  # HP2-equivalence margin
ALPHA = 0.05  # primary alpha
FORECAST, LEVEL = "sit-forecast", "sit-level"
PRIMARY_RULE, CHAIN_RULE = "track", "track-chain"  # per-run (HP2) and chained tracking
NORMAL, PRE, IN_BREACH, UNDET, UNLAB = 0, 1, 2, 3, 4  # integer codes of src/sit/labels.py
DAY_S = 86400
TOL = 1e-9  # relative tolerance reported beside exact equality for real numbers

CONVENTIONS: dict[str, list[dict[str, str]]] = {
    "all": [
        {
            "what": "Window grid: half-open windows [t0 + k*w, t0 + (k+1)*w), a fixed grid of "
            "86400/w windows per run starting at the run's day boundary; empty windows "
            "kept (n = 0, p95 undefined).",
            "source": "src/sit/windows.py windows_from_requests (t0, t1 = t0 + 86400 from each adapter)",
        },
        {
            "what": "Integer class codes 0 normal, 1 pre-breach, 2 in-breach, 3 undetermined, "
            "4 unlabeled; 'unlabeled' = determined, not in breach, no breach in the next H "
            "windows, but some of them undetermined or past the end of the day.",
            "source": "src/sit/labels.py WindowClass, window_classes",
        },
        {
            "what": "Episode merging: two runs of breach windows are one episode when fewer than "
            "H = 4 non-breach windows separate them (gap of 0-3 windows merges, 4 does "
            "not). The protocol says only 'merge gap = H' and defers to labels.py.",
            "source": "src/sit/labels.py episodes",
        },
        {
            "what": "SLO quantile: NumPy linear interpolation (type 7) over the pooled p95 of "
            "determined TRAIN windows of all TRAIN days.",
            "source": "experiments/evaluate.py slo_rule",
        },
        {
            "what": "Runs (days) without any determined window are dropped from every split.",
            "source": "adapters' stratum_runs (stated in PROTOCOL_P section 4.2 for FreeInference; "
            "taken from code for the other two traces; no TRAIN or TEST day of a "
            "registered stratum of the coding-agent trace is affected)",
        },
        {
            "what": "The registered 'per-run tracking at alpha = 0.05' is the committed rule "
            "'track' at alpha 0.05, seed 0 (chained tracking = 'track-chain'); its per-window "
            "alarms are the 'alarm' column of windows.parquet.",
            "source": "experiments/production/analyze.py PRIMARY; experiments/evaluate.py run_test",
        },
        {
            "what": "Exact McNemar p = min(1, 2 * BinomCDF(min(b, c); b + c, 1/2)), 1 when b + c = 0; "
            "one-sided CP upper bound = Beta^-1(0.95; k + 1, n - k), 1 when k = n; "
            "equivalence p = BinomCDF(k; n, 0.10).",
            "source": "experiments/stats.py mcnemar_exact; experiments/production/analyze.py cp_upper, equivalence",
        },
        {
            "what": "First episode per day = each stratum-day run's first eligible episode (not "
            "per calendar day across strata).",
            "source": "experiments/production/analyze.py first_per_run",
        },
        {
            "what": "Holm across strata covers the per-stratum McNemar p and the per-stratum "
            "equivalence p (binomial CDF at the margin); 'equivalence shown after Holm' "
            "means adjusted p < 0.05.",
            "source": "experiments/production/analyze.py main (PROTOCOL_P deviation P2 b)",
        },
        {
            "what": "Wilcoxon on leads of episodes both detect: zero differences dropped, normal "
            "approximation with tie correction, no continuity correction; p = 1 when every "
            "difference is zero.",
            "source": "experiments/stats.py wilcoxon_paired",
        },
        {
            "what": "Kish design effect: ANOVA intra-cluster correlation of the binary "
            "'only SIT-forecast' indicator (truncated at 0), deff = 1 + (sum m_i^2 / n - 1) "
            "* ICC, bound = Beta^-1(0.95; k/deff + 1, (n - k)/deff). Clusters: stratum-day, "
            "calendar day, and (coding agent) calendar day + UTC hour of onset pooled over "
            "strata.",
            "source": "experiments/production/analyze.py _design_effect, robustness",
        },
        {
            "what": "Bootstrap intervals (recall difference: 2000 resamples of runs; cluster "
            "bounds: 10000 resamples) are replicated with the repository's seed (0) and "
            "draw order, so they check arithmetic, not sampling variability.",
            "source": "experiments/stats.py cluster_bootstrap_recall_diff; analyze.py _cluster_upper",
        },
    ],
    "freeinference": [
        {
            "what": "Valid TTFT: ttft_ms present and >= 0 AND stream is true; other rows are errors "
            "(no latency) placed at start_ms for day assignment and request counts.",
            "source": "experiments/production/freeinference.py to_records",
        },
        {
            "what": "Window anchor: UTC midnight of the observation day (288 windows of 300 s).",
            "source": "experiments/production/freeinference.py stratum_runs",
        },
        {
            "what": "Split of a day = split of the release week whose file the day's rows come from "
            "(after the in-week filter every day belongs to one week).",
            "source": "experiments/production/freeinference.py stratum_runs",
        },
        {
            "what": "Times in ms are combined as start_ms + ttft_ms (here in exact integer ms; the "
            "code adds seconds as floats; no row is placed differently, checked).",
            "source": "experiments/production/freeinference.py to_records",
        },
    ],
    "ghcp": [
        {
            "what": "Valid latency: result == 'Success' AND status_code == 'OK' AND duration > 0; "
            "Success/OK calls with zero or missing duration are errors (the protocol names "
            "only Success and OK; effect quantified in 'literal_reading_effect').",
            "source": "experiments/production/ghcp.py to_records",
        },
        {
            "what": "t_obs = the converted table's t_obs (ISO timestamp truncated to microseconds, "
            "seconds since the epoch, UTC); calls outside 2026-06-01..06-07 dropped.",
            "source": "experiments/production/ghcp.py _ts, load",
        },
        {
            "what": "The registered TEST run reads the full conversion (calls_all) for every split, "
            "TRAIN included (P3 states placement 'whatever its archive'; that TRAIN comes "
            "from calls_all rather than the development conversion 'calls' is code; the "
            "SLO is identical either way, checked). Window anchor UTC midnight (5760 "
            "windows of 15 s).",
            "source": "experiments/production/run.py coding_agent; ghcp.py stratum_runs",
        },
    ],
    "burstgpt": [
        {
            "what": "Day 0 starts at the trace's first Timestamp (19,440,110 s), not at a multiple "
            "of 86,400 s; days and 300 s windows are anchored at t0 + d * 86400. (The "
            "registration's TEST traffic column was counted on the Timestamp-0 grid instead, "
            "110 s earlier: see protocol_development_tables; label-level effect of the "
            "anchor in day_anchor_sensitivity_labels_only.)",
            "source": "experiments/production/burstgpt.py read (t0 = Timestamp.min())",
        },
        {
            "what": "Observation time = Timestamp + Elapsed time (whole seconds) for rows with "
            "Response tokens > 0 (P2 implies completion time); failures (0 response "
            "tokens) are errors placed at Timestamp; submission day = floor((Timestamp - "
            "t0) / 86400).",
            "source": "experiments/production/burstgpt.py to_records, read",
        },
        {
            "what": "'A request completing after midnight stays in the split of its submission day' "
            "is implemented as: a request whose completion day lies in another split than "
            "its submission day is dropped from every run; completion days >= 110 dropped.",
            "source": "experiments/production/burstgpt.py stratum_runs",
        },
    ],
}


# --------------------------------------------------------------------------------------------
# Generic pieces: windows, labels, episodes, statistics
# --------------------------------------------------------------------------------------------


def window_stats(
    widx: np.ndarray, lat: np.ndarray, n_windows: int
) -> tuple[np.ndarray, np.ndarray]:
    """Count and p95 (Hyndman-Fan type 7, GUARANTEE.md section 1) of each window 0..n_windows-1."""
    n = np.bincount(widx, minlength=n_windows).astype(np.int64)
    if len(n) != n_windows:
        raise ValueError("window index outside the day")
    p95 = np.full(n_windows, np.nan)
    order = np.argsort(widx, kind="stable")
    vals = lat[order]
    edges = np.concatenate(([0], np.cumsum(n)))
    for k in np.flatnonzero(n):
        p95[k] = np.quantile(vals[edges[k] : edges[k + 1]], Q_WINDOW, method="linear")
    return n, p95


def build_runs(
    day: np.ndarray,
    widx: np.ndarray,
    lat: np.ndarray,
    ok: np.ndarray,
    n_windows: int,
    run_id: Callable[[int], str],
    split: Callable[[int], str],
) -> list[dict[str, Any]]:
    """One run per day present in ``day`` (all rows, errors included); days without a determined
    window are dropped. ``widx`` and ``lat`` are used for valid rows only."""
    runs = []
    order = np.argsort(day, kind="stable")
    day_s = day[order]
    uniq, starts = np.unique(day_s, return_index=True)
    ends = np.r_[starts[1:], len(day_s)]
    for d, a, b in zip(uniq, starts, ends, strict=True):
        rows = order[a:b]
        good = rows[ok[rows]]
        n, p95 = window_stats(widx[good], lat[good], n_windows)
        if not (n >= N_MIN).any():
            continue
        runs.append({"run_id": run_id(int(d)), "split": split(int(d)), "day": int(d), "n": n,
                     "p95": p95, "requests": int(b - a)})  # fmt: skip
    return runs


def slo_of(train: list[dict[str, Any]]) -> tuple[float, int]:
    vals = np.concatenate([r["p95"][r["n"] >= N_MIN] for r in train])
    return float(np.quantile(vals, Q_SLO, method="linear")), len(vals)


def episodes_of(det: np.ndarray, breach: np.ndarray) -> list[tuple[int, int, bool]]:
    """(onset, end, eligible): breach runs merged across fewer than H non-breach windows; eligible
    when the H windows before onset exist, are determined and are not in breach."""
    idx = np.flatnonzero(breach)
    if not len(idx):
        return []
    cut = np.flatnonzero(np.diff(idx) > 1)
    starts = np.r_[idx[0], idx[cut + 1]]
    ends = np.r_[idx[cut], idx[-1]]
    merged: list[list[int]] = []
    for s, e in zip(starts.tolist(), ends.tolist(), strict=True):
        if merged and s - merged[-1][1] - 1 < H:
            merged[-1][1] = e
        else:
            merged.append([s, e])
    out = []
    for s, e in merged:
        elig = s >= H and bool(det[s - H : s].all()) and not bool(breach[s - H : s].any())
        out.append((s, e, elig))
    return out


def label_run(n: np.ndarray, p95: np.ndarray, slo: float) -> dict[str, Any]:
    det = n >= N_MIN
    breach = det & (p95 > slo)
    t = len(n)
    pad_b = np.r_[breach, np.zeros(H, bool)]
    pad_d = np.r_[det, np.zeros(H, bool)]
    ahead_b = np.zeros(t, bool)
    ahead_d = np.ones(t, bool)
    for k in range(1, H + 1):
        ahead_b |= pad_b[k : k + t]
        ahead_d &= pad_d[k : k + t]
    cls = np.full(t, UNLAB, np.int64)
    clean = det & ~breach
    cls[clean & ahead_b] = PRE
    cls[clean & ~ahead_b & ahead_d] = NORMAL
    cls[breach] = IN_BREACH
    cls[~det] = UNDET
    return {"det": det, "breach": breach, "cls": cls, "episodes": episodes_of(det, breach)}


def mcnemar_p(b: int, c: int) -> float:
    d = b + c
    return 1.0 if d == 0 else float(min(1.0, 2.0 * stats.binom.cdf(min(b, c), d, 0.5)))


def cp_upper(k: float, n: float, level: float = 0.95) -> float:
    if n <= 0:
        return float("nan")
    return 1.0 if k >= n else float(stats.beta.ppf(level, k + 1, n - k))


def paired(f: np.ndarray, lv: np.ndarray) -> dict[str, Any]:
    f, lv = np.asarray(f, bool), np.asarray(lv, bool)
    n = len(f)
    of, ol = int((f & ~lv).sum()), int((~f & lv).sum())
    up = cp_upper(of, n)
    out = {
        "n": n, "both": int((f & lv).sum()), "only_forecast": of, "only_level": ol,
        "neither": int((~f & ~lv).sum()),
        "recall_forecast": float(f.mean()) if n else float("nan"),
        "recall_level": float(lv.mean()) if n else float("nan"),
        "mcnemar_p": mcnemar_p(of, ol),
        "upper95_p_only_forecast": up,
        "equivalence_shown": bool(up < MARGIN) if n else False,
        "equivalence_p": float(stats.binom.cdf(of, n, MARGIN)) if n else float("nan"),
    }  # fmt: skip
    # Cross-checks of the closed forms: SciPy's exact binomial test, and the bound's definition.
    d = of + ol
    out["_check_binomtest_p"] = float(stats.binomtest(of, d, 0.5).pvalue) if d else 1.0
    out["_check_cdf_at_bound"] = float(stats.binom.cdf(of, n, up)) if n and of < n else None
    return out


def holm(p: list[float]) -> list[float]:
    order = np.argsort(p)
    m = len(p)
    adj = [0.0] * m
    run = 0.0
    for rank, i in enumerate(order):
        run = max(run, (m - rank) * p[i])
        adj[i] = min(1.0, run)
    return adj


def wilcoxon_leads(a: np.ndarray, b: np.ndarray) -> dict[str, Any]:
    d = np.asarray(a, float) - np.asarray(b, float)
    if len(d) == 0 or np.all(d == 0):
        return {"n": len(d), "median_diff_s": 0.0 if len(d) else float("nan"), "p": 1.0}
    r = stats.wilcoxon(a, b, zero_method="wilcox", alternative="two-sided", method="approx")
    return {"n": len(d), "median_diff_s": float(np.median(d)), "p": float(r.pvalue)}


def design_effect(only: np.ndarray, cluster: np.ndarray) -> dict[str, Any]:
    g = pd.DataFrame({"y": only.astype(float), "c": cluster}).groupby("c")["y"]
    m, s = g.size().to_numpy(float), g.sum().to_numpy(float)
    n, k = float(m.sum()), len(m)
    out: dict[str, Any] = {"clusters": k, "largest_cluster_only_forecast": int(s.max()) if k else 0}
    if k < 2 or n <= k:
        return out | {"icc": float("nan"), "design_effect": float("nan"), "n_eff": float("nan"),
                      "design_effect_upper95": float("nan")}  # fmt: skip
    ybar = s.sum() / n
    msb = float((m * (s / m - ybar) ** 2).sum()) / (k - 1)
    msw = float((s - s**2 / m).sum()) / (n - k)
    m0 = (n - float((m**2).sum()) / n) / (k - 1)
    den = msb + (m0 - 1) * msw
    icc = max(0.0, (msb - msw) / den) if den > 0 else 0.0
    deff = 1.0 + (float((m**2).sum()) / n - 1.0) * icc
    kk = float(only.sum())
    out.update({"icc": icc, "design_effect": deff, "n_eff": n / deff,
                "design_effect_upper95": cp_upper(kk / deff, n / deff)})  # fmt: skip
    return out


def cluster_boot_upper(only: np.ndarray, cluster: np.ndarray, n_boot: int = 10_000) -> float:
    """Replication of analyze.py _cluster_upper (same seed, draws and cluster order)."""
    g = pd.DataFrame({"y": only.astype(float), "c": cluster}).groupby("c")["y"]
    s, m = g.sum().to_numpy(float), g.size().to_numpy(float)
    idx = np.random.default_rng(0).integers(0, len(s), size=(n_boot, len(s)))
    return float(np.quantile(s[idx].sum(1) / m[idx].sum(1), 0.95))


def boot_recall_diff(run_ids: np.ndarray, f: np.ndarray, lv: np.ndarray) -> tuple[float, float]:
    """Replication of experiments/stats.py cluster_bootstrap_recall_diff (2000 resamples of runs,
    seed 0, runs in sorted order, one choice() call per resample)."""
    runs = np.array(sorted(set(run_ids.tolist())))
    pos = {r: i for i, r in enumerate(runs)}
    ri = np.array([pos[r] for r in run_ids])
    sf = np.bincount(ri, weights=f.astype(float), minlength=len(runs))
    sl = np.bincount(ri, weights=lv.astype(float), minlength=len(runs))
    sm = np.bincount(ri, minlength=len(runs)).astype(float)
    rng = np.random.default_rng(0)
    diffs = []
    for _ in range(2000):
        pick = rng.choice(np.arange(len(runs)), size=len(runs), replace=True)
        diffs.append(sf[pick].sum() / sm[pick].sum() - sl[pick].sum() / sm[pick].sum())
    lo, hi = np.percentile(diffs, [2.5, 97.5])
    return float(lo), float(hi)


def cmp(rec: Any, com: Any) -> dict[str, Any]:
    """One comparison record: recomputed, committed, match (exact for ints/bools/strings; real
    numbers: exact flag plus a relative tolerance of 1e-9)."""
    out: dict[str, Any] = {"recomputed": rec, "committed": com}
    if com is None:
        out["match"] = None
        return out
    if (
        isinstance(rec, (bool, np.bool_))
        or isinstance(com, (bool, np.bool_))
        or isinstance(rec, str)
    ):
        out["match"] = bool(rec == com)
        return out
    a, b = float(rec), float(com)
    if math.isnan(a) or math.isnan(b):
        out["match"] = math.isnan(a) and math.isnan(b)
        return out
    out["exact"] = a == b
    out["match"] = abs(a - b) <= TOL * max(1.0, abs(b))
    return out


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 22), b""):
            h.update(block)
    return h.hexdigest()


def check_digests(dataset: str, files: dict[str, Path]) -> dict[str, Any]:
    rec_file = REPO / "data" / "production" / dataset / "files.sha256"
    recorded = {}
    if rec_file.exists():
        for line in rec_file.read_text().splitlines():
            dg, name = line.split(maxsplit=1)
            recorded[name] = dg
    out = {}
    for name, p in files.items():
        dg = sha256(p)
        out[name] = {
            "sha256": dg,
            "recorded": recorded.get(name),
            "match": recorded.get(name) == dg,
        }
    return out


# --------------------------------------------------------------------------------------------
# Dataset loaders: raw rows -> runs per registered stratum (all splits)
# --------------------------------------------------------------------------------------------

FI_WEEKS = (
    "2026-05-17_2026-05-23", "2026-05-24_2026-05-30", "2026-05-31_2026-06-06",
    "2026-06-07_2026-06-13", "2026-06-14_2026-06-20", "2026-06-21_2026-06-27",
    "2026-06-28_2026-07-04", "2026-07-05_2026-07-11", "2026-07-12_2026-07-18",
    "2026-07-19_2026-07-25", "2026-07-26_2026-08-01", "2026-08-02_2026-08-08",
    "2026-08-09_2026-08-15", "2026-08-16_2026-08-22", "2026-08-23_2026-08-29",
    "2026-08-30_2026-09-05",
)  # fmt: skip
FI_STRATA = (("deepseek-v4-flash", "A"), ("glm-5.1", "B"), ("glm-5.2", "B"), ("minimax-m3", "C"))


def fi_split(week_no: int) -> str:  # PROTOCOL_P section 4.3: weeks 1-10, 11, 12, 13-16
    return (
        "train"
        if week_no <= 10
        else "cal_a"
        if week_no == 11
        else "cal_b"
        if week_no == 12
        else "test"
    )


def load_freeinference() -> tuple[dict[str, Any], dict[str, Any]]:
    root = EXT / "freeinference" / "requests_sit"
    files = {f"requests_sit/{w}.parquet": root / f"{w}.parquet" for w in FI_WEEKS}
    frames = []
    for i, w in enumerate(FI_WEEKS, start=1):
        t = pq.read_table(root / f"{w}.parquet",
                          columns=["session_id", "start_ms", "ttft_ms", "model", "provider", "stream"]
                          ).to_pandas()  # fmt: skip
        t["week_no"] = i
        frames.append(t)
    raw = pd.concat(frames, ignore_index=True)
    counts = {
        "requests": len(raw), "sessions": int(raw["session_id"].nunique()),
        "models": int(raw["model"].nunique()), "providers": int(raw["provider"].nunique()),
        "streaming": int(raw["stream"].fillna(False).astype(bool).sum()),
        "ttft_missing": int(raw["ttft_ms"].isna().sum()),
    }  # fmt: skip
    start = raw["start_ms"].to_numpy(np.int64)
    has = raw["ttft_ms"].notna().to_numpy()
    ttft = raw["ttft_ms"].fillna(0).to_numpy(np.int64)  # ms, integer
    ok = has & (ttft >= 0) & raw["stream"].fillna(False).astype(bool).to_numpy()
    t_obs = start + np.where(ok, ttft, 0)  # PROTOCOL_P section 2: TTFT observable at start + ttft
    week_no = raw["week_no"].to_numpy()
    # UTC days of each release week, in ms: [first day 00:00, last day + 1 day 00:00)
    wk0 = np.array(
        [0] + [int(pd.Timestamp(w.split("_")[0], tz="UTC").value // 10**6) for w in FI_WEEKS]
    )
    wk1 = np.array([0] + [int(pd.Timestamp(w.split("_")[1], tz="UTC").value // 10**6) + DAY_S * 1000
                          for w in FI_WEEKS])  # fmt: skip
    lo, hi = wk0[week_no], wk1[week_no]
    in_week = (t_obs >= lo) & (t_obs < hi)
    # Cross-check of the time arithmetic against the adapter's float seconds.
    tf = start / 1000.0 + np.where(ok, ttft / 1000.0, 0.0)
    width_ms = 300_000
    day = t_obs // (DAY_S * 1000)
    widx = (t_obs - day * DAY_S * 1000) // width_ms
    dayf = np.floor(tf / DAY_S).astype(np.int64)
    widxf = np.floor((tf - dayf * float(DAY_S)) / 300.0).astype(np.int64)
    inwf = (tf >= lo / 1000.0) & (tf < hi / 1000.0)
    lat = np.where(ok, ttft / 1000.0, np.nan)
    model = raw["model"].astype(str).to_numpy()
    prov = raw["provider"].astype(str).to_numpy()
    strata = {}
    for mdl, pv in FI_STRATA:
        tag = f"fi-{mdl}-{pv}"
        sel = (model == mdl) & (prov == pv)
        keep = sel & in_week
        idx = np.flatnonzero(keep)
        wk_of_day: dict[int, int] = {}
        for d, wn in zip(day[idx].tolist(), week_no[idx].tolist(), strict=True):
            if wk_of_day.setdefault(d, wn) != wn:
                raise ValueError(f"{tag}: day {d} holds rows of two release weeks")

        def rid(d: int, mdl: str = mdl, pv: str = pv) -> str:
            return f"{mdl}/{pv}/{pd.Timestamp(d * DAY_S, unit='s', tz='UTC').date()}"

        runs = build_runs(day[idx], widx[idx], lat[idx], ok[idx], 288, rid,
                          lambda d, m=wk_of_day: fi_split(m[d]))  # fmt: skip
        # PROTOCOL_P section 4 traffic column: TEST windows with >= 20 requests by start time
        # (all rows of the TEST weeks, UTC-anchored 300 s grid over the 28 TEST days).
        s0 = int(pd.Timestamp("2026-08-09", tz="UTC").value // 10**6)
        st_ms = start[sel & (week_no >= 13)]
        st_ms = st_ms[(st_ms >= s0) & (st_ms < s0 + 28 * DAY_S * 1000)]
        occ = int((np.bincount((st_ms - s0) // width_ms, minlength=8064) >= N_MIN).sum())
        strata[tag] = {
            "runs": runs,
            "width_s": 300.0,
            "test_occupancy_by_start": occ,
            "extra": {
                "requests_dropped_outside_release_week": int((sel & ~in_week).sum()),
                "float_vs_integer_time_placement_differences": int(
                    (sel & ((inwf != in_week) | (in_week & ((dayf != day) | (widxf != widx))))).sum()),
                "rows_exactly_on_a_window_boundary": int((keep & ok & (t_obs % width_ms == 0)).sum()),
            },
        }  # fmt: skip
    return {"strata": strata, "counts": counts}, check_digests("freeinference", files)


GH_DATES = tuple(f"2026-06-0{d}" for d in range(1, 8))
GH_SPLIT = {"2026-06-01": "train", "2026-06-02": "train", "2026-06-03": "cal_a",
            "2026-06-04": "cal_b", "2026-06-05": "test", "2026-06-06": "test", "2026-06-07": "test"}  # fmt: skip
GH_MODELS = ("Model A", "Model B")
GH_T0 = pd.Timestamp("2026-06-01", tz="UTC").timestamp()


def gh_read(sub: str, dates: tuple[str, ...], day_ranges: list[tuple[int, int]]) -> pd.DataFrame:
    """Models A and B, observed on the given day ranges (offsets from 2026-06-01, half-open)."""
    filt = [[("model", "in", list(GH_MODELS)), ("t_obs", ">=", GH_T0 + a * DAY_S),
             ("t_obs", "<", GH_T0 + b * DAY_S)] for a, b in day_ranges]  # fmt: skip
    frames = []
    for d in dates:
        p = EXT / "ghcp" / sub / f"date={d}.parquet"
        t = pq.read_table(p, columns=["t_obs", "latency_s", "model", "result", "status_code"],
                          filters=filt, read_dictionary=["model", "result", "status_code"])  # fmt: skip
        frames.append(t.to_pandas())
    return pd.concat(frames, ignore_index=True)


def gh_runs(calls: pd.DataFrame, literal: bool = False) -> dict[str, Any]:
    t_obs = calls["t_obs"].to_numpy(float)
    lat = calls["latency_s"].to_numpy(float)
    ok = (calls["result"].astype(str).to_numpy() == "Success") & (
        calls["status_code"].astype(str).to_numpy() == "OK"
    )
    ok &= np.isfinite(lat) & ((lat >= 0) if literal else (lat > 0))
    day = np.floor((t_obs - GH_T0) / DAY_S).astype(np.int64)
    widx = np.floor((t_obs - (GH_T0 + day * float(DAY_S))) / 15.0).astype(np.int64)
    model = calls["model"].astype(str).to_numpy()
    strata = {}
    for mdl in GH_MODELS:
        idx = np.flatnonzero(model == mdl)
        date = {d: GH_DATES[d] for d in range(7)}
        runs = build_runs(day[idx], widx[idx], lat[idx], ok[idx], 5760,
                          lambda d, mdl=mdl, date=date: f"{mdl}/{date[d]}",
                          lambda d, date=date: GH_SPLIT[date[d]])  # fmt: skip
        strata[f"ghcp-{mdl.replace(' ', '-')}"] = {"runs": runs, "width_s": 15.0, "extra": {
            "success_ok_calls_with_duration_le_0": int(
                ((calls["result"].astype(str).to_numpy()[idx] == "Success")
                 & (calls["status_code"].astype(str).to_numpy()[idx] == "OK")
                 & ~(lat[idx] > 0)).sum())}}  # fmt: skip
    return strata


def load_ghcp() -> tuple[dict[str, Any], dict[str, Any]]:
    # TRAIN (days 0-1) and TEST (days 4-6) by observation time, from every archive.
    calls = gh_read("calls_all", GH_DATES, [(0, 2), (4, 7)])
    strata = gh_runs(calls)
    literal = gh_runs(calls, literal=True)
    for tag in strata:
        strata[tag]["literal_runs"] = literal[tag]["runs"]
    # The development conversion (TEST-period calls removed), development days: the counts P3
    # section 3 registers, and whether the TEST run's SLO differs from the development one.
    dev = gh_runs(gh_read("calls", GH_DATES[:4], [(0, 4)]))
    for tag in strata:
        strata[tag]["dev_runs"] = dev[tag]["runs"]
        strata[tag]["dev_train_runs"] = [r for r in dev[tag]["runs"] if r["split"] == "train"]
    meta = {d: pq.ParquetFile(EXT / "ghcp" / "calls_all" / f"date={d}.parquet").metadata.num_rows
            for d in GH_DATES}  # fmt: skip
    counts = {"calls_all_rows": int(sum(meta.values())), "calls_all_rows_per_archive": meta,
              "loaded_rows_models_a_b_train_test_days": len(calls)}  # fmt: skip
    note = {
        "note": "the converted tables carry no recorded digest (data/production/ghcp/files.sha256 "
        "lists the seven archives); the archives were not re-converted here"
    }
    return {"strata": strata, "counts": counts}, note


BG_STRATA = (("ChatGPT", "API log"), ("GPT-4", "API log"))
BG_SPLITS = (("train", 0, 55), ("cal_a", 55, 66), ("cal_b", 66, 77), ("test", 77, 110))


def bg_split(d: int) -> str:
    for name, a, b in BG_SPLITS:
        if a <= d < b:
            return name
    return "outside"


def load_burstgpt() -> tuple[dict[str, Any], dict[str, Any]]:
    path = EXT / "burstgpt" / "BurstGPT_3.csv"
    raw = pd.read_csv(path, usecols=["Timestamp", "Elapsed time", "Model", "Response tokens", "Log Type"],
                      engine="pyarrow")  # fmt: skip
    ts = raw["Timestamp"].to_numpy(float)
    el = raw["Elapsed time"].to_numpy(float)
    ok = raw["Response tokens"].to_numpy() > 0
    t0 = float(ts.min())
    counts = {"rows": len(raw), "failures": int((~ok).sum()), "t0": t0,
              "zero_elapsed_share_of_successes": float((el[ok] == 0).mean()),
              "timestamps_monotone": bool(np.all(np.diff(ts) >= 0))}  # fmt: skip
    t_obs = ts + np.where(ok, el, 0.0)
    lat = np.where(ok, el, np.nan)
    model = raw["Model"].astype(str).to_numpy()
    logt = raw["Log Type"].astype(str).to_numpy()
    split_of = np.array([bg_split(d) for d in range(0, 112)])

    def strata_at(anchor: float) -> dict[str, Any]:
        sub_day = np.floor((ts - anchor) / DAY_S).astype(np.int64)
        obs_day = np.floor((t_obs - anchor) / DAY_S).astype(np.int64)
        widx = np.floor((t_obs - (anchor + obs_day * float(DAY_S))) / 300.0).astype(np.int64)
        keep = ((obs_day >= 0) & (obs_day < 110)
                & (split_of[np.clip(sub_day, 0, 111)] == split_of[np.clip(obs_day, 0, 111)]))  # fmt: skip
        out = {}
        for mdl, lt in BG_STRATA:
            sel = (model == mdl) & (logt == lt)
            idx = np.flatnonzero(sel & keep)
            runs = build_runs(obs_day[idx], widx[idx], lat[idx], ok[idx], 288,
                              lambda d, mdl=mdl, lt=lt: f"{mdl}/{lt}/day{d:03d}", bg_split)  # fmt: skip
            out[f"bg-{mdl}-{lt.split()[0]}"] = {"runs": runs, "width_s": 300.0, "extra": {
                "rows_dropped_split_boundary_or_after_day_109": int((sel & ~keep).sum())}}  # fmt: skip
        return out

    strata = strata_at(t0)
    # Sensitivity of the labels to the day anchor (not recomputable for the detectors): day 0
    # starting at the 86,400 s boundary before the first record ("calibrated to local time").
    midnight = math.floor(t0 / DAY_S) * float(DAY_S)
    for tag, st in strata_at(midnight).items():
        strata[tag]["alt_anchor_runs"] = st["runs"]
    # PROTOCOL_P2 section 3 traffic column: TEST windows (submission days 77-109) holding >= 20
    # submissions, all rows; on the Timestamp-0 grid bg_dev.py used, and on the analysis' grid.
    sub = np.floor((ts - t0) / DAY_S).astype(np.int64)
    for mdl, lt in BG_STRATA:
        tsel = ts[(model == mdl) & (logt == lt) & (sub >= 77)]
        occ = {}
        for grid, base in (("timestamp_zero_grid", 0.0), ("analysis_grid_first_record", t0)):
            _, c = np.unique(np.floor((tsel - base) / 300.0).astype(np.int64), return_counts=True)
            occ[grid] = int((c >= N_MIN).sum())
        strata[f"bg-{mdl}-{lt.split()[0]}"]["test_occupancy_by_submission"] = occ
    counts["alternative_anchor_s"] = midnight
    return {"strata": strata, "counts": counts}, check_digests("burstgpt", {"BurstGPT_3.csv": path})


# --------------------------------------------------------------------------------------------
# Per-stratum verification against the committed outputs
# --------------------------------------------------------------------------------------------


def split_counts(runs: list[dict[str, Any]], split: str) -> dict[str, int]:
    rs = [r for r in runs if r["split"] == split]
    return {"days": len(rs), "windows": int(sum(len(r["n"]) for r in rs)),
            "determined": int(sum(int((r["n"] >= N_MIN).sum()) for r in rs)),
            "requests": int(sum(r["requests"] for r in rs))}  # fmt: skip


def verify_stratum(
    tag: str, st: dict[str, Any], root: Path, splits_loaded: tuple[str, ...]
) -> dict[str, Any]:
    d = root / tag
    meta = json.loads((d / "meta.json").read_text())
    width = st["width_s"]
    runs = st["runs"]
    out: dict[str, Any] = {"width_s": cmp(width, meta["width_s"]),
                           "horizon_windows": cmp(H, meta["horizon_windows"]),
                           "n_min": cmp(N_MIN, meta["n_min"]), **st["extra"]}  # fmt: skip
    if "requests_dropped_outside_release_week" in st["extra"]:
        out["requests_dropped_outside_release_week"] = cmp(
            st["extra"]["requests_dropped_outside_release_week"],
            meta.get("requests_dropped_outside_release_week"),
        )
    train = [r for r in runs if r["split"] == "train"]
    test = [r for r in runs if r["split"] == "test"]
    slo, n_train = slo_of(train)
    out["slo_s"] = cmp(slo, meta["slo_s"]) | {"determined_train_windows": n_train}
    out["slo_sensitivity_s"] = {
        str(q): cmp(float(np.quantile(np.concatenate([r["p95"][r["n"] >= N_MIN] for r in train]), q)),
                    meta["sensitivity_slo_s"].get(str(q)))
        for q in (0.8, 0.95)}  # fmt: skip
    out["counts"] = {s: {k: cmp(v, meta["counts"][s][k]) for k, v in split_counts(runs, s).items()}
                     for s in splits_loaded}  # fmt: skip
    out["runs_by_split"] = {}
    for s in splits_loaded:
        mine_ids = [r["run_id"] for r in runs if r["split"] == s]
        out["runs_by_split"][s] = {
            "recomputed": len(mine_ids),
            "committed": len(meta["splits"][s]),
            "match": mine_ids == meta["splits"][s],
            "only_recomputed": sorted(set(mine_ids) - set(meta["splits"][s])),
            "only_committed": sorted(set(meta["splits"][s]) - set(mine_ids)),
        }
    # --- TEST windows ---------------------------------------------------------------------------
    lab = {r["run_id"]: label_run(r["n"], r["p95"], slo) for r in test}
    mine = pd.concat([pd.DataFrame({"run_id": r["run_id"], "index": np.arange(len(r["n"])), "n": r["n"],
                                    "p95": r["p95"], "class": lab[r["run_id"]]["cls"]}) for r in test],
                     ignore_index=True)  # fmt: skip
    win = pd.read_parquet(d / "windows.parquet",
                          columns=["method", "rule", "alpha", "seed", "run_id", "index", "alarm", "class", "p95", "n"])  # fmt: skip
    win = win[np.isclose(win["alpha"], ALPHA) & (win["seed"] == 0)]
    ref = win[(win["method"] == FORECAST) & (win["rule"] == PRIMARY_RULE)].sort_values(
        ["run_id", "index"]
    )
    # The committed table repeats the labels for every kept detector and rule: are they identical?
    combos = 0
    inconsistent = 0
    for _, g in win.groupby(["method", "rule"]):
        g = g.sort_values(["run_id", "index"])
        combos += 1
        same = (np.array_equal(g["run_id"].to_numpy(), ref["run_id"].to_numpy())
                and np.array_equal(g["index"].to_numpy(), ref["index"].to_numpy())
                and np.array_equal(g["n"].to_numpy(), ref["n"].to_numpy())
                and np.array_equal(g["class"].to_numpy(), ref["class"].to_numpy())
                and np.array_equal(g["p95"].to_numpy(), ref["p95"].to_numpy(), equal_nan=True))  # fmt: skip
        inconsistent += not same
    j = mine.merge(ref[["run_id", "index", "n", "p95", "class"]], on=["run_id", "index"], how="outer",
                   suffixes=("", "_c"), indicator=True)  # fmt: skip
    both = j["_merge"] == "both"
    jb = j[both]
    p_eq = (jb["p95"] == jb["p95_c"]) | (jb["p95"].isna() & jb["p95_c"].isna())
    pdiff = (jb["p95"] - jb["p95_c"]).abs()
    bad = jb[(jb["n"] != jb["n_c"]) | ~p_eq | (jb["class"] != jb["class_c"])]
    identical = int(((jb["n"] == jb["n_c"]) & p_eq & (jb["class"] == jb["class_c"])).sum())
    out["test_windows"] = {
        "windows": cmp(len(mine), len(ref)),
        "windows_identical_in_n_p95_class": {"recomputed": identical, "committed": len(ref),
                                             "match": identical == len(ref) == len(mine)},
        "only_recomputed": int((j["_merge"] == "left_only").sum()),
        "only_committed": int((j["_merge"] == "right_only").sum()),
        "n_mismatch": int((jb["n"] != jb["n_c"]).sum()),
        "p95_mismatch_exact": int((~p_eq).sum()),
        "p95_max_abs_diff": float(pdiff.max()) if pdiff.notna().any() else 0.0,
        "class_mismatch": int((jb["class"] != jb["class_c"]).sum()),
        "determined": cmp(int((mine["n"] >= N_MIN).sum()), int((ref["n"] >= N_MIN).sum())),
        "breach_windows": cmp(int((mine["class"] == IN_BREACH).sum()), int((ref["class"] == IN_BREACH).sum())),
        "normal_windows": cmp(int((mine["class"] == NORMAL).sum()), int((ref["class"] == NORMAL).sum())),
        "class_counts": {str(k): int(v) for k, v in mine["class"].value_counts().sort_index().items()},
        "committed_tables_consistent_across_detectors_and_rules": f"{combos - inconsistent} of {combos}",
        "first_mismatches": bad.head(10).to_dict("records"),
    }  # fmt: skip
    # --- episodes ---------------------------------------------------------------------------------
    ep_c = pd.read_csv(d / "episodes.csv",
                       usecols=["method", "rule", "alpha", "seed", "run_id", "onset", "end", "eligible", "early", "lead_s"])  # fmt: skip
    ep_c = ep_c[np.isclose(ep_c["alpha"], ALPHA) & (ep_c["seed"] == 0)]
    mine_ep = pd.DataFrame([(r, s, e, el) for r in lab for s, e, el in lab[r]["episodes"]],
                           columns=["run_id", "onset", "end", "eligible"])  # fmt: skip
    keys = ["run_id", "onset", "end", "eligible"]
    ref_ep = ep_c[(ep_c["method"] == FORECAST) & (ep_c["rule"] == PRIMARY_RULE)][keys]
    sm = set(map(tuple, mine_ep[keys].itertuples(index=False, name=None)))
    sc = set(map(tuple, ref_ep.itertuples(index=False, name=None)))
    groups_same = sum(set(map(tuple, g[keys].itertuples(index=False, name=None))) == sc
                      for _, g in ep_c.groupby(["method", "rule"]))  # fmt: skip
    out["episodes"] = {
        "episodes": cmp(len(mine_ep), len(ref_ep)),
        "eligible": cmp(int(mine_ep["eligible"].sum()), int(ref_ep["eligible"].sum())),
        "identical_onset_end_eligible": {"recomputed": len(sm & sc), "committed": len(sc), "match": sm == sc},
        "only_recomputed": sorted(sm - sc)[:10],
        "only_committed": sorted(sc - sm)[:10],
        "committed_episode_lists_identical_across_methods_and_rules_at_alpha_0.05":
            f"{groups_same} of {ep_c.groupby(['method', 'rule']).ngroups}",
    }  # fmt: skip
    # --- early detection from the committed alarms ------------------------------------------------
    alarms: dict[tuple[str, str], dict[str, np.ndarray]] = {}
    for (m, rl), g in win[win["method"].isin([FORECAST, LEVEL])].groupby(["method", "rule"]):
        g = g.sort_values(["run_id", "index"])
        alarms[(m, rl)] = {}
        for rid, gg in g.groupby("run_id"):
            if not np.array_equal(gg["index"].to_numpy(), np.arange(len(gg))):
                raise ValueError(f"{tag} {rid}: window indices not contiguous")
            alarms[(m, rl)][str(rid)] = gg["alarm"].to_numpy(bool)
    rows = []
    missing_alarms = sorted(set(lab) - set(alarms[(FORECAST, PRIMARY_RULE)]))
    if missing_alarms:
        out["runs_without_committed_alarms"] = missing_alarms
    for rid, lb in lab.items():
        if rid in missing_alarms:
            continue
        for s, e, el in lb["episodes"]:
            if not el:
                continue
            row: dict[str, Any] = {
                "stratum": tag,
                "run_id": rid,
                "onset": s,
                "end": e,
                "width_s": width,
            }
            for m, short in ((FORECAST, "f"), (LEVEL, "l")):
                for rl in (PRIMARY_RULE, CHAIN_RULE):
                    a = alarms[(m, rl)][rid][s - H : s]
                    hits = np.flatnonzero(a)
                    row[f"{short}_{rl}"] = bool(hits.size)
                    row[f"{short}_{rl}_lead_s"] = float((H - hits[0]) * width) if hits.size else 0.0
            rows.append(row)
    pe = pd.DataFrame(rows)
    early_check = {}
    for m, short in ((FORECAST, "f"), (LEVEL, "l")):
        for rl in (PRIMARY_RULE, CHAIN_RULE):
            c = ep_c[(ep_c["method"] == m) & (ep_c["rule"] == rl) & ep_c["eligible"]][
                ["run_id", "onset", "early", "lead_s"]
            ]
            jj = pe[["run_id", "onset", f"{short}_{rl}", f"{short}_{rl}_lead_s"]].merge(c, on=["run_id", "onset"], how="outer", indicator=True)  # fmt: skip
            jb2 = jj[jj["_merge"] == "both"]
            em = int((jb2[f"{short}_{rl}"] != jb2["early"]).sum())
            lm = int((jb2[f"{short}_{rl}_lead_s"] != jb2["lead_s"]).sum())
            um = int((jj["_merge"] != "both").sum())
            early_check[f"{m}/{rl}"] = {
                "recomputed": int(pe[f"{short}_{rl}"].sum()) if len(pe) else 0,  # early detections
                "committed": int(c["early"].sum()),
                "match": em == 0 and lm == 0 and um == 0,
                "eligible_episodes_compared": len(jb2),
                "unmatched": um,
                "early_mismatch_vs_episodes_csv": em,
                "lead_mismatch_vs_episodes_csv": lm,
            }
    out["early_detection_vs_episodes_csv"] = early_check
    # --- false-alarm rate at alpha 0.05 from the committed alarms on recomputed normal windows ----
    cal = pd.read_csv(root / "calibration.csv")
    cal = cal[(cal["dataset"] == tag) & np.isclose(cal["alpha"], ALPHA) & (cal["seed"] == 0)]
    fa = {}
    cls_of = mine.set_index(["run_id", "index"])["class"]
    for (m, rl), g in win.groupby(["method", "rule"]):
        g = g.set_index(["run_id", "index"])
        normal = cls_of.reindex(g.index).to_numpy() == NORMAL
        k, nn = int((g["alarm"].to_numpy(bool) & normal).sum()), int(normal.sum())
        row_c = cal[(cal["method"] == m) & (cal["rule"] == rl)]
        fa[f"{m}/{rl}"] = {
            "n_normal": cmp(nn, int(row_c["n_normal"].iloc[0]) if len(row_c) else None),
            "fa_rate": cmp(
                k / nn if nn else float("nan"),
                float(row_c["fa_rate"].iloc[0]) if len(row_c) else None,
            ),
        }
    out["false_alarm_rate_alpha_0.05"] = fa
    return {"result": out, "paired_rows": pe, "slo": slo, "labels": lab, "test": test}


# --------------------------------------------------------------------------------------------
# HP2 statistics (pooled, per stratum, first episode, dependence) and their comparisons
# --------------------------------------------------------------------------------------------

KEYS = ("n", "both", "only_forecast", "only_level", "neither", "recall_forecast", "recall_level",
        "mcnemar_p", "upper95_p_only_forecast", "equivalence_shown", "equivalence_p")  # fmt: skip


def cmp_eq(mine: dict[str, Any], com: dict[str, Any] | None) -> dict[str, Any]:
    com = com or {}
    return {k: cmp(mine[k], com.get(k)) for k in KEYS if k in mine} | {
        "_crosscheck_binomtest_p": mine.get("_check_binomtest_p"),
        "_crosscheck_binom_cdf_at_bound_(should_be_0.05)": mine.get("_check_cdf_at_bound"),
    }


def first_per_run(pe: pd.DataFrame) -> pd.DataFrame:
    return pe[pe["onset"] == pe.groupby(["stratum", "run_id"])["onset"].transform("min")]


def hp2(pe: pd.DataFrame, root: Path, hour_clusters: bool) -> dict[str, Any]:
    eq = json.loads((root / "equivalence.json").read_text())
    rob = json.loads((root / "robustness.json").read_text())
    pr = pd.read_csv(root / "paired.csv")
    pr = pr[pr["other"] == LEVEL].set_index("scope")
    f, lv = pe[f"f_{PRIMARY_RULE}"].to_numpy(bool), pe[f"l_{PRIMARY_RULE}"].to_numpy(bool)
    out: dict[str, Any] = {}
    pooled = paired(f, lv)
    out["pooled"] = cmp_eq(pooled, eq["pooled"])
    d = pooled["only_forecast"] + pooled["only_level"]
    out["pooled"]["discordant"] = cmp(d, eq["pooled"].get("discordant"))
    out["pooled"]["binom_p"] = cmp(float(stats.binomtest(pooled["only_forecast"], d).pvalue) if d else 1.0,
                                   eq["pooled"].get("binom_p"))  # fmt: skip
    fp = first_per_run(pe)
    first = paired(fp[f"f_{PRIMARY_RULE}"].to_numpy(bool), fp[f"l_{PRIMARY_RULE}"].to_numpy(bool))
    out["first_episode_per_day"] = cmp_eq(first, eq["first_episode_per_day"])
    per = {}
    tags = sorted(pe["stratum"].unique())
    for tag in tags:
        g = pe[pe["stratum"] == tag]
        per[tag] = paired(
            g[f"f_{PRIMARY_RULE}"].to_numpy(bool), g[f"l_{PRIMARY_RULE}"].to_numpy(bool)
        )
    # Holm runs over every stratum with episodes; one without an eligible episode enters with
    # p = 1 (as analyze.py does). In these data every analysed stratum has eligible episodes.
    absent = sorted(set(eq["per_stratum"]) - set(tags))
    mp = holm([per[t]["mcnemar_p"] for t in tags] + [1.0] * len(absent))[: len(tags)]
    ep_ = holm([per[t]["equivalence_p"] for t in tags] + [1.0] * len(absent))[: len(tags)]
    out["per_stratum"] = {}
    for t, a, b in zip(tags, mp, ep_, strict=True):
        c = eq["per_stratum"].get(t, {})
        out["per_stratum"][t] = cmp_eq(per[t], c) | {
            "mcnemar_p_holm_strata": cmp(a, c.get("mcnemar_p_holm_strata")),
            "equivalence_p_holm_strata": cmp(b, c.get("equivalence_p_holm_strata")),
            "equivalence_shown_holm": cmp(bool(b < 0.05), c.get("equivalence_shown_holm")),
        }
    missing = sorted(set(eq["per_stratum"]) - set(tags))
    if missing:
        out["per_stratum_committed_without_recomputed_episodes"] = missing
    # paired.csv rows of SIT-forecast against SIT-level (pooled and per stratum)
    out["paired_csv"] = {}
    for scope, g in [("pooled", pe), *[(t, pe[pe["stratum"] == t]) for t in tags]]:
        ff, ll = g[f"f_{PRIMARY_RULE}"].to_numpy(bool), g[f"l_{PRIMARY_RULE}"].to_numpy(bool)
        bth = ff & ll
        wx = wilcoxon_leads(
            g[f"f_{PRIMARY_RULE}_lead_s"].to_numpy()[bth],
            g[f"l_{PRIMARY_RULE}_lead_s"].to_numpy()[bth],
        )
        lo, hi = boot_recall_diff(g["run_id"].to_numpy(), ff, ll)
        c = pr.loc[scope] if scope in pr.index else None
        pp = paired(ff, ll)

        def cv(col: str, c: Any = c) -> Any:
            return None if c is None else c[col].item() if hasattr(c[col], "item") else c[col]

        out["paired_csv"][scope] = {
            "n_episodes": cmp(pp["n"], cv("n_episodes")),
            "recall_ref": cmp(pp["recall_forecast"], cv("recall_ref")),
            "recall_other": cmp(pp["recall_level"], cv("recall_other")),
            "recall_diff": cmp(pp["recall_forecast"] - pp["recall_level"], cv("recall_diff")),
            "mcnemar_only_a": cmp(pp["only_forecast"], cv("mcnemar_only_a")),
            "mcnemar_only_b": cmp(pp["only_level"], cv("mcnemar_only_b")),
            "mcnemar_both": cmp(pp["both"], cv("mcnemar_both")),
            "mcnemar_neither": cmp(pp["neither"], cv("mcnemar_neither")),
            "mcnemar_p": cmp(pp["mcnemar_p"], cv("mcnemar_p")),
            "lead_n_both": cmp(wx["n"], cv("lead_n_both")),
            "lead_median_diff_s": cmp(wx["median_diff_s"], cv("lead_median_diff_s")),
            "wilcoxon_p": cmp(wx["p"], cv("wilcoxon_p")),
            "diff_lo_bootstrap_replicated": cmp(lo, cv("diff_lo")),
            "diff_hi_bootstrap_replicated": cmp(hi, cv("diff_hi")),
        }
    # Dependence (post hoc for FreeInference and BurstGPT; hour clusters registered in P3)
    only = f & ~lv
    runs = pe["run_id"].to_numpy()
    days = np.array([r.rsplit("/", 1)[-1] for r in runs])
    clusters = [("stratum_day", runs), ("calendar_day", days)]
    if hour_clusters:
        hours = np.floor(pe["onset"].to_numpy() * pe["width_s"].to_numpy() / 3600.0).astype(int)
        clusters.append(
            ("utc_hour", np.array([f"{dd}T{h:02d}" for dd, h in zip(days, hours, strict=True)]))
        )
    out["robustness"] = {}
    dep = {}
    for name, cl in clusters:
        de = design_effect(only, cl)
        de["bootstrap_upper95"] = cluster_boot_upper(only, cl)
        dep[name] = de
        c = rob.get(f"cluster_{name}", {})
        out["robustness"][f"cluster_{name}"] = {k: cmp(v, c.get(k)) for k, v in de.items()}
    k, n = pooled["only_forecast"], pooled["n"]
    out["robustness"]["fragility"] = {
        "upper95": cmp(cp_upper(k, n), rob.get("fragility", {}).get("upper95")),
        "upper95_with_one_more_only_forecast": cmp(cp_upper(k + 1, n), rob.get("fragility", {}).get("upper95_with_one_more_only_forecast")),
    }  # fmt: skip
    fc, lc = pe[f"f_{CHAIN_RULE}"].to_numpy(bool), pe[f"l_{CHAIN_RULE}"].to_numpy(bool)
    chain = paired(fc, lc)
    out["robustness"]["chained_tracking"] = cmp_eq(chain, rob.get("chained_tracking"))
    chain_per = {t: paired(pe.loc[pe["stratum"] == t, f"f_{CHAIN_RULE}"].to_numpy(bool),
                           pe.loc[pe["stratum"] == t, f"l_{CHAIN_RULE}"].to_numpy(bool)) for t in tags}  # fmt: skip
    out["robustness"]["chained_tracking_per_stratum"] = {
        t: cmp_eq(chain_per[t], rob.get("chained_tracking_per_stratum", {}).get(t)) for t in tags
    }
    if hour_clusters:
        # Alternative reading of 'clustering by UTC hour': one cluster per stratum and hour
        # (the code pools both models' episodes of the same hour). Informational.
        alt = np.array(
            [f"{s}|{dd}T{h:02d}" for s, dd, h in zip(pe["stratum"], days, hours, strict=True)]
        )
        out["robustness"]["alternative_reading_hour_clusters_per_stratum"] = design_effect(
            only, alt
        )
        hb = dep["utc_hour"]["design_effect_upper95"]
        out["pooled"]["upper95_design_effect_utc_hour"] = cmp(
            hb, eq["pooled"].get("upper95_design_effect_utc_hour")
        )
        out["pooled"]["equivalence_shown_cp_and_hour_clusters"] = cmp(
            bool(pooled["upper95_p_only_forecast"] < MARGIN and hb < MARGIN),
            eq["pooled"].get("equivalence_shown_cp_and_hour_clusters"))  # fmt: skip
    values = {"pooled": pooled, "first": first, "per": per, "chain": chain, "chain_per": chain_per,
              "dep": dep, "pe": pe, "boot": {s: (out["paired_csv"][s]["diff_lo_bootstrap_replicated"]["recomputed"],
                                                 out["paired_csv"][s]["diff_hi_bootstrap_replicated"]["recomputed"])
                                             for s in out["paired_csv"]},
              "lead": {s: (out["paired_csv"][s]["lead_n_both"]["recomputed"], out["paired_csv"][s]["wilcoxon_p"]["recomputed"])
                       for s in out["paired_csv"]}}  # fmt: skip
    return {"result": out, "values": values}


# --------------------------------------------------------------------------------------------
# Paper macros
# --------------------------------------------------------------------------------------------


def read_macros() -> dict[str, str]:
    pat = re.compile(r"\\newcommand\{\\([A-Za-z]+)\}\{(.*)\}\s*$")
    out = {}
    for line in MACRO_FILE.read_text().splitlines():
        mm = pat.match(line)
        if mm:
            out[mm.group(1)] = mm.group(2)
    return out


def num(x: float, d: int = 1) -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "--"
    return f"{x:,.{d}f}".replace(",", "{,}")


def integer(x: float) -> str:
    return f"{round(float(x)):,}".replace(",", "{,}")


def pct(x: float, d: int = 1) -> str:
    return num(100.0 * x, d)


def pval(p: float) -> str:
    if p < 0.001:
        return "<0.001"
    if p < 0.01:
        return f"{p:.3f}"
    s = f"{p:.2f}"
    if p < 0.05 <= float(s):
        s = f"{p:.3f}"
    return s


def macros_for(prefix: str, v: dict[str, Any], extra: dict[str, str]) -> dict[str, str]:
    p, first, per, ch, dep = v["pooled"], v["first"], v["per"], v["chain"], v["dep"]
    m = {
        "Eligible": integer(p["n"]), "OnlyForecast": integer(p["only_forecast"]),
        "OnlyLevel": integer(p["only_level"]), "Both": integer(p["both"]),
        "RecallForecast": pct(p["recall_forecast"]), "RecallLevel": pct(p["recall_level"]),
        "McNemarP": pval(p["mcnemar_p"]), "Upper": pct(p["upper95_p_only_forecast"]),
        "EquivalenceShown": "shown" if p["equivalence_shown"] else "not shown",
        "FirstN": integer(first["n"]), "FirstUpper": pct(first["upper95_p_only_forecast"]),
        "Diff": pct(p["recall_forecast"] - p["recall_level"]),
        "DiffLo": pct(v["boot"]["pooled"][0]), "DiffHi": pct(v["boot"]["pooled"][1]),
        "LeadBoth": integer(v["lead"]["pooled"][0]), "LeadP": pval(v["lead"]["pooled"][1]),
        "EqP": pval(p["equivalence_p"]), "OneMore": pct(cp_upper(p["only_forecast"] + 1, p["n"])),
        "ChainOnlyForecast": integer(ch["only_forecast"]), "ChainOnlyLevel": integer(ch["only_level"]),
        "ChainRecallForecast": pct(ch["recall_forecast"]), "ChainRecallLevel": pct(ch["recall_level"]),
        "ChainUpper": pct(ch["upper95_p_only_forecast"]), "ChainP": pval(ch["mcnemar_p"]),
    }  # fmt: skip
    for key, mac in (("calendar_day", "Day"), ("stratum_day", "RunDay"), ("utc_hour", "Hour")):
        if key in dep:
            c = dep[key]
            m |= {"Deff" + mac: pct(c["design_effect_upper95"]), "Boot" + mac: pct(c["bootstrap_upper95"]),
                  "Icc" + mac: num(c["icc"], 2), "DesignEffect" + mac: num(c["design_effect"], 2),
                  "Clusters" + mac: integer(c["clusters"]),
                  "MaxCluster" + mac: integer(c["largest_cluster_only_forecast"])}  # fmt: skip
    with_n = {k: x for k, x in per.items() if x["n"]}
    dense = max(with_n, key=lambda k: with_n[k]["n"])
    eqp = holm([per[t]["equivalence_p"] for t in sorted(per)])
    m |= {"DenseEligible": integer(per[dense]["n"]), "DenseEqP": pval(per[dense]["equivalence_p"]),
          "DenseEqHolmP": pval(eqp[sorted(per).index(dense)]),
          "DenseUpper": pct(per[dense]["upper95_p_only_forecast"])}  # fmt: skip
    return {prefix + k: s for k, s in m.items()} | extra


def gh_extra(v: dict[str, Any], hb_shown: bool) -> dict[str, str]:
    out = {"GHEquivalenceDependence": "shown" if hb_shown else "not shown"}
    per, chp, pe = v["per"], v["chain_per"], v["pe"]
    mp = holm([per[t]["mcnemar_p"] for t in sorted(per)])
    weekend = 0
    for i, t in enumerate(sorted(per)):
        p = "GH" + t.split("-")[-1]
        x = per[t]
        out |= {p + "Eligible": integer(x["n"]), p + "Both": integer(x["both"]),
                p + "OnlyForecast": integer(x["only_forecast"]), p + "OnlyLevel": integer(x["only_level"]),
                p + "RecallForecast": pct(x["recall_forecast"]), p + "RecallLevel": pct(x["recall_level"]),
                p + "Upper": pct(x["upper95_p_only_forecast"]), p + "McNemarP": pval(x["mcnemar_p"]),
                p + "HolmP": pval(mp[i]), p + "LevelRecall": pct(x["recall_level"]),
                p + "LevelOnlyF": integer(x["only_forecast"]), p + "LevelOnlyOther": integer(x["only_level"]),
                p + "ChainOnlyForecast": integer(chp[t]["only_forecast"]),
                p + "ChainOnlyLevel": integer(chp[t]["only_level"]), p + "ChainP": pval(chp[t]["mcnemar_p"])}  # fmt: skip
        g = pe[pe["stratum"] == t]
        length_min = (g["end"] - g["onset"] + 1) * 15.0 / 60.0
        out[p + "MeanLenMin"] = num(length_min.mean(), 1)
        only = g[g[f"f_{PRIMARY_RULE}"] & ~g[f"l_{PRIMARY_RULE}"]]
        if len(only):
            out[p + "OnlyForecastTopDay"] = integer(only.groupby("run_id").size().max())
        for (a, b), mac in (((True, True), "Both"), ((True, False), "OnlyF"), ((False, True), "OnlyL"),
                            ((False, False), "Neither")):  # fmt: skip
            sel = g[(g[f"f_{PRIMARY_RULE}"] == a) & (g[f"l_{PRIMARY_RULE}"] == b)]
            if len(sel):
                out[p + mac + "Count"] = integer(len(sel))
                out[p + mac + "LenMin"] = num(
                    ((sel["end"] - sel["onset"] + 1) * 15.0 / 60.0).mean(), 1
                )
        weekend += int(g["run_id"].str.endswith(("2026-06-06", "2026-06-07")).sum())
    out["GHWeekendEligible"] = integer(weekend)
    return out


def fi_extra(v: dict[str, Any], counts: dict[str, Any]) -> dict[str, str]:
    pe = v["pe"]
    only = pe[pe[f"f_{PRIMARY_RULE}"] & ~pe[f"l_{PRIMARY_RULE}"]]
    return {"FIOnlyFCount": integer(len(only)),
            "FIOnlyFMeanWindows": num(float((only["end"] - only["onset"] + 1).mean()), 1),
            "FIRequests": integer(counts["requests"]), "FISessions": integer(counts["sessions"]),
            "FIModels": integer(counts["models"]), "FIProviders": integer(counts["providers"])}  # fmt: skip


def compare_macros(mine: dict[str, str], macros: dict[str, str]) -> dict[str, Any]:
    rows = {
        k: {"recomputed": s, "committed": macros.get(k), "match": macros.get(k) == s}
        for k, s in sorted(mine.items())
    }
    return {
        "compared": len(rows),
        "mismatched": [k for k, r in rows.items() if not r["match"]],
        "macros": rows,
    }


# --------------------------------------------------------------------------------------------
# Drivers
# --------------------------------------------------------------------------------------------


def run_dataset(name: str, loader: Callable[[], tuple[dict[str, Any], Any]], splits: tuple[str, ...],
                hour_clusters: bool, macros: dict[str, str]) -> dict[str, Any]:  # fmt: skip
    t0 = time.time()
    data, digests = loader()
    root = PROD / name / "test"
    res: dict[str, Any] = {"input_digests": digests, "counts": data["counts"], "strata": {}}
    pes = []
    keep: dict[str, Any] = {}
    for tag, st in data["strata"].items():
        v = verify_stratum(tag, st, root, splits)
        res["strata"][tag] = v["result"]
        keep[tag] = v
        if len(v["paired_rows"]):
            pes.append(v["paired_rows"])
    pe = pd.concat(pes, ignore_index=True)
    res["protocol_development_tables"] = dev_tables(name, data["strata"])
    h = hp2(pe, root, hour_clusters)
    res["hp2"] = h["result"]
    vals = h["values"]
    prefix = {"freeinference": "FI", "ghcp": "GH", "burstgpt": "BG"}[name]
    extra: dict[str, str] = {}
    if name == "ghcp":
        hb = vals["dep"]["utc_hour"]["design_effect_upper95"]
        extra = gh_extra(
            vals, bool(vals["pooled"]["upper95_p_only_forecast"] < MARGIN and hb < MARGIN)
        )
        extra["GHCalls"] = integer(data["counts"]["calls_all_rows"])
        # How much does the duration > 0 rule matter? (literal reading of P3: Success and OK only)
        lit = {}
        for tag, st in data["strata"].items():
            lr = st["literal_runs"]
            tr = [r for r in lr if r["split"] == "train"]
            slo_l, _ = slo_of(tr)
            te = {r["run_id"]: r for r in lr if r["split"] == "test"}
            base = {r["run_id"]: r for r in keep[tag]["test"]}
            nd = sum(int((te[k]["n"] != base[k]["n"]).sum()) for k in base)
            pdiff = sum(
                int(
                    (
                        ~(
                            (te[k]["p95"] == base[k]["p95"])
                            | (np.isnan(te[k]["p95"]) & np.isnan(base[k]["p95"]))
                        )
                    ).sum()
                )
                for k in base
            )
            ep_l = {
                (k, s, e, el)
                for k in te
                for s, e, el in label_run(te[k]["n"], te[k]["p95"], slo_l)["episodes"]
            }
            ep_b = {(k, s, e, el) for k in base for s, e, el in keep[tag]["labels"][k]["episodes"]}
            dev_slo, _ = slo_of(st["dev_train_runs"])
            lit[tag] = {"slo_s_literal": slo_l, "slo_s_registered": keep[tag]["slo"],
                        "test_windows_with_different_n": nd, "test_windows_with_different_p95": pdiff,
                        "episodes_changed": len(ep_l ^ ep_b),
                        "slo_s_from_development_conversion_calls": dev_slo}  # fmt: skip
        res["literal_reading_effect_and_dev_slo"] = lit
    elif name == "freeinference":
        extra = fi_extra(vals, data["counts"])
    elif name == "burstgpt":
        c = data["counts"]
        extra = {"BGRows": integer(c["rows"]), "BGFailures": integer(c["failures"]),
                 "BGZeroShare": pct(c["zero_elapsed_share_of_successes"], 0)}  # fmt: skip
        sens = {}
        for tag, st in data["strata"].items():
            row = {}
            for label, runs in (("registered_anchor_first_record", st["runs"]),
                                ("anchor_86400_boundary_110_s_earlier", st["alt_anchor_runs"])):  # fmt: skip
                slo_a, _ = slo_of([r for r in runs if r["split"] == "train"])
                te = [r for r in runs if r["split"] == "test"]
                labs = [label_run(r["n"], r["p95"], slo_a) for r in te]
                row[label] = {"slo_s": slo_a, "test_days": len(te),
                              "test_determined": int(sum(int((r["n"] >= N_MIN).sum()) for r in te)),
                              "test_breach_windows": int(sum(int(lb["breach"].sum()) for lb in labs)),
                              "test_episodes": int(sum(len(lb["episodes"]) for lb in labs)),
                              "test_eligible_episodes": int(sum(sum(e[2] for e in lb["episodes"]) for lb in labs))}  # fmt: skip
            sens[tag] = row
        res["day_anchor_sensitivity_labels_only"] = sens
    res["macros"] = compare_macros(macros_for(prefix, vals, extra), macros)
    res["design"] = DESIGN[name]
    flat = list(flatten(res))
    res["summary"] = {"comparisons": len(flat), "matched": sum(1 for _, m in flat if m is True),
                      "mismatched": [p for p, m in flat if m is False],
                      "not_comparable": [p for p, m in flat if m is None]}  # fmt: skip
    res["seconds"] = round(time.time() - t0, 1)
    return res


#: Registered development tables: determined windows, episodes and eligible episodes of TRAIN,
#: CAL-A and CAL-B with the TRAIN SLO, and the SLO rounded as printed (PROTOCOL_P section 4 table
#: and item 5; PROTOCOL_P2 section 3 table; PROTOCOL_P3 section 3, development conversion).
#: None = not stated in the protocol.
PROTOCOL_DEV = {
    "freeinference": {
        "fi-deepseek-v4-flash-A": {"slo": 47.9, "det": (767, 467, 762), "eps": (39, 8, 33), "elig": (5, 3, 15), "test_counts": 6284},
        "fi-glm-5.1-B": {"slo": 23.9, "det": (1452, 344, 265), "eps": (99, 15, 14), "elig": (4, 1, 2), "test_counts": 226},
        "fi-glm-5.2-B": {"slo": 30.4, "det": (902, 218, 275), "eps": (65, 8, 8), "elig": (4, 0, 2), "test_counts": 1047},
        "fi-minimax-m3-C": {"slo": 12.5, "det": (720, 108, 61), "eps": (58, 7, 6), "elig": (6, 0, 0), "test_counts": 419},
    },
    "burstgpt": {
        "bg-ChatGPT-API": {"slo": 44.0, "det": (6162, 281, 276), "eps": (99, 0, 0), "elig": (53, 0, 0), "test_counts": 2747},
        "bg-GPT-4-API": {"slo": 33.0, "det": (2708, 273, 95), "eps": (46, 0, 2), "elig": (3, 0, 1), "test_counts": 2793},
    },
    "ghcp": {
        "ghcp-Model-A": {"slo": 41.2, "det": (11333, 5642, 5582), "eps": (None, None, None), "elig": (668, 318, 254)},
        "ghcp-Model-B": {"slo": 33.8, "det": (10055, 5145, 5042), "eps": (None, None, None), "elig": (525, 262, 247)},
    },
}  # fmt: skip


def dev_tables(name: str, strata: dict[str, Any]) -> dict[str, Any]:
    out = {}
    for tag, st in strata.items():
        runs = st.get("dev_runs", st["runs"])  # coding agent: the development conversion
        reg = PROTOCOL_DEV[name][tag]
        slo, _ = slo_of([r for r in runs if r["split"] == "train"])
        row: dict[str, Any] = {"slo_s_rounded_0.1": cmp(round(slo, 1), reg["slo"])}
        for i, s in enumerate(("train", "cal_a", "cal_b")):
            rs = [r for r in runs if r["split"] == s]
            eps = [e for r in rs for e in label_run(r["n"], r["p95"], slo)["episodes"]]
            row[s] = {"determined": cmp(int(sum(int((r["n"] >= N_MIN).sum()) for r in rs)), reg["det"][i]),
                      "eligible": cmp(int(sum(e[2] for e in eps)), reg["elig"][i])}  # fmt: skip
            if reg["eps"][i] is not None:
                row[s]["episodes"] = cmp(len(eps), reg["eps"][i])
        if "test_occupancy_by_start" in st:  # FreeInference: by start time
            row["test_determined_by_request_counts"] = cmp(
                st["test_occupancy_by_start"], reg["test_counts"]
            )
        if "test_occupancy_by_submission" in st:  # BurstGPT: the grid matters
            occ = st["test_occupancy_by_submission"]
            row["test_determined_by_request_counts"] = cmp(
                occ["timestamp_zero_grid"], reg["test_counts"]
            ) | {
                "grid": "floor(Timestamp / 300), as experiments/production/bg_dev.py counted it",
                "on_the_registered_analysis_grid_(t0_anchored)": occ["analysis_grid_first_record"],
            }
        out[tag] = row
    return out


DESIGN = {
    "freeinference": {
        "latency": "TTFT measured at the gateway (PROTOCOL_P section 2)",
        "width_s": 300, "windows_per_day": 288, "horizon_windows": H, "n_min": N_MIN,
        "observation_time": "start_ms + ttft_ms (UTC); rows observed outside their release week's UTC days dropped",
        "runs": "UTC days of observation; splits by release week (TRAIN 1-10, CAL-A 11, CAL-B 12, TEST 13-16)",
        "determined": "at least 20 valid TTFTs in the window",
        "quantile": "window p95 by linear interpolation (Hyndman-Fan type 7, GUARANTEE.md section 1); SLO = q0.9 of determined TRAIN-window p95",
    },
    "ghcp": {
        "latency": "end-to-end LLM call duration (not TTFT), PROTOCOL_P3 section 1",
        "width_s": 15, "windows_per_day": 5760, "horizon_windows": H, "n_min": N_MIN,
        "observation_time": "the call's timestamp, read as its end (t_obs = timestamp)",
        "runs": "UTC days of observation; TRAIN 06-01/02, TEST 06-05/06/07 (CAL days not loaded)",
        "determined": "at least 20 successful calls in the window",
        "quantile": "as FreeInference",
    },
    "burstgpt": {
        "latency": "end-to-end, whole seconds (not TTFT), PROTOCOL_P2 section 2",
        "width_s": 300, "windows_per_day": 288, "horizon_windows": H, "n_min": N_MIN,
        "observation_time": "Timestamp + Elapsed time (completion)",
        "runs": "trace days by completion time, anchored at the first record; splits by submission day (TRAIN 0-54, CAL-A 55-65, CAL-B 66-76, TEST 77-109)",
        "determined": "at least 20 successful requests in the window",
        "quantile": "as FreeInference",
    },
}  # fmt: skip


def flatten(o: Any, path: str = "") -> Any:
    """(path, match) of every comparison record below ``o``."""
    if isinstance(o, dict):
        if "match" in o and "recomputed" in o:
            yield path, o["match"]
        for k, v in o.items():
            if k not in ("summary",):
                yield from flatten(v, f"{path}/{k}")
    elif isinstance(o, list):
        for i, v in enumerate(o):
            yield from flatten(v, f"{path}[{i}]")


# --------------------------------------------------------------------------------------------
# GenTD26 (exploratory): headline numbers from the committed windows and from the raw files
# --------------------------------------------------------------------------------------------

GT_SIGNALS = {
    "e2e": "pipeline_inference_data_anon", "inference": "model_predict_data_anon",
    "queue_rt": "queue_rt_raw_anon", "queue_size": "queue_size_raw_anon",
    "load": "pipeline_update_latency_anon", "gpu_duty": "pod_gpu_duty_cycle_anon",
    "gpu_mem": "pod_gpu_memory_used_bytes_anon", "pod_mem": "pod_memory_util_anon", "qps": "qps",
}  # fmt: skip


def gt_auroc(w: pd.DataFrame, slo: float, feats: list[str], lam: float = 1.0) -> dict[str, Any]:
    """Ridge forecaster of 'breach in the next H windows' fitted on the first 60% of windows
    (determined, not in breach), AUROC on the rest (gentd26.py ridge_auroc conventions)."""
    det = w["e2e_n"].to_numpy() >= N_MIN
    breach = det & (w["e2e_p95"].to_numpy() > slo)
    t = len(w)
    ahead = np.zeros(t, bool)
    for k in range(1, H + 1):
        ahead[: t - k] |= breach[k:]
    ahead[-H:] = False  # gentd26.py clears the last H labels (np.roll wrap guard), breach or not
    x = w[feats].ffill().fillna(0.0).to_numpy(float)
    ok = det & ~breach
    cut = int(0.6 * t)
    tr = ok & (np.arange(t) < cut)
    te = ok & (np.arange(t) >= cut)
    mu, sd = x[tr].mean(0), x[tr].std(0) + 1e-9
    a = np.c_[np.ones(t), (x - mu) / sd]
    beta = np.linalg.solve(a[tr].T @ a[tr] + lam * np.eye(a.shape[1]), a[tr].T @ ahead[tr])
    s = a @ beta
    pos, neg = s[te & ahead], s[te & ~ahead]
    if not len(pos) or not len(neg):
        return {"auroc": float("nan"), "n_pos": len(pos), "n_neg": len(neg)}
    # AUROC = P(pos > neg) + 0.5 P(tie), by direct pair counting
    au = ((pos[:, None] > neg[None, :]).sum() + 0.5 * (pos[:, None] == neg[None, :]).sum()) / (
        len(pos) * len(neg)
    )
    return {"auroc": float(au), "n_pos": len(pos), "n_neg": len(neg)}


def gt_windows_from_raw(width: float = 300.0) -> pd.DataFrame:
    raw = {k: pd.read_csv(EXT / "gentd26" / f"{v}.csv") for k, v in GT_SIGNALS.items()}
    t0 = min(float(f["timestamp_anon"].min()) for f in raw.values())
    t1 = max(float(f["timestamp_anon"].max()) for f in raw.values())
    nw = len(np.arange(t0, t1 + width, width)) - 1
    out = pd.DataFrame({"t_start": t0 + width * np.arange(nw)})
    for k in ("e2e", "inference", "queue_rt", "load"):
        f = raw[k]
        b = np.floor((f["timestamp_anon"].to_numpy(float) - t0) / width).astype(int)
        v = f["value"].to_numpy(float) / 1000.0
        n = np.bincount(b[b < nw], minlength=nw)
        out[f"{k}_n"] = n
        for q in (0.5, 0.75, 0.9, 0.95):
            col = np.full(nw, np.nan)
            for i in np.flatnonzero(n):
                col[i] = np.quantile(v[b == i], q)
            out[f"{k}_p{int(q * 100)}"] = col
    return out


def gt_tracker_fa(runs: list[dict[str, Any]], slo: float) -> tuple[int, int, int]:
    """GenTD26 request trace: static p95 score, delayed-feedback tracker (GUARANTEE.md G3:
    clip to [lo, hi] fixed from calibration +-50% of the span, start at the split-conformal
    threshold, tau += eta (alarm - alpha) on each normal label H windows later, eta = 0.02 B),
    chained over TEST days, pending labels reset per day (gentd26.py conventions)."""
    cal = np.sort(
        np.concatenate([r["p95"][r["cls"] == NORMAL] for r in runs if r["split"] == "cal"])
    )
    cal = cal[np.isfinite(cal)]
    if len(cal) < 5:
        return len(cal), 0, 0
    span = max(cal[-1] - cal[0], 1e-9)
    lo, hi = cal[0] - 0.5 * span, cal[-1] + 0.5 * span
    k = math.ceil((len(cal) + 1) * (1 - ALPHA))
    start = math.inf if k > len(cal) else float(cal[k - 1])
    tau = min(max(start, lo), hi)
    eta = 0.02 * (hi - lo)
    fa = nn = 0
    for r in (r for r in runs if r["split"] == "test"):
        pending: list[tuple[bool, int]] = []
        for i, sc in enumerate(r["p95"]):
            c = lo if math.isnan(sc) else min(max(sc, lo), hi)
            alarm = c > tau
            pending.append((alarm, int(r["cls"][i])))
            if len(pending) > H:
                a, cl = pending.pop(0)
                if cl == NORMAL:
                    tau += eta * ((1.0 if a else 0.0) - ALPHA)
            if r["cls"][i] == NORMAL:
                nn += 1
                fa += alarm
    return len(cal), nn, fa


def gentd26() -> dict[str, Any]:
    root = PROD / "gentd26"
    summ = json.loads((root / "summary.json").read_text())
    w = pd.read_csv(root / "windows_300s.csv")
    det = w["e2e_n"].to_numpy() >= N_MIN
    cut = int(0.6 * len(w))
    slo = float(np.quantile(w.loc[det & (np.arange(len(w)) < cut), "e2e_p95"], 0.9))
    lat = ["e2e_p95", "e2e_p50", "e2e_spread"]
    tel = ["queue_rt_p95", "queue_size_mean", "load_n", "gpu_duty_mean", "gpu_mem", "qps_mean"]
    out: dict[str, Any] = {"from_committed_windows_300s_csv": {
        "windows": cmp(len(w), summ["windows"]), "determined_windows": cmp(int(det.sum()), summ["determined_windows"]),
        "slo_s": cmp(slo, summ["slo_s"]),
        "e2e_spread_equals_p90_minus_p75": bool(np.allclose(w["e2e_spread"], w["e2e_p90"] - w["e2e_p75"], equal_nan=True)),
    }}  # fmt: skip
    for key, feats in (("auroc_latency_only", lat), ("auroc_latency_plus_telemetry", lat + tel),
                       ("auroc_telemetry_only", tel)):  # fmt: skip
        r = gt_auroc(w, slo, feats)
        out["from_committed_windows_300s_csv"][key] = {
            k: cmp(v, summ[key][k]) for k, v in r.items()
        }
    # Raw files: the latency windows (count and p95 of end-to-end samples) and the shape summary.
    rw = gt_windows_from_raw()
    jn = min(len(rw), len(w))
    out["from_raw"] = {
        "windows": cmp(len(rw), len(w)),
        "e2e_n_mismatch": int((rw["e2e_n"].to_numpy()[:jn] != w["e2e_n"].to_numpy()[:jn]).sum()),
        "e2e_p95_max_abs_diff": float(np.nanmax(np.abs(rw["e2e_p95"].to_numpy()[:jn] - w["e2e_p95"].to_numpy()[:jn]))),
        "e2e_p95_nan_pattern_equal": bool(np.array_equal(np.isnan(rw["e2e_p95"].to_numpy()[:jn]), np.isnan(w["e2e_p95"].to_numpy()[:jn]))),
    }  # fmt: skip
    for k in ("load", "inference", "e2e"):
        v = pd.read_csv(EXT / "gentd26" / f"{GT_SIGNALS[k]}.csv")["value"].to_numpy(float) / 1000.0
        q = np.quantile(v, [0.5, 0.75, 0.9, 0.95, 0.99])
        mine = {"n": len(v), "p50_s": q[0], "p95_s": q[3], "p99_s": q[4], "p95_over_p50": q[3] / q[0],
                "spread_over_p50": (q[2] - q[1]) / q[0]}  # fmt: skip
        out["from_raw"][f"shape_{k}"] = {
            kk: cmp(vv, summ["shape"][k][kk]) for kk, vv in mine.items()
        }
    # User-side request trace (exploratory per-run tracking calibration), from the raw file.
    r = pd.read_csv(
        EXT / "gentd26" / "lora_request_trace.csv",
        usecols=["gmt_create", "predict_status", "exec_time_seconds"],
    )
    r = r[r["predict_status"].isin(["SUCCEED", "FAILED"])]
    t = (pd.to_datetime(r["gmt_create"]) - pd.Timestamp("1970-01-01")).dt.total_seconds().to_numpy()
    okr = (r["predict_status"] == "SUCCEED").to_numpy()
    latr = r["exec_time_seconds"].to_numpy(float)
    t_obs = t + np.where(okr, latr, 0.0)
    day = np.floor(t_obs / DAY_S).astype(int)
    udays = np.unique(day)
    runs = []
    for i, d in enumerate(udays):
        sel = (day == d) & okr
        widx = np.floor((t_obs[sel] - d * DAY_S) / 3600.0).astype(np.int64)
        n, p95 = window_stats(widx, latr[sel], 24)
        sp = (
            "train"
            if i < int(0.5 * len(udays))
            else "cal"
            if i < int(0.65 * len(udays))
            else "test"
        )
        runs.append({"split": sp, "n": n, "p95": p95})
    slo_r = slo_of([x for x in runs if x["split"] == "train"])[0]
    for x in runs:
        x["cls"] = label_run(x["n"], x["p95"], slo_r)["cls"]
    ncal, nn, fa = gt_tracker_fa(runs, slo_r)
    rt = summ["request_trace"]
    out["from_raw"]["request_trace"] = {
        "requests": cmp(len(r), rt["requests"]), "failed": cmp(int((~okr).sum()), rt["failed"]),
        "days": cmp(len(udays), rt["days"]), "slo_s": cmp(slo_r, rt["slo_s"]),
        "cal_normal_windows": cmp(ncal, rt["cal_normal_windows"]),
        "test_normal_windows": cmp(nn, rt.get("test_normal_windows")),
        "chained_fa_rate": cmp(fa / max(nn, 1), rt.get("chained_fa_rate")),
    }  # fmt: skip
    out["conventions_from_code"] = [
        "Every number here is exploratory; the conventions are gentd26.py's: windows over the "
        "common anonymized clock from the earliest to the latest sample of the nine container "
        "files (300 s), container samples (not requests) as observations, p95 by linear "
        "interpolation of samples/1000, determined = at least 20 samples, SLO = q0.9 of "
        "determined-window p95 among the first 60% of windows; ridge (lambda = 1, intercept "
        "penalised, features forward-filled then 0, z-scored on the fitting part) predicting a "
        "breach within H windows, fitted on determined non-breach windows of the first 60%, "
        "AUROC on those of the rest (the last H windows' labels set to 'no breach ahead', as "
        "the code's np.roll guard does); request "
        "trace: gmt_create read as UTC, one run per UTC day of observation (all days kept), "
        "3600 s windows, days split 50/15/35% by index, tracker as in GUARANTEE.md G3.",
    ]
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    every = ["fi", "ghcp", "bg", "gentd26"]
    ap.add_argument("datasets", nargs="*", help=f"any of {every} (default: all)")
    a = ap.parse_args()
    a.datasets = a.datasets or every
    if set(a.datasets) - set(every):
        ap.error(f"unknown dataset(s) {sorted(set(a.datasets) - set(every))}; choose from {every}")
    macros = read_macros()
    res: dict[str, Any] = {}
    if OUT.exists():  # keep the other datasets' entries when a subset is re-run
        res = json.loads(OUT.read_text())
    res["about"] = {
        "script": "experiments/reverify/production.py",
        "rerun": "nice -n 19 python -B -m experiments.reverify.production",
        "not_recomputed": "detector scores and thresholds (the committed per-window alarms are used "
                          "as given); HP1 at alpha other than 0.05 (no per-window alarms are kept "
                          "for it); Holm over the nine HP3 comparisons (six detectors' alarms are not "
                          "kept per window); GenTD26 event study and lead-lag tables",
        "imports": "numpy, pandas, scipy, pyarrow only",
        "horizon_windows": H, "n_min": N_MIN, "window_quantile": "p95, linear interpolation (Hyndman-Fan type 7)",
        "slo_rule": "q0.9 (linear) of the p95 of determined TRAIN windows",
        "primary_comparison": "SIT-forecast vs SIT-level, rule 'track' (per-run tracking), alpha 0.05, seed 0",
        "match": "integers, booleans, strings: exact; reals: 'exact' flag plus |a-b| <= 1e-9 max(1,|b|)",
        "conventions_from_code": CONVENTIONS,
    }  # fmt: skip
    plan = {
        "fi": ("freeinference", load_freeinference, ("train", "cal_a", "cal_b", "test"), False),
        "ghcp": ("ghcp", load_ghcp, ("train", "test"), True),
        "bg": ("burstgpt", load_burstgpt, ("train", "cal_a", "cal_b", "test"), False),
    }
    for key in a.datasets:
        if key == "gentd26":
            g = gentd26()
            flat = list(flatten(g))
            g["summary"] = {"comparisons": len(flat), "matched": sum(1 for _, m in flat if m is True),
                            "mismatched": [p for p, m in flat if m is False],
                            "not_comparable": [p for p, m in flat if m is None]}  # fmt: skip
            res["gentd26"] = g
            print("gentd26 done", flush=True)
            continue
        name, loader, splits, hour = plan[key]
        res[name] = run_dataset(name, loader, splits, hour, macros)
        print(f"{name} done in {res[name]['seconds']} s", flush=True)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(strict(res), indent=1, allow_nan=False))
    print(f"wrote {OUT.relative_to(REPO)}")


def strict(o: Any) -> Any:
    """JSON-safe copy: NumPy scalars to Python, NaN and infinities to null, tuples to lists."""
    if isinstance(o, dict):
        return {str(k): strict(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [strict(v) for v in o]
    if hasattr(o, "item") and not isinstance(o, (str, bytes)):
        o = o.item()
    if isinstance(o, float) and not math.isfinite(o):
        return None
    if isinstance(o, (str, int, float, bool)) or o is None:
        return o
    return str(o)


if __name__ == "__main__":
    main()
