"""Post-hoc sensitivity to build-harness activity during the testbed campaign (not pre-registered).

    python -m experiments.harness_sensitivity [--log path] [--margin 60] [--train-only]

The campaign ran on the same 2-vCPU VM that was used to write the analysis code. Every
CPU-heavy command run during the campaign (tests, simulations) was wrapped so that its start and
end times were logged (``data/testbed/<campaign>/harness_activity.log``); light commands (editing,
git, linting, each well under a second of CPU) were not. A logged interval marks every window
that overlaps it, extended until ``--margin`` seconds after it ends or until the server's queue of
deferred requests has drained, whichever is later (deviation D7: in ``conv-02`` a backlog built
during harness activity took about 100 s more to drain).

Two outputs:

- ``results/testbed/harness_train.csv`` (needs only the campaign): per TRAIN run, the windows
  marked, and the SLO rule recomputed without them, because TRAIN runs set the SLO and train the
  detectors.
- ``results/testbed/harness_sensitivity.csv`` (needs the evaluation results): the pooled primary
  metrics (alpha = 0.05, seed 0) on TEST, transfer and replication runs without marked normal
  windows and without breach episodes whose horizon or breach windows are marked.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from experiments.data import (
    HORIZON,
    N_MIN,
    REPO,
    TESTBED_DIR,
    TESTBED_WARMUP_S,
    WIDTH_S,
    Run,
    load_campaign,
)
from experiments.evaluate import slo_rule
from experiments.registry import PRIMARY_ALPHA
from sit.labels import WindowClass

RESULTS = REPO / "results" / "testbed"


def parse_log(path: Path) -> list[tuple[float, float]]:
    """(start, end) epoch-second pairs; a start without an end runs to the next start."""
    out: list[tuple[float, float]] = []
    start: float | None = None
    for line in path.read_text().splitlines():
        parts = line.split()
        if len(parts) < 2:
            continue
        if parts[0] == "start":
            if start is not None:
                out.append((start, float(parts[1])))
            start = float(parts[1])
        elif parts[0] == "end" and start is not None:
            out.append((start, float(parts[1])))
            start = None
    if start is not None:
        out.append((start, start + 3600.0))
    return out


DEFERRED = "llamacpp:requests_deferred"


def drained_at(sysmon: pd.DataFrame | None, t: float) -> float:
    """First sample at or after ``t`` showing no deferred requests.

    Only samples with a reading count (a failed scrape of the server's metrics is recorded as an
    empty value). Returns ``t`` when nothing is known after ``t``, and the last reading's time
    when the queue never drains before the run ends.
    """
    if sysmon is None or DEFERRED not in sysmon.columns:
        return t
    g = pd.to_numeric(sysmon[DEFERRED], errors="coerce")
    valid = sysmon[(sysmon["t"] >= t) & g.notna()]
    if valid.empty:
        return t
    zero = valid[g.loc[valid.index] <= 0]
    return float(zero["t"].iloc[0]) if len(zero) else float(valid["t"].iloc[-1])


def overlap_mask(
    t_load_start: float,
    n_windows: int,
    intervals: list[tuple[float, float]],
    margin: float,
    sysmon: pd.DataFrame | None = None,
) -> np.ndarray:
    """Windows that overlap ``[start, max(end + margin, queue drained)]`` of any interval."""
    t0 = t_load_start + TESTBED_WARMUP_S
    lo = t0 + np.arange(n_windows) * WIDTH_S
    hi = lo + WIDTH_S
    t_last = t0 + n_windows * WIDTH_S
    mask = np.zeros(n_windows, dtype=bool)
    for a, b in intervals:
        if a > t_last:
            continue
        if b < t_load_start:
            # Ended before this run's server started: only the margin applies (no backlog of
            # this server can have built up, so its queue gauge is irrelevant).
            stop = b + margin
        else:
            stop = max(b + margin, drained_at(sysmon, b))
        mask |= (lo < stop) & (hi > a)
    return mask


def _sysmon(rid: str, root: Path = TESTBED_DIR) -> pd.DataFrame | None:
    path = root / rid / "sysmon.csv"
    return pd.read_csv(path) if path.exists() else None


def in_injected_episode(run: Run, n_windows: int) -> np.ndarray:
    """Windows that overlap an injected interference episode (plus 30 s, as in attribution)."""
    lo = np.arange(n_windows) * WIDTH_S
    hi = lo + WIDTH_S
    inside = np.zeros(n_windows, dtype=bool)
    for e in run.episodes:
        inside |= (lo < float(e["end"]) + 30.0) & (hi > float(e["start"]))
    return inside


def _q90(vals: list[np.ndarray]) -> float:
    v = np.concatenate(vals)
    return float(np.quantile(v[np.isfinite(v)], 0.9))


def train_check(
    intervals: list[tuple[float, float]], margin: float, root: Path = TESTBED_DIR
) -> pd.DataFrame:
    """Per TRAIN run: marked windows, and the SLO rule with and without them.

    Two variants: without every marked window, and without only the marked windows that do not
    overlap an injected episode (a backlog from the harness and one from an injected episode
    cannot be told apart, so the first variant also removes some windows of injected
    contention). Only TRAIN runs are read.
    """
    train = load_campaign(root, splits={"train"})
    rows, kept_all, kept_outside = [], [], []
    for r in train:
        p95 = r.series.quantile(0.95)
        det = r.series.n >= N_MIN
        t_load = r.extra["t_load_start"]
        assert isinstance(t_load, (int, float))
        m = overlap_mask(float(t_load), len(p95), intervals, margin, _sysmon(r.run_id, root))
        inj = in_injected_episode(r, len(p95))
        kept_all.append(p95[det & ~m])
        kept_outside.append(p95[det & ~(m & ~inj)])
        rows.append(
            {
                "run_id": r.run_id,
                "windows": len(p95),
                "determined": int(det.sum()),
                "marked": int((m & det).sum()),
                "marked_in_injected": int((m & det & inj).sum()),
                "max_p95_marked_s": float(np.nanmax(p95[m & det])) if (m & det).any() else np.nan,
                "max_p95_unmarked_s": (
                    float(np.nanmax(p95[~m & det])) if (~m & det).any() else np.nan
                ),
            }
        )
    return pd.DataFrame(rows).assign(
        slo_all_s=slo_rule(train),
        slo_unmarked_s=_q90(kept_all),
        slo_unmarked_outside_s=_q90(kept_outside),
        margin_s=margin,
    )


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--log", type=Path, default=TESTBED_DIR / "harness_activity.log")
    ap.add_argument("--margin", type=float, default=60.0)
    ap.add_argument("--train-only", action="store_true", help="only the TRAIN-side check")
    a = ap.parse_args()
    intervals = parse_log(a.log)
    RESULTS.mkdir(parents=True, exist_ok=True)
    tr = train_check(intervals, a.margin)
    tr.to_csv(RESULTS / "harness_train.csv", index=False)
    print(tr.round(3).to_string(index=False))
    if a.train_only:
        return
    meta = json.loads((RESULTS / "meta.json").read_text())
    win = pd.read_parquet(RESULTS / "windows.parquet")
    ep = pd.read_csv(RESULTS / "episodes.csv")
    evaluated = set(win["run_id"])
    # A set that was not evaluable (for example a transfer SLO at the timeout cap) is listed in
    # meta.json but has no windows; skip it rather than fail.
    ids_by_ds = {
        ds: [rid for rid in ids if rid in evaluated]
        for ds, ids in {
            "testbed-conv": meta["splits"]["test"],
            "testbed-shift": meta.get("shift_splits", {}).get("test", []),
            "testbed-replication": meta.get("replication_splits", []),
        }.items()
    }
    masks: dict[str, np.ndarray] = {}
    for rid in sorted({r for ids in ids_by_ds.values() for r in ids}):
        man = json.loads((TESTBED_DIR / rid / "manifest.json").read_text())
        n = int(win[win["run_id"] == rid]["index"].max()) + 1
        masks[rid] = overlap_mask(float(man["t_load_start"]), n, intervals, a.margin, _sysmon(rid))
    rows = []
    for ds, ids in ids_by_ds.items():
        if not ids:
            continue
        n_test = sum(len(masks[r]) for r in ids)
        n_over = sum(int(masks[r].sum()) for r in ids)
        w = win[(win["dataset"] == ds) & np.isclose(win["alpha"], PRIMARY_ALPHA)]
        e = ep[(ep["dataset"] == ds) & np.isclose(ep["alpha"], PRIMARY_ALPHA) & (ep["seed"] == 0)]
        e = e[e["eligible"].astype(bool)]

        def episode_overlaps(r: pd.Series) -> bool:
            m = masks[r["run_id"]]
            lo = max(int(r["onset"]) - HORIZON, 0)
            return bool(m[lo : int(r["end"]) + 1].any())

        e_over = e.apply(episode_overlaps, axis=1) if len(e) else pd.Series(dtype=bool)
        for (method, rule), g in w.groupby(["method", "rule"], sort=False):
            if rule not in ("track", "track-chain", "split"):
                continue
            normal = g["class"] == int(WindowClass.NORMAL)
            over = np.array(
                [bool(masks[r][int(i)]) for r, i in zip(g["run_id"], g["index"], strict=True)]
            )
            g = g.assign(over=over)
            nm = g[normal.to_numpy()]
            em = e[(e["method"] == method) & (e["rule"] == rule)]
            eo = e_over.loc[em.index] if len(em) else pd.Series(dtype=bool)
            rows.append(
                {
                    "dataset": ds,
                    "method": method,
                    "rule": rule,
                    "fa_all": float(nm["alarm"].mean()) if len(nm) else np.nan,
                    "fa_excl": float(nm[~nm["over"]]["alarm"].mean())
                    if (~nm["over"]).any()
                    else np.nan,
                    "recall_all": float(em["early"].mean()) if len(em) else np.nan,
                    "recall_excl": float(em[~eo.to_numpy()]["early"].mean())
                    if len(em) and (~eo).any()
                    else np.nan,
                    "overlap_windows": n_over,
                    "test_windows": n_test,
                    "overlap_episodes": int(eo.sum()) if len(eo) else 0,
                    "intervals": len(intervals),
                    "margin_s": a.margin,
                }
            )
    out = pd.DataFrame(rows)
    order = {"sit-forecast": 0, "sit-level": 1}
    out = out.sort_values(
        ["dataset", "rule", "method"],
        key=lambda s: s.map(order).fillna(9) if s.name == "method" else s,
    )
    out.to_csv(RESULTS / "harness_sensitivity.csv", index=False)
    print(out.round(3).to_string(index=False))


if __name__ == "__main__":
    main()
