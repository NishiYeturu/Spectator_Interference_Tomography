"""The outputs file -> windows CSV -> `sit fit` path: the platform's own windows as training data."""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pytest
from ops_helpers import T0, run, windows, workload

from sit.cli import main as cli_main
from sit.io import load_bundle, read_windows_csv
from sit.ops.engine import Engine, EngineConfig
from sit.ops.events import Event, Phase
from sit.ops.export import export_windows
from sit.ops.slo import parse_slo_config

SLO = parse_slo_config(
    {
        "apiVersion": "sit/v1",
        "kind": "SLOConfig",
        "revision": "t",
        "slos": [
            {
                "name": "ttft",
                "objective": 0.95,
                "sli": {"type": "latency", "metric": "ttft", "threshold": "2s"},
            }
        ],
    }
)


def _write_outputs(recs, path: Path, duplicate_every: int = 0) -> None:  # type: ignore[no-untyped-def]
    with open(path, "w") as fh:
        for i, r in enumerate(recs):
            line = json.dumps({"type": "WindowRecord", **r.as_dict()}, default=str) + "\n"
            fh.write(line)
            if duplicate_every and i % duplicate_every == 0:
                fh.write(line)  # a window closed again by recovery replay


def test_export_reproduces_counts_quantiles_and_means(tmp_path: Path) -> None:
    eng = Engine(EngineConfig(width_s=20.0, allowed_lateness_s=5.0, request_timeout_s=60.0,
                              dedup_retention_s=120.0, t0=T0), SLO)  # fmt: skip
    recs = windows(run(eng, workload(3, n=300, streams=("chat/a",), span_s=600.0)))
    out = tmp_path / "outputs.ndjson"
    _write_outputs(recs, out, duplicate_every=4)
    info = export_windows(out, "chat/a", "ttft", tmp_path / "w.csv")
    assert info["duplicates"] == len(range(0, len(recs), 4))
    assert info["windows"] == len(recs) and info["missing_windows"] == 0
    s = read_windows_csv(tmp_path / "w.csv", width=20.0)
    for i, r in enumerate(recs):
        n, q = r.latency["ttft"]
        assert s.n[i] == n
        assert np.allclose(s.q[i], q, equal_nan=True)
        assert (math.isnan(s.mean[i]) and n == 0) or math.isclose(s.mean[i], r.latency_mean["ttft"])


def test_window_mean_is_the_mean_of_successful_requests() -> None:
    eng = Engine(EngineConfig(width_s=10.0, allowed_lateness_s=1.0, request_timeout_s=30.0,
                              dedup_retention_s=60.0, t0=T0), SLO)  # fmt: skip
    evs = []
    for i, ttft in enumerate((0.5, 1.5, 4.0)):
        t = T0 + 1.0 + i
        evs += [Event("chat/a", f"r{i}", Phase.ARRIVED, t, streaming=True),
                Event("chat/a", f"r{i}", Phase.FIRST_TOKEN, t + ttft),
                Event("chat/a", f"r{i}", Phase.COMPLETED, t + ttft + 0.1, output_tokens=3)]  # fmt: skip
    evs.append(Event("chat/a", "bad", Phase.ARRIVED, T0 + 2.0, streaming=True))
    evs.append(Event("chat/a", "bad", Phase.FAILED, T0 + 3.0, error_class="server"))
    eng.ingest(evs)
    w = [o for o in eng.advance(T0 + 25.0) if hasattr(o, "latency_mean")]
    assert math.isclose(w[0].latency_mean["ttft"], (0.5 + 1.5 + 4.0) / 3)
    assert w[0].as_dict()["latency"]["ttft"]["mean"] == w[0].latency_mean["ttft"]


def test_differing_duplicates_are_refused(tmp_path: Path) -> None:
    eng = Engine(EngineConfig(width_s=20.0, allowed_lateness_s=5.0, request_timeout_s=60.0,
                              dedup_retention_s=120.0, t0=T0), SLO)  # fmt: skip
    recs = windows(run(eng, workload(5, n=60, streams=("chat/a",), span_s=200.0)))
    out = tmp_path / "o.ndjson"
    _write_outputs(recs, out)
    d = recs[0].as_dict()
    d["counts"]["ok"] += 1
    with open(out, "a") as fh:
        fh.write(json.dumps({"type": "WindowRecord", **d}, default=str) + "\n")
    with pytest.raises(ValueError, match="different content"):
        export_windows(out, "chat/a", "ttft", tmp_path / "w.csv")


def test_exported_windows_fit_a_detector_bundle_the_service_can_load(tmp_path: Path) -> None:
    """End to end: platform windows (a calm hour, then a slowdown) -> CSV -> `sit fit` -> bundle."""
    eng = Engine(EngineConfig(width_s=20.0, allowed_lateness_s=5.0, request_timeout_s=60.0,
                              dedup_retention_s=120.0, t0=T0), SLO)  # fmt: skip
    inputs = workload(11, n=4000, streams=("chat/a",), span_s=7200.0, p_drop_terminal=0.0,
                      p_drop_phase=0.0, p_dup=0.0, slow_from=5400.0)  # fmt: skip
    recs = windows(run(eng, inputs))
    out = tmp_path / "outputs.ndjson"
    _write_outputs(recs, out)
    half = T0 + 3600.0
    export_windows(out, "chat/a", "ttft", tmp_path / "train.csv", t_to=half)
    export_windows(out, "chat/a", "ttft", tmp_path / "cal.csv", t_from=half)
    rc = cli_main(["fit", "--train", str(tmp_path / "train.csv"), str(tmp_path / "cal.csv"),
                   "--cal", str(tmp_path / "train.csv"), "--width", "20", "--slo", "2.0",
                   "--horizon", "3", "--n-min", "5", "--out", str(tmp_path / "det.bundle")])  # fmt: skip
    assert rc == 0
    model, _cal, n_min = load_bundle(tmp_path / "det.bundle")
    assert n_min == 5 and model.horizon == 3
