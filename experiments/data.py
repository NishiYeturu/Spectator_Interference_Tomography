"""Load raw experiment outputs into window series, exactly as fixed in docs/PROTOCOL.md.

- CPU testbed runs: TTFT per request, bucketed by the time it became observable (first token, or
  send time + 120 s for requests that never produced a token), 15 s windows, first 150 s dropped.
- RCAEval RE2 cases: end-to-end latency of entry requests (root spans of the entry operation),
  bucketed by span end time, 15 s windows, first 60 s dropped (protocol addendum A).
"""

from __future__ import annotations

import json
import math
import os
from collections.abc import Collection
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from sit.windows import WindowSeries, windows_from_requests

REPO = Path(__file__).resolve().parents[1]
#: Campaign folder; ``SIT_TESTBED_DIR`` points the analysis at another campaign (e.g. the GPU one).
TESTBED_DIR = Path(
    os.environ.get("SIT_TESTBED_DIR", str(REPO / "data" / "testbed" / "campaign-2026-11"))
)

#: Time compression of the GPU harness's dry runs (``SIT_TIME_SCALE``, scripts/gpu_experiment/
#: dry_run.py): windows, warm-up and timeout shrink by this factor so the registered pipeline runs
#: end to end in minutes. Every registered analysis uses 1, and a run recorded at another scale is
#: refused (``load_campaign``).
TIME_SCALE = float(os.environ.get("SIT_TIME_SCALE", "1"))
if not 0 < TIME_SCALE <= 1:
    raise ValueError("SIT_TIME_SCALE must be in (0, 1]")
WIDTH_S = 15.0 * TIME_SCALE
HORIZON = 4
N_MIN = 20
TIMEOUT_S = 120.0 * TIME_SCALE
TESTBED_WARMUP_S = 150.0 * TIME_SCALE
RCAEVAL_WARMUP_S = 60.0


@dataclass
class Run:
    """One run or case: its window series plus metadata for attribution."""

    run_id: str
    split: str
    workload: str
    series: WindowSeries
    episodes: list[dict[str, float]] = field(default_factory=list)  # injected interference
    extra: dict[str, object] = field(default_factory=dict)


def read_testbed_requests(run_dir: Path) -> tuple[pd.DataFrame, dict[str, object]]:
    """Per-request TTFT observations of one testbed run (errors excluded, timeouts capped)."""
    manifest = json.loads((run_dir / "manifest.json").read_text())
    df = pd.read_csv(run_dir / "requests.csv")
    ok = df["status"].eq("ok") & np.isfinite(df["t_first"])
    timeout = df["status"].eq("timeout") & ~np.isfinite(df["t_first"])
    late_first = df["status"].eq("timeout") & np.isfinite(df["t_first"])
    obs = pd.DataFrame(
        {
            "t_obs": np.where(ok | late_first, df["t_first"], df["t_send"] + TIMEOUT_S),
            "ttft": np.where(ok | late_first, df["t_first"] - df["t_send"], TIMEOUT_S),
        }
    )[ok | timeout | late_first]
    manifest["n_errors"] = int((~(ok | timeout | late_first)).sum())
    manifest["n_timeouts"] = int((timeout | late_first).sum())
    manifest["n_requests"] = len(df)
    return obs, manifest


def load_testbed_run(run_dir: Path, split: str) -> Run:
    obs, man = read_testbed_requests(run_dir)
    t0 = float(man["t_load_start"]) + TESTBED_WARMUP_S
    t1 = float(man["t_load_start"]) + float(man["duration_s"])
    series = windows_from_requests(
        obs["t_obs"].to_numpy(),
        obs["ttft"].to_numpy(),
        WIDTH_S,
        t0=t0,
        t1=t1,
        run_id=str(man["run_id"]),
    )
    eps: list[dict[str, float]] = []
    log = run_dir / "interference.jsonl"
    if log.exists():
        starts: dict[int, dict[str, float]] = {}
        for line in log.read_text().splitlines():
            ev = json.loads(line)
            if ev["event"] == "start":
                starts[ev["episode"]] = {
                    "start": float(ev["wall"]) - t0,
                    "kind": ev["kind"],
                    "intensity": ev["intensity"],
                }
            elif ev["event"] == "end" and ev["episode"] in starts:
                s = starts.pop(ev["episode"])
                eps.append({**s, "end": float(ev["wall"]) - t0})
    return Run(str(man["run_id"]), split, str(man["trace"]), series, eps, extra=man)


MAX_ERROR_SHARE = 0.05  # protocol section 3.1: exclude runs with more non-timeout errors


def exclusion_reason(run: Run) -> str | None:
    """Why the protocol's exclusion rule removes this run (None if it is kept)."""
    if run.extra.get("interrupted"):  # GPU harness: stopped by a signal or a load-generator fault
        return f"run interrupted ({run.extra.get('interrupted')})"
    if run.extra.get("failed"):
        return f"run failed ({run.extra.get('failed')})"
    if run.extra.get("server_exited_early"):
        return f"server exited during the run (code {run.extra.get('server_returncode')})"
    if run.extra.get("treatment_not_realized"):  # GPU harness: the sends missed the plan
        return f"planned treatment not realized ({run.extra.get('treatment_not_realized')})"
    n = int(run.extra.get("n_requests", 0) or 0)  # type: ignore[call-overload]
    share = int(run.extra.get("n_errors", 0) or 0) / max(n, 1)  # type: ignore[call-overload]
    if share > MAX_ERROR_SHARE:
        return f"{share:.1%} of requests ended in non-timeout errors"
    return None


def load_campaign(
    root: Path = TESTBED_DIR,
    on_excluded: str = "raise",
    splits: Collection[str] | None = None,
    run_ids: Collection[str] | None = None,
) -> list[Run]:
    """All completed campaign runs, in time order, with their pre-registered split.

    Runs that meet the protocol's exclusion rule raise an error by default, because the protocol
    requires re-running them with the same seed; ``on_excluded="skip"`` drops them instead.
    ``splits`` or ``run_ids`` restrict loading to those runs; no other run is read. An entry's
    ``path`` (GPU campaign indexes) locates its folder relative to ``root``; by default the folder is
    ``root/<run_id>``. A run recorded at a time scale other than ``TIME_SCALE`` is an error.
    """
    plan = json.loads((root / "campaign.json").read_text())
    runs = []
    excluded = []
    for r in plan["runs"]:
        if splits is not None and r["split"] not in splits:
            continue
        if run_ids is not None and r["run_id"] not in run_ids:
            continue
        d = root / r.get("path", r["run_id"])
        if not (d / "manifest.json").exists():
            if d.exists():  # started but never finished: the protocol re-runs it
                excluded.append(f"{r['run_id']}: run folder without a manifest (incomplete)")
            continue
        scale = float(json.loads((d / "manifest.json").read_text()).get("time_scale", 1.0))
        if not math.isclose(scale, TIME_SCALE):
            raise ValueError(f"{r['run_id']} was recorded at time scale {scale}, not {TIME_SCALE}")
        run = load_testbed_run(d, r["split"])
        reason = exclusion_reason(run)
        if reason is None:
            runs.append(run)
        else:
            excluded.append(f"{run.run_id}: {reason}")
    if excluded and on_excluded == "raise":
        raise RuntimeError(
            "runs meet the exclusion rule; re-run them with the same seed (protocol 3.1): "
            + "; ".join(excluded)
        )
    return sorted(runs, key=lambda x: float(x.extra["t_load_start"]))  # type: ignore[arg-type]


HTTP_PREFIXES = ("GET ", "POST ", "PUT ", "DELETE ")


def rcaeval_entry_latency(traces: pd.DataFrame, system: str) -> pd.DataFrame:
    """End time (s) and duration (s) of user-facing requests (protocol addendum A)."""
    parent = traces["parentSpanID"].astype("string")
    root = traces["parentSpanID"].isna() | parent.isin(["", "0", "nan", "None"])
    op = traces["operationName"].astype("string")
    if system == "ob":
        entry = op.eq("frontend")
    elif system == "tt":
        entry = op.str.startswith(HTTP_PREFIXES[0])
        for pre in HTTP_PREFIXES[1:]:
            entry = entry | op.str.startswith(pre)
    else:
        raise ValueError(f"unknown system {system!r}")
    sel = traces[root & entry.fillna(False)]
    start = sel["startTime"].astype("float64") / 1e6
    dur = sel["duration"].astype("float64") / 1e6
    return pd.DataFrame({"t_end": start + dur, "latency": dur})


def load_rcaeval_case(case_dir: Path, split: str, system: str) -> Run:
    traces = pd.read_parquet(
        case_dir / "traces.parquet",
        columns=["parentSpanID", "operationName", "startTime", "duration"],
    )
    lat = rcaeval_entry_latency(traces, system)
    inject = float((case_dir / "inject_time.txt").read_text().strip())
    t_first = float(lat["t_end"].min())
    t0 = t_first + RCAEVAL_WARMUP_S
    t1 = float(lat["t_end"].max())
    series = windows_from_requests(
        lat["t_end"].to_numpy(),
        lat["latency"].to_numpy(),
        WIDTH_S,
        t0=t0,
        t1=t1,
        run_id=case_dir.name,
    )
    n_full = math.floor((t1 - t0) / WIDTH_S)  # drop a trailing partial window
    series = series.slice(0, n_full)
    return Run(
        case_dir.name,
        split,
        system,
        series,
        [{"start": inject - t0, "end": math.inf, "kind": "fault"}],
        extra={"inject_rel_s": inject - t0},
    )
