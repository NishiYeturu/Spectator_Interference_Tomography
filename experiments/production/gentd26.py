"""GenTD26 (diffusion-model serving trace, 2026): cross-workload study, exploratory throughout.

    python -m experiments.production.gentd26

Source: ``cluster-trace-v2026-GenAI`` of the public cluster-data repository at commit
``3858992ca41bf92082e6d6522ddf0bebd14e838b`` (``docs/DATASETS.md``; git object hashes pin the
files, and only the derived window tables are committed here), described in Lin et al., SoCC
2025. The trace is a
diffusion image-generation service, not LLM token generation; nothing here is TTFT evidence.

**What can be aligned** (verified on the files, not assumed):

- The container-level files (end-to-end pipeline latency, pure inference latency, queue time,
  queue size, model-loading latencies, GPU duty cycle, GPU memory, pod memory, QPS) share the
  anonymized ``timestamp_anon`` clock, sampled on a 57 s grid, and ``container_ip``; the README
  states that all of them use the same timestamp anonymization. They cover about 23 hours.
- ``lora_request_trace.csv`` (user-side requests, 23 days) has neither ``timestamp_anon`` nor
  ``container_ip`` and a different time base (shifted calendar dates). It **cannot be joined** to
  any telemetry and is analysed alone.
- ``data_trace_processed.csv`` has no timestamps at all and is not used.

Each container sample is one container's reported value at one scrape, not one request, so the
window quantiles below are quantiles over container samples. Analyses (all exploratory):

1. Distribution shape of loading, inference and end-to-end latency (cold start against steady
   state).
2. Lead-lag and an event study of end-to-end p95 breaches against latency spread, queueing, GPU
   and memory signals, with each signal's first exceedance of its own normal 95th percentile.
3. Incremental warning from telemetry (RQ4, an extension of SIT, not a replication): AUROC of
   pre-breach against normal windows for latency-only and latency-plus-telemetry ridge
   forecasters, fitted on the first 60% of windows and scored on the rest.
4. The user-side request trace: the delayed-feedback tracker's false-alarm calibration on
   request execution time (per-run tracking with one run per day).

Output: ``results/production/gentd26/summary.json`` and CSVs next to it.
"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
from scipy.stats import mannwhitneyu, spearmanr

from experiments.data import HORIZON, N_MIN, REPO, Run
from experiments.evaluate import labels
from sit.calibrate import DelayedQuantileTracker
from sit.labels import WindowClass
from sit.records import to_windows

RAW = REPO / "data" / "external" / "gentd26"
OUT = REPO / "results" / "production" / "gentd26"
WIDTH_S = 300.0
SIGNALS = {
    "e2e": "pipeline_inference_data_anon",
    "inference": "model_predict_data_anon",
    "queue_rt": "queue_rt_raw_anon",
    "queue_size": "queue_size_raw_anon",
    "load": "pipeline_update_latency_anon",
    "gpu_duty": "pod_gpu_duty_cycle_anon",
    "gpu_mem": "pod_gpu_memory_used_bytes_anon",
    "pod_mem": "pod_memory_util_anon",
    "qps": "qps",
}


def read(name: str) -> pd.DataFrame:
    df = pd.read_csv(RAW / f"{name}.csv")
    df["container_ip"] = df["container_ip"].replace({"NULL": np.nan, "None": np.nan})
    return df


def window_table(width: float = WIDTH_S) -> pd.DataFrame:
    """System-level windows over the common clock: quantiles of latency samples, telemetry means."""
    frames = {k: read(v) for k, v in SIGNALS.items()}
    t0 = min(float(f["timestamp_anon"].min()) for f in frames.values())
    t1 = max(float(f["timestamp_anon"].max()) for f in frames.values())
    edges = np.arange(t0, t1 + width, width)
    out = pd.DataFrame({"t_start": edges[:-1]})

    def bucket(df: pd.DataFrame) -> np.ndarray:
        return np.floor((df["timestamp_anon"].to_numpy(float) - t0) / width).astype(int)

    for k in ("e2e", "inference", "queue_rt", "load"):
        df = frames[k].assign(w=bucket(frames[k]))
        g = df.groupby("w")["value"]
        out[f"{k}_n"] = g.size().reindex(out.index, fill_value=0).to_numpy()
        for q in (0.5, 0.75, 0.9, 0.95):
            out[f"{k}_p{int(q * 100)}"] = g.quantile(q).reindex(out.index).to_numpy() / 1000.0
    for k in ("queue_size", "gpu_duty", "gpu_mem", "pod_mem"):
        df = frames[k].assign(w=bucket(frames[k]))
        out[f"{k}_mean"] = df.groupby("w")["value"].mean().reindex(out.index).to_numpy()
    q = frames["qps"].assign(w=bucket(frames["qps"]))
    # Sum over containers within a scrape, then the mean over the window's scrapes (README note).
    per_scrape = q.groupby(["w", "timestamp_anon"])["value"].sum().groupby("w").mean()
    out["qps_mean"] = per_scrape.reindex(out.index).to_numpy()
    out["e2e_spread"] = out["e2e_p90"] - out["e2e_p75"]
    out["gpu_mem"] = out.pop("gpu_mem_mean") / 2**30
    return out


def shape_summary() -> dict[str, dict[str, float]]:
    res = {}
    for k in ("load", "inference", "e2e"):
        v = read(SIGNALS[k])["value"].to_numpy(float) / 1000.0
        q = np.quantile(v, [0.5, 0.75, 0.9, 0.95, 0.99])
        res[k] = {
            "n": len(v),
            "p50_s": q[0],
            "p95_s": q[3],
            "p99_s": q[4],
            "p95_over_p50": q[3] / q[0],
            "spread_over_p50": (q[2] - q[1]) / q[0],
        }
    return res


def event_study(w: pd.DataFrame, slo: float, signals: list[str]) -> pd.DataFrame:
    det = w["e2e_n"].to_numpy() >= N_MIN
    p95 = w["e2e_p95"].to_numpy()
    breach = det & (p95 > slo)
    onsets = [i for i in range(HORIZON, len(w)) if breach[i] and not breach[i - 1]]
    normal = det & ~breach
    for k in range(1, HORIZON + 1):  # normal: no breach in the next H windows
        normal &= ~np.roll(breach, -k)
    rows = []
    for s in signals:
        x = w[s].to_numpy(float)
        ref = x[normal & np.isfinite(x)]
        if len(ref) < 10:
            continue
        thr = np.quantile(ref, 0.95)
        first = []
        for i in onsets:
            pre = x[i - HORIZON : i]
            hit = np.flatnonzero(np.isfinite(pre) & (pre > thr))
            first.append(HORIZON - hit[0] if len(hit) else 0)
        first_a = np.array(first)
        rows.append(
            {
                "signal": s,
                "onsets": len(onsets),
                "exceeded_before_onset": int((first_a > 0).sum()),
                "median_lead_windows_if_exceeded": float(np.median(first_a[first_a > 0]))
                if (first_a > 0).any()
                else np.nan,
                "normal_windows": len(ref),
            }
        )
    return pd.DataFrame(rows)


def lead_lag(w: pd.DataFrame, signals: list[str], max_lag: int = 6) -> pd.DataFrame:
    rows = []
    y = w["e2e_p95"]
    for s in signals:
        for lag in range(max_lag + 1):
            x = w[s].shift(lag)
            ok = y.notna() & x.notna() & (w["e2e_n"] >= N_MIN)
            if ok.sum() > 20:
                rho = spearmanr(y[ok], x[ok]).statistic
                rows.append({"signal": s, "lag_windows": lag, "spearman": rho, "n": int(ok.sum())})
    return pd.DataFrame(rows)


def ridge_auroc(
    w: pd.DataFrame, slo: float, feats: list[str], lam: float = 1.0
) -> dict[str, float]:
    """Fit ridge on the first 60% to predict 'breach within H windows', AUROC on the rest."""
    det = w["e2e_n"].to_numpy() >= N_MIN
    breach = det & (w["e2e_p95"].to_numpy() > slo)
    ahead = np.zeros(len(w), dtype=bool)
    for k in range(1, HORIZON + 1):
        ahead |= np.roll(breach, -k)
    ahead[-HORIZON:] = False
    x = w[feats].ffill().fillna(0.0).to_numpy(float)
    ok = det & ~breach
    cut = int(0.6 * len(w))
    tr, te = ok.copy(), ok.copy()
    tr[cut:] = False
    te[:cut] = False
    mu, sd = x[tr].mean(0), x[tr].std(0) + 1e-9
    z = (x - mu) / sd
    a = np.c_[np.ones(len(z)), z]
    beta = np.linalg.solve(a[tr].T @ a[tr] + lam * np.eye(a.shape[1]), a[tr].T @ ahead[tr])
    s = a @ beta
    pos, neg = s[te & ahead], s[te & ~ahead]
    if not len(pos) or not len(neg):
        return {"auroc": float("nan"), "n_pos": len(pos), "n_neg": len(neg)}
    u = mannwhitneyu(pos, neg, alternative="two-sided").statistic
    return {"auroc": float(u / (len(pos) * len(neg))), "n_pos": len(pos), "n_neg": len(neg)}


def request_trace_calibration(width: float = 3600.0, alpha: float = 0.05) -> dict[str, object]:
    """User-side requests: day runs; static p95 score with per-run tracking; FA on normal windows."""
    r = pd.read_csv(RAW / "lora_request_trace.csv", parse_dates=["gmt_create"])
    r = r[r["predict_status"].isin(["SUCCEED", "FAILED"])]
    t = (r["gmt_create"] - pd.Timestamp("1970-01-01")).dt.total_seconds().to_numpy()
    ok = (r["predict_status"] == "SUCCEED").to_numpy()
    lat = r["exec_time_seconds"].to_numpy(float)
    rec = pd.DataFrame(
        {
            "request_id": np.arange(len(r)).astype(str),
            "t_start": t,
            "t_obs": t + np.where(ok, lat, 0.0),
            "latency_s": np.where(ok, lat, np.nan),
            "latency_type": "e2e",
            "service": "diffusion",
            "deployment": "",
            "status": np.where(ok, "ok", "error"),
            "origin": "gentd26-requests",
            "session": "",
        }
    )
    day = np.floor(rec["t_obs"].to_numpy() / 86400).astype(int)
    days = np.unique(day)
    runs: list[Run] = []
    for i, d in enumerate(days):
        rows = rec[day == d]
        series = to_windows(rows, width, t0=float(d) * 86400, t1=float(d + 1) * 86400)
        split = (
            "train" if i < int(0.5 * len(days)) else "cal" if i < int(0.65 * len(days)) else "test"
        )
        runs.append(Run(f"day{i:02d}", split, "diffusion", series))
    train = [x for x in runs if x.split == "train"]
    vals = np.concatenate([x.series.quantile(0.95)[x.series.n >= N_MIN] for x in train])
    slo = float(np.quantile(vals, 0.9))
    cal_scores = np.concatenate(
        [
            x.series.quantile(0.95)[labels(x.series, slo).classes == WindowClass.NORMAL]
            for x in runs
            if x.split == "cal"
        ]
    )
    out: dict[str, object] = {
        "requests": len(r),
        "failed": int((~ok).sum()),
        "days": len(days),
        "width_s": width,
        "slo_s": slo,
        "cal_normal_windows": len(cal_scores),
    }
    if len(cal_scores) < 5:
        out["note"] = "too few calibration windows"
        return out
    tr = DelayedQuantileTracker(alpha, eta_frac=0.02)
    tr.fit(cal_scores)
    fa = n_norm = 0
    for x in (x for x in runs if x.split == "test"):
        lab = labels(x.series, slo)
        p95 = x.series.quantile(0.95)
        pending: list[tuple[bool, int]] = []
        for i in range(len(p95)):
            alarm = bool(tr.decide(p95[i]))
            pending.append((alarm, int(lab.classes[i])))
            if len(pending) > HORIZON:
                a, c = pending.pop(0)
                tr.feedback(a, c == WindowClass.NORMAL)
            if lab.classes[i] == WindowClass.NORMAL:
                n_norm += 1
                fa += alarm
    out.update({"test_normal_windows": n_norm, "chained_fa_rate": fa / max(n_norm, 1)})
    return out


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    w = window_table()
    w.to_csv(OUT / "windows_300s.csv", index=False)
    det = w["e2e_n"] >= N_MIN
    cut = int(0.6 * len(w))
    slo = float(np.quantile(w.loc[det.to_numpy() & (np.arange(len(w)) < cut), "e2e_p95"], 0.9))
    signals = [
        "e2e_p95",
        "e2e_spread",
        "inference_p95",
        "queue_rt_p95",
        "queue_size_mean",
        "load_n",
        "gpu_duty_mean",
        "gpu_mem",
        "pod_mem_mean",
        "qps_mean",
    ]
    ev = event_study(w, slo, signals)
    ev.to_csv(OUT / "event_study.csv", index=False)
    ll = lead_lag(w, signals[1:])
    ll.to_csv(OUT / "lead_lag.csv", index=False)
    lat_feats = ["e2e_p95", "e2e_p50", "e2e_spread"]
    tel = ["queue_rt_p95", "queue_size_mean", "load_n", "gpu_duty_mean", "gpu_mem", "qps_mean"]
    summary = {
        "windows": len(w),
        "determined_windows": int(det.sum()),
        "slo_s": slo,
        "shape": shape_summary(),
        "auroc_latency_only": ridge_auroc(w, slo, lat_feats),
        "auroc_latency_plus_telemetry": ridge_auroc(w, slo, lat_feats + tel),
        "auroc_telemetry_only": ridge_auroc(w, slo, tel),
        "request_trace": request_trace_calibration(),
    }
    (OUT / "summary.json").write_text(json.dumps(summary, indent=1, default=float))
    print(json.dumps(summary, indent=1, default=float))
    print(ev.to_string(index=False))


if __name__ == "__main__":
    main()
