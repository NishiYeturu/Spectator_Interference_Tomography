"""GitHub Copilot coding-agent trace adapter: measured end-to-end durations of production LLM calls.

Source: GitHub release ``ghcp-coding-agent-2026`` of the Azure Public Dataset repository
(Liu et al. 2026, arXiv:2608.00101; CC BY): one archive per UTC date, 2026-06-01 to 2026-06-07,
of gzipped JSONL shards, one sampled agentic session per line. Each LLM call carries
``timestamp``, ``duration_ms`` ("end-to-end LLM call duration", ``schema.json``), an anonymized
``model``, ``result`` and ``status_code`` and token counts.

**Timing, as verified on development day 2026-06-01** (``scripts/data/ghcp_probe.py`` on 11
shards, 177,106 calls): ``timestamp`` marks the *end* of a call. Consecutive calls of a turn
satisfy ``next timestamp - next duration >= previous timestamp`` in 99.95% of 154,841 pairs, and
``next timestamp >= previous timestamp + previous duration`` (what a start time would give) in
only 71%. So ``t_obs = timestamp``, ``t_start = timestamp - duration`` and the latency is the
call's end-to-end duration, not TTFT; it rises with output length (Spearman 0.76 against
completion tokens on that day). Calls whose ``result`` is not ``Success`` or whose status is not
``OK`` are errors (no latency).

Archives are partitioned by session date, and 0.5% of a day's calls have timestamps on other
days; every call is placed by its own ``t_obs``. Conversion (``convert``) reads an archive as a
stream and writes one Parquet file of calls per archive. For the development archives it drops,
without computing anything on them, the calls observed at or after the start of the TEST period,
so that no TEST-period duration enters the development analysis.

Strata are models (one provider). Different models are never pooled into one SLO.
"""

from __future__ import annotations

import argparse
import gzip
import io
import json
import tarfile
from collections.abc import Iterable, Iterator
from datetime import datetime, timezone
from typing import Any

import numpy as np
import pandas as pd

from experiments.data import N_MIN, REPO, Run
from sit.records import to_windows

UTC = timezone.utc  # datetime.UTC needs Python 3.11; the package supports 3.10

RAW = REPO / "data" / "external" / "ghcp"

DAY_S = 86400.0
DATES = tuple(f"2026-06-0{d}" for d in range(1, 8))
#: Chronological splits by UTC day of observation: Monday-Tuesday TRAIN, Wednesday CAL-A,
#: Thursday CAL-B, Friday-Sunday TEST.
SPLIT_OF_DATE = {
    "2026-06-01": "train",
    "2026-06-02": "train",
    "2026-06-03": "cal_a",
    "2026-06-04": "cal_b",
    "2026-06-05": "test",
    "2026-06-06": "test",
    "2026-06-07": "test",
}
DEV_DATES = DATES[:4]
TEST_DATES = DATES[4:]
T_FIRST = datetime(2026, 6, 1, tzinfo=UTC).timestamp()
T_TEST = datetime(2026, 6, 5, tzinfo=UTC).timestamp()
T_END = datetime(2026, 6, 8, tzinfo=UTC).timestamp()
WIDTH_S = 60.0
COLUMNS = ("session", "t_obs", "latency_s", "model", "result", "status_code", "initiator",
           "prompt_tokens", "completion_tokens", "cached_tokens")  # fmt: skip


def _ts(s: str) -> float:
    # ISO 8601 with nanoseconds and a Z ("2026-06-01T19:59:43.246000000Z"); keep microseconds.
    s = s.rstrip("Z")
    if "." in s:
        head, frac = s.split(".", 1)
        s = f"{head}.{frac[:6]}"
    return datetime.fromisoformat(s).replace(tzinfo=UTC).timestamp()


def _lines(archive: Any) -> Iterator[bytes]:
    with archive.open("rb") as raw, tarfile.open(fileobj=raw, mode="r|gz") as tar:
        for m in tar:
            if not (m.isfile() and m.name.endswith(".jsonl.gz")):
                continue
            f = tar.extractfile(m)
            if f is None:
                continue
            with gzip.open(io.BytesIO(f.read())) as g:
                yield from g


def convert(date: str, t_max: float | None = None, sub: str = "calls") -> dict[str, int]:
    """Write ``<sub>/date=<date>.parquet`` from one archive; drop calls with ``t_obs >= t_max``."""
    import orjson

    from experiments.production.provenance import verify

    verify("ghcp", f"date.{date}.tar.gz", RAW / f"date.{date}.tar.gz")
    cols: dict[str, list[Any]] = {c: [] for c in COLUMNS}
    dropped = sessions = 0
    for line in _lines(RAW / f"date.{date}.tar.gz"):
        rec = orjson.loads(line)
        sessions += 1
        sid = rec.get("session_id", "")
        for turn in rec.get("turns", ()):
            for c in turn.get("llm_calls", ()):
                t = _ts(c["timestamp"])
                if t_max is not None and t >= t_max:
                    dropped += 1
                    continue
                tok = c.get("tokens") or {}
                d = c.get("duration_ms")
                cols["session"].append(sid)
                cols["t_obs"].append(t)
                cols["latency_s"].append(np.nan if d is None else float(d) / 1000.0)
                cols["model"].append(c.get("model") or "")
                cols["result"].append(c.get("result") or "")
                cols["status_code"].append(c.get("status_code") or "")
                cols["initiator"].append(c.get("initiator_type") or "")
                cols["prompt_tokens"].append(tok.get("prompt"))
                cols["completion_tokens"].append(tok.get("completion"))
                cols["cached_tokens"].append(tok.get("cached"))
    out = RAW / sub
    out.mkdir(parents=True, exist_ok=True)
    df = pd.DataFrame(cols)
    df.to_parquet(out / f"date={date}.parquet", index=False)
    return {"sessions": sessions, "calls": len(df), "dropped_at_or_after_t_max": dropped}


def load(dates: Iterable[str], sub: str = "calls") -> pd.DataFrame:
    frames = [pd.read_parquet(RAW / sub / f"date={d}.parquet") for d in dates]
    df = pd.concat(frames, ignore_index=True)
    return df[(df["t_obs"] >= T_FIRST) & (df["t_obs"] < T_END)].reset_index(drop=True)


def as_call_start(calls: pd.DataFrame) -> pd.DataFrame:
    """The alternative reading of ``timestamp`` (audit F11, post hoc): the call's *start*, so a
    call becomes observable at ``timestamp + duration``. Calls without a positive duration keep
    their timestamp (they carry no latency)."""
    out = calls.copy()
    lat = out["latency_s"].to_numpy(float)
    ok = np.isfinite(lat) & (lat > 0)
    out["t_obs"] = out["t_obs"].to_numpy(float) + np.where(ok, lat, 0.0)
    return out[(out["t_obs"] >= T_FIRST) & (out["t_obs"] < T_END)].reset_index(drop=True)


def to_records(calls: pd.DataFrame) -> pd.DataFrame:
    ok = (
        (calls["result"].to_numpy() == "Success")
        & (calls["status_code"].to_numpy() == "OK")
        & (calls["latency_s"].to_numpy(float) > 0)
    )
    lat = calls["latency_s"].to_numpy(float)
    t_obs = calls["t_obs"].to_numpy(float)
    return pd.DataFrame(
        {
            "request_id": "ghcp:" + calls.index.astype(str),
            "t_start": t_obs - np.where(ok, lat, 0.0),
            "t_obs": t_obs,
            "latency_s": np.where(ok, lat, np.nan),
            "latency_type": "e2e",
            "service": calls["model"].astype(str).to_numpy(),
            "deployment": "ghcp",
            "status": np.where(ok, "ok", "error"),
            "origin": "ghcp-coding-agent-2026",
            "session": calls["session"].astype(str).to_numpy(),
        }
    )


def date_of(t: float) -> str:
    return datetime.fromtimestamp(t, UTC).date().isoformat()


def stratum_runs(rec: pd.DataFrame, model: str, width: float = WIDTH_S) -> list[Run]:
    """One run per UTC day of observation of one model; days without a determined window are
    dropped (they carry no decision and no label)."""
    g = rec[rec["service"] == model]
    day = np.floor((g["t_obs"].to_numpy(float) - T_FIRST) / DAY_S).astype(np.int64)
    runs: list[Run] = []
    for d in np.unique(day):
        start = T_FIRST + float(d) * DAY_S
        date = date_of(start)
        if date not in SPLIT_OF_DATE:
            continue
        rows = g[day == d]
        series = to_windows(rows, width, t0=start, t1=start + DAY_S, run_id=f"{model}/{date}")
        if not (series.n >= N_MIN).any():
            continue
        runs.append(
            Run(
                run_id=f"{model}/{date}",
                split=SPLIT_OF_DATE[date],
                workload=model,
                series=series,
                extra={"t_load_start": start, "date": date, "n_requests": len(rows)},
            )
        )
    return runs


def main() -> None:
    """``dev``: the four development archives, without calls observed in the TEST period;
    ``all``: every archive, every call (run only after the protocol is registered)."""
    from concurrent.futures import ProcessPoolExecutor

    ap = argparse.ArgumentParser(description="Convert the trace archives to Parquet calls.")
    ap.add_argument("mode", choices=["dev", "all"])
    a = ap.parse_args()
    dates, t_max, sub = (
        (DEV_DATES, T_TEST, "calls") if a.mode == "dev" else (DATES, None, "calls_all")
    )
    with ProcessPoolExecutor(max_workers=2) as ex:
        res = dict(zip(dates, ex.map(convert, dates, [t_max] * len(dates), [sub] * len(dates)),
                       strict=True))  # fmt: skip
    (RAW / sub / "convert.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
