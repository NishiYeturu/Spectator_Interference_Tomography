"""Build a replayable request list from a public LLM inference trace.

Arrival times keep the trace's real burstiness: we take ``round(rate * duration_s)`` consecutive
requests of the trace, starting at a seeded random time (wrapping around the end), and rescale
their timestamps uniformly so that they span exactly ``duration_s``. Every run therefore has mean
arrival rate exactly ``rate``, while the relative timing of arrivals within the segment is the
trace's own. (Before deviation D4 the rescaling factor came from the whole trace's average rate,
so a segment's mean rate could differ from the target by about 30% either way.) Prompt and
output lengths are the trace's token counts divided by ``length_scale`` (the testbed is a 2-vCPU
machine, so requests are shortened while keeping the shape of the length distributions).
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
    if duration_s <= 0 or rate <= 0:
        raise ValueError("duration_s and rate must be positive")
    t, cin, cout = _read_trace(TRACES[trace])
    span = float(t[-1])
    n_trace = len(t)
    gap = span / max(n_trace - 1, 1)  # spacing used where the segment wraps around the end
    n = max(round(rate * duration_s), 1)
    rng = np.random.default_rng(seed)
    first = int(np.searchsorted(t, float(rng.uniform(0.0, span))))
    pos = first + np.arange(n + 1)
    idx = pos % n_trace
    lap = pos // n_trace
    tt = t[idx] + lap * (span + gap)  # continuous time across wrap-arounds
    rel = tt - tt[0]
    scale = duration_s / float(rel[-1])  # request n+1 would arrive exactly at the end
    return [
        Request(
            rid=k,
            t_offset=float(rel[k] * scale),
            n_in=int(np.clip(round(cin[i] / length_scale), min_in, max_in)),
            n_out=int(np.clip(round(cout[i] / length_scale), min_out, max_out)),
        )
        for k, i in enumerate(idx[:-1])
    ]


def save_requests(reqs: list[Request], path: Path) -> None:
    path.write_text("\n".join(json.dumps(asdict(r)) for r in reqs) + "\n")
