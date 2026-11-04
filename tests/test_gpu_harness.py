"""The GPU study harness, exercised without a GPU (plan generation and a fake-engine dry run)."""

from __future__ import annotations

import csv
import json
import math
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.gpu_experiment.engines import MODELS, EngineConfig, fits
from scripts.gpu_experiment.matrix import BLOCKS, LATIN, plan

REPO = Path(__file__).resolve().parents[1]


def test_memory_rule_refuses_configurations_that_barely_fit():
    assert fits("small", 24.0, 0.6)
    assert not fits("large", 24.0, 0.6)  # 14.2 GiB of weights in a 14.4 GiB share
    assert fits("large", 80.0, 0.6)


def test_plan_is_counterbalanced_and_complete():
    firsts = [plan(machine=m)["runs"][0]["block"] for m in range(4)]
    blocks_first = {tuple(BLOCKS[LATIN[m][0]]) for m in range(4)}
    assert len(blocks_first) == 4 and firsts == [0, 0, 0, 0]
    p = plan(machine=0, gpu_gib=80.0)
    assert p["status"] == "planned, not executed"
    per_block = {}
    for r in p["runs"]:
        per_block[(r["engine"], r["model"])] = per_block.get((r["engine"], r["model"]), 0) + 1
    assert set(per_block) == set(BLOCKS) and set(per_block.values()) == {9 * 3 + 14}
    assert len({r["seed"] for r in p["runs"]}) == len(p["runs"])
    det = [r for r in p["runs"] if r["cell"] == "detection" and r["engine"] == "vllm"]
    splits = [r["split"] for r in det if r["model"] == "small"]
    assert splits == ["train"] * 4 + ["cal_a"] * 2 + ["cal_b"] * 2 + ["test"] * 6
    small_gpu = plan(machine=0, gpu_gib=24.0)
    assert {d["model"] for d in small_gpu["dropped"]} == {"large"}


def test_engine_commands_pin_model_revisions():
    for engine in ("vllm", "sglang"):
        cmd = EngineConfig(engine, "large").command()
        assert MODELS["large"]["id"] in cmd and MODELS["large"]["revision"] in cmd


def test_dry_run_end_to_end(tmp_path):
    pytest.importorskip("httpx")
    subprocess.run(
        [sys.executable, "scripts/gpu_experiment/run_cell.py", "--dry-run", "--capacity-rps", "8",
         "--out-dir", str(tmp_path)],
        cwd=REPO, check=True, timeout=120,
    )  # fmt: skip
    out = tmp_path / "dry-run"
    rows = list(csv.DictReader((out / "requests.csv").open()))
    assert len(rows) >= 20
    ok = [r for r in rows if r["status"] == "ok"]
    assert len(ok) == len(rows)
    ttft = [float(r["t_first"]) - float(r["t_send"]) for r in ok]
    assert all(t > 0 for t in ttft)
    assert all(int(r["n_chunks"]) == int(r["n_out_req"]) for r in ok)
    assert all(math.isfinite(float(r["itl_p95_ms"])) for r in ok if int(r["n_chunks"]) > 1)
    man = json.loads((out / "manifest.json").read_text())
    assert man["executed_on_gpu"] is False and man["engine"] == "fake"
    metrics = list(csv.DictReader((out / "engine_metrics.csv").open()))
    assert metrics and "fake:num_requests_running" in metrics[0]


def test_replay_plan_preserves_burstiness_and_records_caps():
    import numpy as np
    import pandas as pd

    from scripts.gpu_experiment.replay_plan import build

    rng = np.random.default_rng(0)
    ts = np.cumsum(rng.exponential(2.0, 500))
    df = pd.DataFrame({"Timestamp": ts, "Model": "ChatGPT",
                       "Request tokens": rng.integers(1, 9000, 500),
                       "Response tokens": rng.integers(0, 2000, 500)})  # fmt: skip
    plan, tr = build(df, start_day=0.0, duration_s=100.0, target_rps=2.0)
    assert len(plan) == 200 and tr["requests"] == 200
    offs = np.array([p["t_offset"] for p in plan])
    assert offs[0] == 0.0 and offs[-1] < 100.0 and np.all(np.diff(offs) >= 0)
    # Inter-arrival ratios are preserved: compressed gaps are a constant multiple of the trace's.
    g_trace = np.diff(ts[:200])
    np.testing.assert_allclose(np.diff(offs), g_trace * tr["time_factor"], rtol=1e-9)
    assert tr["capped_in"] == int((df["Request tokens"][:200] > 4096).sum())
    assert all(1 <= p["n_out"] <= 1024 for p in plan)
