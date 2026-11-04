"""Build a replayable request list from a public LLM inference trace.

Arrival times keep the trace's real burstiness: we take a contiguous segment of the trace,
starting at a seeded random offset (wrapping around the end), and rescale time so the mean
arrival rate equals the target rate. Prompt and output lengths are the trace's token counts
divided by ``length_scale`` (the testbed is a 2-vCPU machine, so requests are shortened while
keeping the shape of the length distributions).
"""

from __future__ import annotations

import csv
import json
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

import numpy as np

TRACE_DIR = Path(__file__).resolve().parents[2] / "data" / "traces"
TRACES = {
    "conv": TRACE_DIR / "AzureLLMInferenceTrace_conv.csv",
    "code": TRACE_DIR / "AzureLLMInferenceTrace_code.csv",
}


@dataclass(frozen=True)
class Request:
    rid: int
    t_offset: float  # seconds after the run's load start
    n_in: int
    n_out: int


def _read_trace(path: Path) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    ts, cin, cout = [], [], []
    with open(path, newline="") as fh:
        for row in csv.DictReader(fh):
            raw = row["TIMESTAMP"].strip()
            if "." in raw:  # trim to microseconds for strptime
                head, frac = raw.split(".", 1)
                raw = f"{head}.{frac[:6]}"
                fmt = "%Y-%m-%d %H:%M:%S.%f"
            else:
                fmt = "%Y-%m-%d %H:%M:%S"
            ts.append(datetime.strptime(raw, fmt).timestamp())
            cin.append(int(row["ContextTokens"]))
            cout.append(int(row["GeneratedTokens"]))
    t = np.asarray(ts, dtype=float)
    order = np.argsort(t, kind="stable")
    return t[order] - t[order][0], np.asarray(cin)[order], np.asarray(cout)[order]


def build_requests(
    trace: str,
    duration_s: float,
    rate: float,
    seed: int,
    length_scale: float = 16.0,
    min_in: int = 8,
    max_in: int = 512,
    min_out: int = 4,
    max_out: int = 64,
) -> list[Request]:
    t, cin, cout = _read_trace(TRACES[trace])
    span = float(t[-1])
    natural_rate = len(t) / span
    speed = rate / natural_rate  # >1 compresses trace time
    need = duration_s * speed  # trace seconds needed
    rng = np.random.default_rng(seed)
    start = float(rng.uniform(0.0, span))
    out: list[Request] = []
    covered = 0.0
    lap = 0
    while covered < need:
        seg = (t >= start) if lap == 0 else np.ones_like(t, dtype=bool)
        idx = np.flatnonzero(seg)
        base = t[idx[0]] if lap == 0 else 0.0
        for i in idx:
            rel = covered + (t[i] - base)
            if rel >= need:
                break
            out.append(
                Request(
                    rid=len(out),
                    t_offset=rel / speed,
                    n_in=int(np.clip(round(cin[i] / length_scale), min_in, max_in)),
                    n_out=int(np.clip(round(cout[i] / length_scale), min_out, max_out)),
                )
            )
        covered += span - base
        lap += 1
    return out


def save_requests(reqs: list[Request], path: Path) -> None:
    path.write_text("\n".join(json.dumps(asdict(r)) for r in reqs) + "\n")
