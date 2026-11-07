"""Adapter for the one-year serving trace (Study P4, ``docs/PROTOCOL_P4.md``).

    python -m experiments.production.chutes extract --dev     # development days, before registration
    python -m experiments.production.chutes extract --test    # TEST days, once, after registration

Source: "A Year in LLM Serving - Chutes Production Trace" (Nixon, Durbin, Standhartinger, Gunawi and
Yang 2026, arXiv:2608.13573; CC BY 4.0), Hugging Face dataset ``harvardMadsys/chutes_metadata`` at
revision ``REVISION``: 6,122,413,756 API invocations of 9,174 models on a serverless serving
platform over one year, in 45 Parquet shards ordered by ``started_at``. Timestamps are normalized
by the publisher (relative timing kept, dates removed), so a "day" here is a 24-hour block counted
from the trace's first timestamp, not a calendar day. ``ttft`` is the time to first token in
seconds; it is recorded only for the streaming endpoints (``chat_stream``, ``completion_stream``).

Reading. The shards are about 2.1 GB each; only the columns ``function_name``, ``chute_id``,
``started_at`` and ``ttft`` of the row groups that overlap the requested days are fetched, by
HTTP range requests, and only the rows of the registered strata are kept. Partial reads cannot be
checked against the publisher's per-shard digests; the immutable revision pins the content, and
``data/production/chutes/files_<mode>.sha256`` records the SHA-256 of every extracted file so that
a later copy can be compared with this one. Each kept request is written to
``data/external/chutes/extract/<stratum>/`` with its start time and TTFT, in one file per
(day, shard), where the day is the day on which its TTFT became observable (start + TTFT; the start
for a request without one).

Registration guard. ``extract --test`` refuses to run unless ``docs/PROTOCOL_P4.md`` is committed
and unmodified, and it writes ``results/production/chutes/TEST_READ.txt`` (time and commit) before
the first TEST row is read.

Boundary between development and TEST. Development extraction keeps requests started before day
324 and observed before day 324; a request started in the last seconds of day 323 whose first token
arrived on day 324 is dropped there without being used. TEST extraction reads from one hour before
day 324 and keeps requests observed from day 324 on.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import time
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

from experiments.data import N_MIN, REPO, Run

REPO_ID = "harvardMadsys/chutes_metadata"
REVISION = "85722e694bf7bb8a5a5ccdf70424fa5998372467"
URL = f"https://huggingface.co/datasets/{REPO_ID}/resolve/{REVISION}/data/trace/train-{{:05d}}-of-00045.parquet"
RAW = REPO / "data" / "external" / "chutes"
EXTRACT = RAW / "extract"
DAY_S = 86400.0
WIDTH_S = 300.0
COLUMNS = ["function_name", "chute_id", "started_at", "ttft"]
STREAMING = ("chat_stream", "completion_stream")

# --- Design fixed in PROTOCOL_P4 section 4 ------------------------------------------------------

#: Chronological splits by trace day: TRAIN 282-309, CAL-A 310-316, CAL-B 317-323, TEST 324-366
#: (the trace ends 0.82 days into day 366).
DEV_DAYS = (282, 324)
TEST_DAYS = (324, 367)


def split_of_day(day: int) -> str:
    if day < 282 or day >= 367:
        raise ValueError(f"day {day} is outside the study")
    return "train" if day < 310 else "cal_a" if day < 317 else "cal_b" if day < 324 else "test"


#: (tag, chute_id, model name, endpoint): the six (chute, streaming endpoint) pairs with the most
#: development requests that carry a TTFT, among pairs with at least 5,760 such requests (20 per
#: 300 s window on average) on every development day and at least 5,760 requests (by count, no
#: latency read) on at least 39 of the 43 TEST days (PROTOCOL_P4 section 4).
STRATA = (
    ("cu-deepseek-v3-0324-tee", "0df3133d-c477-56d2-b4db-f2093bb150a1",
     "deepseek-ai/DeepSeek-V3-0324-TEE", "chat_stream"),
    ("cu-deepseek-v3.2-tee", "398651e1-5f85-5e50-a513-7c5324e8e839",
     "deepseek-ai/DeepSeek-V3.2-TEE", "chat_stream"),
    ("cu-qwen3-235b-2507-tee", "a59e1368-049e-5ae8-bd9a-2b4fe942754e",
     "Qwen/Qwen3-235B-A22B-Instruct-2507-TEE", "chat_stream"),
    ("cu-gpt-oss-120b-tee", "8f3bb827-b9e6-5487-88bc-ee8f0c6f5810",
     "openai/gpt-oss-120b-TEE", "chat_stream"),
    ("cu-glm-4.7-tee", "08a7a60f-6956-5a9e-9983-5603c3ac5a38",
     "zai-org/GLM-4.7-TEE", "chat_stream"),
    ("cu-glm-4.6-tee", "579ca543-dda4-51d0-83ef-5667d1a5ed5f",
     "zai-org/GLM-4.6-TEE", "chat_stream"),
)  # fmt: skip

# --- Reading ------------------------------------------------------------------------------------


def _row_groups(shard: int, t_lo: float, t_hi: float) -> list[int]:
    """Row groups of ``shard`` whose started_at range overlaps [t_lo, t_hi) (epoch seconds)."""
    import fsspec
    import pyarrow.parquet as pq

    with fsspec.filesystem("http").open(URL.format(shard), "rb", block_size=1 << 20) as fh:
        md = pq.ParquetFile(fh).metadata
    j = [md.schema.column(i).name for i in range(md.num_columns)].index("started_at")
    out = []
    for r in range(md.num_row_groups):
        st = md.row_group(r).column(j).statistics
        lo, hi = pd.Timestamp(st.min).value / 1e9, pd.Timestamp(st.max).value / 1e9
        if hi >= t_lo and lo < t_hi:
            out.append(r)
    return out


def _read(shard: int, rg: int, strata: tuple) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The registered strata's rows of one row group: stratum index, start time (s) and TTFT."""
    import fsspec
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.parquet as pq

    for attempt in range(5):
        try:
            with fsspec.filesystem("http").open(
                URL.format(shard), "rb", block_size=8 << 20, cache_type="none"
            ) as fh:
                tb = pq.ParquetFile(fh).read_row_group(rg, columns=COLUMNS)
            break
        except Exception:  # a dropped connection; anything persistent fails on the last try
            if attempt == 4:
                raise
            time.sleep(2.0 + 5.0 * attempt)
    keep = pc.and_(
        pc.is_in(tb["chute_id"], value_set=pa.array([s[1] for s in strata])),
        pc.is_in(tb["function_name"], value_set=pa.array(list(STREAMING))),
    )
    tb = tb.filter(keep)
    chute = tb["chute_id"].to_pylist()
    fn = tb["function_name"].to_pylist()
    index = {(s[1], s[3]): i for i, s in enumerate(strata)}
    idx = np.array([index.get(k, -1) for k in zip(chute, fn, strict=True)], dtype=np.int16)
    start = tb["started_at"].cast(pa.int64()).to_numpy(zero_copy_only=False) / 1e6
    ttft = tb["ttft"].to_numpy(zero_copy_only=False).astype(np.float64)
    mine = idx >= 0
    return idx[mine], start[mine], ttft[mine]


def shards_for(days: tuple[int, int], footers: dict[int, tuple[float, float]]) -> list[int]:
    lo, hi = days[0] * DAY_S, days[1] * DAY_S
    return [s for s, (a, b) in sorted(footers.items()) if b >= lo - 3600.0 and a < hi]


#: First and last started_at (epoch seconds) of every shard, from the Parquet footers.
SHARD_SPAN_DAYS = {
    36: (275.18, 284.88), 37: (284.88, 293.47), 38: (293.47, 302.23), 39: (302.23, 310.23),
    40: (310.23, 320.38), 41: (320.38, 327.91), 42: (327.91, 342.61), 43: (342.61, 354.88),
    44: (354.88, 366.83),
}  # fmt: skip


def extract(mode: str, workers: int = 4) -> dict[str, int]:
    """Write the registered strata's requests of the development or TEST days (see module doc)."""
    d0, d1 = DEV_DAYS if mode == "dev" else TEST_DAYS
    t_lo = d0 * DAY_S if mode == "dev" else d0 * DAY_S - 3600.0
    t_hi = d1 * DAY_S
    spans = {k: (a * DAY_S, b * DAY_S) for k, (a, b) in SHARD_SPAN_DAYS.items()}
    counts: dict[str, int] = {}
    for shard in shards_for((d0, d1), spans):
        t0 = time.time()
        rgs = _row_groups(shard, t_lo, t_hi)
        with ThreadPoolExecutor(workers) as ex:
            parts = list(ex.map(lambda r, s=shard: _read(s, r, STRATA), rgs))
        idx = np.concatenate([p[0] for p in parts])
        start = np.concatenate([p[1] for p in parts])
        ttft = np.concatenate([p[2] for p in parts])
        del parts
        ok = np.isfinite(ttft) & (ttft >= 0)
        t_obs = start + np.where(ok, ttft, 0.0)
        day = np.floor(t_obs / DAY_S).astype(np.int64)
        inside = (start >= t_lo) & (start < t_hi) & (day >= d0) & (day < d1)
        kept = 0
        for i, (tag, *_rest) in enumerate(STRATA):
            mine = inside & (idx == i)
            for d in np.unique(day[mine]):
                sel = mine & (day == d)
                out = EXTRACT / tag
                out.mkdir(parents=True, exist_ok=True)
                pd.DataFrame(
                    {"t_start": start[sel], "ttft": ttft[sel].astype(np.float32)}
                ).to_parquet(out / f"day{int(d):03d}-s{shard:02d}.parquet", index=False)
                key = f"{tag}/day{int(d):03d}"
                counts[key] = counts.get(key, 0) + int(sel.sum())
                kept += int(sel.sum())
        print(f"shard {shard}: {len(rgs)} row groups, {kept} rows kept, {time.time() - t0:.0f} s",
              flush=True)  # fmt: skip
    return counts


# --- Records and runs ---------------------------------------------------------------------------


def load_day(stratum: str, day: int) -> pd.DataFrame:
    files = sorted((EXTRACT / stratum).glob(f"day{day:03d}-s*.parquet"))
    if not files:
        return pd.DataFrame({"t_start": [], "ttft": []})
    return pd.concat([pd.read_parquet(f) for f in files], ignore_index=True)


#: How a request without a recorded TTFT enters the windows. ``drop`` is the registered rule
#: (PROTOCOL_P4: excluded, the window p95 describes the requests that have one). ``deadline`` is a
#: post hoc sensitivity analysis (reviews 07 and 08): such a request is counted as slow, with a
#: TTFT of MISSING_DEADLINE_S (above every stratum's SLO), observed when that deadline passes; it
#: changes what the detectors see as well as the truth. ``labels`` is the post hoc variant final
#: review 07 asked for: the detectors are built, selected, calibrated and run exactly as
#: registered, on measured TTFTs only (``drop``), and only the truth that scores their TEST
#: decisions counts a request without a TTFT as slow (``deadline``).
MISSING = "drop"
MISSING_DEADLINE_S = 120.0
MISSING_RULES = ("drop", "deadline", "labels")


def to_records(raw: pd.DataFrame, stratum: str, missing: str | None = None) -> pd.DataFrame:
    """Common record format (``sit.records``): ``ok`` when a TTFT is finite and non-negative.

    ``missing``: the rule for requests without a TTFT (default: ``MISSING``); under ``labels``
    these are the detectors' records, which follow ``drop``."""
    rule = MISSING if missing is None else missing
    if rule not in MISSING_RULES:
        raise ValueError(f"unknown missing-TTFT rule {rule!r}")
    ttft = raw["ttft"].to_numpy(float)
    start = raw["t_start"].to_numpy(float)
    ok = np.isfinite(ttft) & (ttft >= 0)
    if rule == "deadline":
        ttft = np.where(ok, ttft, MISSING_DEADLINE_S)
        ok = np.ones_like(ok)
    return pd.DataFrame({
        "request_id": [f"{stratum}:{i}" for i in range(len(raw))],
        "t_start": start,
        "t_obs": np.where(ok, start + np.where(ok, ttft, 0.0), start),
        "latency_s": np.where(ok, ttft, np.nan),
        "latency_type": "ttft",
        "service": stratum,
        "deployment": "chutes",
        "status": np.where(ok, "ok", "error"),
        "origin": "chutes",
    })  # fmt: skip


def stratum_runs(stratum: str, days: Iterable[int], width: float = WIDTH_S) -> list[Run]:
    """One run per trace day of one stratum, windows of ``width`` seconds from the day's start.

    Days without a determined window are dropped (they carry no decision and no label); under
    the ``labels`` rule, days without a determined window in the truth.
    """
    from sit.records import to_windows

    runs: list[Run] = []
    for d in days:
        raw = load_day(stratum, d)
        rows = to_records(raw, stratum)
        if rows.empty:
            continue
        t0 = float(d) * DAY_S
        rid = f"{stratum}/day{d:03d}"
        series = to_windows(rows, width, t0=t0, t1=t0 + DAY_S, run_id=rid)
        truth = None
        if MISSING == "labels":
            truth_rows = to_records(raw, stratum, "deadline")
            truth = to_windows(truth_rows, width, t0=t0, t1=t0 + DAY_S, run_id=rid)
        if not ((series if truth is None else truth).n >= N_MIN).any():
            continue
        runs.append(
            Run(
                run_id=rid,
                split=split_of_day(d),
                workload=stratum,
                series=series,
                label_series=truth,
                extra={
                    "t_load_start": t0,
                    "day": d,
                    "n_requests": len(rows),
                    "n_without_ttft": int((rows["status"] != "ok").sum()),
                },
            )
        )
    return runs


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=REPO, capture_output=True, text=True).stdout.strip()


def registration_guard() -> str:
    """The commit of a committed, unmodified protocol; raises if the protocol is not committed."""
    proto = "docs/PROTOCOL_P4.md"
    tracked = subprocess.run(["git", "ls-files", "--error-unmatch", proto], cwd=REPO,
                             capture_output=True).returncode == 0  # fmt: skip
    clean = (
        subprocess.run(["git", "diff", "--quiet", "HEAD", "--", proto], cwd=REPO).returncode == 0
    )
    if not (tracked and clean):
        raise SystemExit(f"{proto} must be committed (and pushed) before the TEST days are read")
    return _git("rev-parse", "--short", "HEAD")


def write_digests(mode: str) -> Path:
    out = REPO / "data" / "production" / "chutes" / f"files_{mode}.sha256"
    out.parent.mkdir(parents=True, exist_ok=True)
    d0, d1 = DEV_DAYS if mode == "dev" else TEST_DAYS
    lines = []
    for tag, *_rest in STRATA:
        for f in sorted((EXTRACT / tag).glob("day*.parquet")):
            if d0 <= int(f.name[3:6]) < d1:
                digest = hashlib.sha256(f.read_bytes()).hexdigest()
                lines.append(f"{digest}  {f.relative_to(EXTRACT)}")
    out.write_text("\n".join(lines) + "\n")
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    ex = sub.add_parser("extract")
    g = ex.add_mutually_exclusive_group(required=True)
    g.add_argument("--dev", action="store_true")
    g.add_argument("--test", action="store_true")
    a = ap.parse_args()
    mode = "dev" if a.dev else "test"
    if mode == "test":
        commit = registration_guard()
        rec = REPO / "results" / "production" / "chutes" / "TEST_READ.txt"
        rec.parent.mkdir(parents=True, exist_ok=True)
        rec.write_text(f"TEST read: {time.strftime('%Y-%m-%d %H:%M:%S %z')} at commit {commit}\n")
    counts = extract(mode)
    RAW.mkdir(parents=True, exist_ok=True)
    (RAW / f"extract_{mode}.json").write_text(json.dumps(
        {"revision": REVISION, "days": DEV_DAYS if mode == "dev" else TEST_DAYS,
         "strata": [s[0] for s in STRATA], "rows": counts}, indent=1))  # fmt: skip
    print(f"{sum(counts.values())} requests written; digests in {write_digests(mode)}")


if __name__ == "__main__":
    main()
