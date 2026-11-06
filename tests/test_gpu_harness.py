"""The GPU study harness without a GPU: plans, arrival profiles, host roles and failures (F01-F04).

Runner tests start the CPU stand-in engine (``fake_server.py``) on local ports; none needs a GPU.
"""

from __future__ import annotations

import csv
import json
import math
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pytest

from scripts.gpu_experiment import arrivals
from scripts.gpu_experiment.engines import MODELS, EngineConfig, fits
from scripts.gpu_experiment.matrix import BLOCKS, CHARACTERIZATION, LATIN, dry_run_plan, plan

REPO = Path(__file__).resolve().parents[1]
RUN_CELL = [sys.executable, str(REPO / "scripts" / "gpu_experiment" / "run_cell.py")]


# --- the matrix -----------------------------------------------------------------------------


def test_memory_rule_refuses_configurations_that_barely_fit():
    assert fits("small", 24.0, 0.6)
    assert not fits("large", 24.0, 0.6)  # 14.2 GiB of weights in a 14.4 GiB share
    assert fits("large", 80.0, 0.6)


def test_plan_is_counterbalanced_complete_and_valid():
    firsts = [plan(machine=m)["runs"][0]["block"] for m in range(4)]
    blocks_first = {tuple(BLOCKS[LATIN[m][0]]) for m in range(4)}
    assert len(blocks_first) == 4 and firsts == [0, 0, 0, 0]
    p = plan(machine=0, gpu_gib=80.0)
    assert p["status"] == "planned, not executed" and p["lifecycle"] == "per-run"
    per_block: dict[tuple[str, str], int] = {}
    for r in p["runs"]:
        per_block[(r["engine"], r["model"])] = per_block.get((r["engine"], r["model"]), 0) + 1
        arrivals.profile_from_cell(r)  # every planned cell is a valid treatment
    assert set(per_block) == set(BLOCKS) and set(per_block.values()) == {9 * 3 + 14}
    assert len({r["seed"] for r in p["runs"]}) == len(p["runs"])
    det = [r for r in p["runs"] if r["cell"] == "detection" and r["engine"] == "vllm"]
    splits = [r["split"] for r in det if r["model"] == "small"]
    assert splits == ["train"] * 4 + ["cal_a"] * 2 + ["cal_b"] * 2 + ["test"] * 6
    small_gpu = plan(machine=0, gpu_gib=24.0)
    assert {d["model"] for d in small_gpu["dropped"]} == {"large"}
    # GPU-hours include the per-run engine lifecycle and the serving host's drain.
    assert p["gpu_hours"] == pytest.approx(len(p["runs"]) * (1200 + 300 + 122) / 3600, abs=0.1)


def test_planned_cells_name_their_treatments():
    cells = dict(CHARACTERIZATION)
    assert cells["sinusoid"]["profile"] == "sinusoid" and cells["sinusoid"]["amplitude"] == 0.2
    over = cells["overload-recovery"]
    assert over["profile"] == "step" and over["utilization"] == [0.6, 1.2, 0.6]
    assert cells["replay-production"]["source"] == arrivals.SOURCES[1]


def test_engine_commands_pin_model_revisions():
    for engine in ("vllm", "sglang"):
        cmd = EngineConfig(engine, "large").command()
        assert MODELS["large"]["id"] in cmd and MODELS["large"]["revision"] in cmd


# --- arrival profiles (F01) -------------------------------------------------------------------

C = 10.0  # capacity, requests per second


def cell(**kw: object) -> dict:
    base = {"cell": "t", "seed": 1, "duration_s": 1200.0, "source": "azure-2023-conv",
            "profile": "steady", "utilization": 0.7}  # fmt: skip
    base.update(kw)
    return base


SIN = {"profile": "sinusoid", "amplitude": 0.2, "period_s": 300.0}
STEP = {"profile": "step", "utilization": [0.6, 1.2, 0.6], "steps_s": [400.0, 300.0, 500.0]}


def test_sinusoid_has_the_planned_mean_period_and_amplitude():
    prof = arrivals.profile_from_cell(cell(**SIN))
    t = np.linspace(0, 1200, 120001)
    rate = prof.rate(t, C)
    assert rate.max() == pytest.approx(C * 0.9, rel=1e-6)
    assert rate.min() == pytest.approx(C * 0.5, rel=1e-6)
    assert prof.cumulative(1200.0, C) == pytest.approx(C * 0.7 * 1200)  # whole periods
    np.testing.assert_allclose(prof.rate(t[:1000] + 300.0, C), rate[:1000], atol=1e-9)
    y = prof.cumulative(t, C)
    np.testing.assert_allclose(prof.inverse(y, C), t, atol=1e-6)


def test_step_profile_applies_each_phase_and_recovers_on_time():
    prof = arrivals.profile_from_cell(cell(**STEP))
    assert prof.rate(399.999, C) == pytest.approx(6.0) and prof.rate(400.0, C) == pytest.approx(
        12.0
    )
    assert prof.rate(699.999, C) == pytest.approx(12.0) and prof.rate(700.0, C) == pytest.approx(
        6.0
    )
    lam = prof.cumulative(np.array([400.0, 700.0, 1200.0]), C)
    np.testing.assert_allclose(lam, [2400.0, 6000.0, 9000.0])
    np.testing.assert_allclose(prof.inverse(lam, C), [400.0, 700.0, 1200.0])


def even_base(monkeypatch: pytest.MonkeyPatch) -> None:
    """Replace the trace with evenly spaced arrivals, so the profile alone shapes the counts."""

    def base(n: int, dur: float, seed: int):  # type: ignore[no-untyped-def]
        u = np.arange(n) / n
        return u, np.full(n, 100), np.full(n, 50), {"segment": "even"}

    monkeypatch.setattr(arrivals, "_base_azure", base)


def test_time_change_reproduces_each_step_phase(monkeypatch: pytest.MonkeyPatch):
    even_base(monkeypatch)
    reqs, rec = arrivals.build_plan(cell(**STEP), C)
    t = np.array([r["t_offset"] for r in reqs])
    counts = [((t >= a) & (t < b)).sum() for a, b in ((0, 400), (400, 700), (700, 1200))]
    assert counts == pytest.approx([2400, 3600, 3000], abs=1)
    assert rec["requests"] == 9000 and rec["mean_rate_rps"] == pytest.approx(7.5)


def test_time_change_reproduces_the_sinusoid(monkeypatch: pytest.MonkeyPatch):
    even_base(monkeypatch)
    reqs, _ = arrivals.build_plan(cell(**SIN), C)
    t = np.array([r["t_offset"] for r in reqs])
    prof = arrivals.profile_from_cell(cell(**SIN))
    edges = np.arange(0, 1201, 37.5)
    counts, _ = np.histogram(t, bins=edges)
    np.testing.assert_allclose(counts, np.diff(prof.cumulative(edges, C)), atol=1.0)


def test_same_seed_same_plan_different_seed_same_treatment():
    a, ra = arrivals.build_plan(cell(**STEP), C)
    b, _ = arrivals.build_plan(cell(**STEP), C)
    c, rc = arrivals.build_plan(cell(**STEP, seed=2), C)
    assert a == b
    assert [r["t_offset"] for r in a] != [r["t_offset"] for r in c]
    assert ra["expected_requests"] == rc["expected_requests"] and ra["profile"] == rc["profile"]


@pytest.mark.parametrize("kw", [cell(), cell(**SIN), cell(**STEP), cell(prompt_scale=4.0)])
def test_every_request_falls_inside_the_run(kw: dict):
    reqs, rec = arrivals.build_plan(kw, C)
    t = np.array([r["t_offset"] for r in reqs])
    assert t.min() >= 0 and t.max() < 1200 and np.all(np.diff(t) >= 0)
    assert all(1 <= r["n_in"] <= 4096 and 1 <= r["n_out"] <= 1024 for r in reqs)
    assert rec["requests"] == len(reqs)


def test_long_prompts_are_scaled_then_capped_and_counted():
    base, _ = arrivals.build_plan(cell(), C)
    long_, rec = arrivals.build_plan(cell(prompt_scale=4.0), C)
    assert [r["t_offset"] for r in base] == [r["t_offset"] for r in long_]  # one factor changed
    expect = [min(4 * r["n_in"], 4096) for r in base]
    assert [r["n_in"] for r in long_] == pytest.approx(expect, abs=4)
    assert rec["capped_in"] == sum(4 * r["n_in"] > 4096 for r in base)


@pytest.mark.parametrize(
    "bad",
    [
        {"profile": "ramp"},
        {"source": "made-up"},
        {"profile": "step", "utilization": [0.6, 1.2], "steps_s": [600.0, 300.0, 300.0]},
        {"profile": "step", "utilization": [0.6, 1.2], "steps_s": [600.0, 500.0]},
        {"profile": "sinusoid", "amplitude": 0.8, "period_s": 300.0},
        {"profile": "sinusoid", "amplitude": 0.2, "period_s": 500.0},
        {"utilization": [0.6, 1.2]},
        {"utilization": -0.1},
        {"amplitude": 0.2},
        {"utlization": 0.7},
        {"utilization": True},
    ],
)
def test_malformed_treatments_fail_loudly(bad: dict):
    with pytest.raises(ValueError):
        arrivals.build_plan(cell(**bad), C)


def test_replay_plan_preserves_burstiness_and_records_caps():
    import pandas as pd

    from scripts.gpu_experiment.replay_plan import build

    rng = np.random.default_rng(0)
    ts = np.cumsum(rng.exponential(2.0, 500))
    df = pd.DataFrame({"Timestamp": ts, "Model": "ChatGPT",
                       "Request tokens": rng.integers(1, 9000, 500),
                       "Response tokens": rng.integers(0, 2000, 500)})  # fmt: skip
    reqs, tr = build(df, start_day=0.0, duration_s=100.0, target_rps=2.0)
    assert len(reqs) == 200 and tr["requests"] == 200
    offs = np.array([p["t_offset"] for p in reqs])
    assert offs[0] == 0.0 and offs[-1] < 100.0 and np.all(np.diff(offs) >= 0)
    g_trace = np.diff(ts[:200])
    np.testing.assert_allclose(np.diff(offs), g_trace * tr["time_factor"], rtol=1e-9)
    assert tr["capped_in"] == int((df["Request tokens"][:200] > 4096).sum())
    assert all(1 <= p["n_out"] <= 1024 for p in reqs)


def test_dry_run_plan_covers_every_profile_and_the_detection_splits():
    p = dry_run_plan()
    kinds = {r["profile"] for r in p["runs"]}
    sources = {r["source"] for r in p["runs"]}
    assert kinds == {"steady", "sinusoid", "step"} and sources == set(arrivals.SOURCES)
    det = [r["split"] for r in p["runs"] if r["cell"] == "detection"]
    assert det == ["train", "cal_a", "cal_b", "test"]
    assert "not a GPU experiment" in p["status"]


def test_minimum_plan_has_one_run_per_split_and_both_pilot_cells():
    """The minimum plan once had no CAL-A run (the analysis selects on CAL-A) and took two
    replicates of the steady cell instead of one steady and one replay run."""
    p = plan(minimum=True)
    cells = [(r["cell"], r["split"]) for r in p["runs"]]
    assert cells[:2] == [
        ("steady-u60", "characterization"),
        ("replay-production", "characterization"),
    ]
    assert [s for c, s in cells if c == "detection"] == ["train", "cal_a", "cal_b", "test"]
    assert {(r["engine"], r["model"]) for r in p["runs"]} == {("vllm", "small")}


def test_viable_plan_repeats_runs_and_covers_both_time_varying_profiles():
    p = plan(viable=True, gpu_gib=24.0)
    assert p["tier"] == "viable" and not p["dropped"]
    char = sorted(r["cell"] for r in p["runs"] if r["split"] == "characterization")
    assert char == ["overload-recovery", "sinusoid", "steady-u60", "steady-u60", "steady-u60"]
    det = [r["split"] for r in p["runs"] if r["cell"] == "detection"]
    assert det == ["train", "train", "cal_a", "cal_b", "test", "test", "test"]
    for r in p["runs"]:
        arrivals.profile_from_cell(r)
    assert p["gpu_hours"] == pytest.approx(12 * (1200 + 300 + 122) / 3600, abs=0.1)
    with pytest.raises(ValueError, match="at most one"):
        plan(minimum=True, viable=True)


def test_configuration_selection_refuses_a_campaign_without_cal_a():
    from experiments.evaluate import Splits, select
    from experiments.registry import BY_NAME

    with pytest.raises(ValueError, match="no CAL-A runs"):
        select(BY_NAME["sit-forecast"], Splits([], [], [], []), slo=1.0)


# --- the runner: roles, failures, interruption (F02-F04) -------------------------------------


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def fake_servers(port: int) -> list[int]:
    """PIDs of fake engines listening on ``port`` (orphans would show up here)."""
    pids = []
    for d in Path("/proc").iterdir():
        if not d.name.isdigit():
            continue
        try:
            cmd = (d / "cmdline").read_bytes().split(b"\0")
        except OSError:
            continue
        if any(c.endswith(b"fake_server.py") for c in cmd) and str(port).encode() in cmd:
            pids.append(int(d.name))
    return pids


def write_plan(tmp: Path, **kw: object) -> Path:
    run = {"run_id": "r1", "block": 0, "engine": "fake", "model": "small", "cell": "detection",
           "split": "test", "seed": 5, "duration_s": 6.0, "source": "azure-2023-conv",
           "profile": "steady", "utilization": 0.5, "max_out": 4, "time_scale": 0.05,
           "lifecycle": "per-run"}  # fmt: skip
    run.update(kw)
    path = tmp / "plan.json"
    path.write_text(json.dumps({"status": "test", "runs": [run]}))
    return path


def start_fake(port: int, *args: str) -> subprocess.Popen[bytes]:
    p = subprocess.Popen(
        [sys.executable, str(REPO / "scripts" / "gpu_experiment" / "fake_server.py"), "--port",
         str(port), *args], start_new_session=True,
    )  # fmt: skip
    for _ in range(100):
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
            return p
        except OSError:
            time.sleep(0.05)
    raise RuntimeError("fake server did not start")


def test_a_planned_run_needs_a_measured_capacity(tmp_path: Path):
    """The runner once defaulted to 10 requests per second when no capacity was given, which
    would silently run a different load than the plan's share of the measured capacity."""
    plan_path = write_plan(tmp_path)
    r = subprocess.run([*RUN_CELL, "--plan", str(plan_path), "--run-id", "r1", "--out-dir",
                        str(tmp_path / "out")], cwd=REPO, capture_output=True, text=True, timeout=60)  # fmt: skip
    assert r.returncode == 2 and "capacity" in r.stderr
    assert not (tmp_path / "out").exists()
    cap = tmp_path / "capacity.json"
    cap.write_text(json.dumps({"capacity_rps": -1.0}))
    r = subprocess.run([*RUN_CELL, "--plan", str(plan_path), "--run-id", "r1", "--capacity-file",
                        str(cap), "--out-dir", str(tmp_path / "out")], cwd=REPO,
                       capture_output=True, text=True, timeout=60)  # fmt: skip
    assert r.returncode == 2 and "positive" in r.stderr


def test_logprobs_reach_the_load_generator_and_count_tokens_per_event(tmp_path: Path):
    """Pilot step P3 runs a plan with --logprobs: the flag must reach the load generator, and the
    tokens of each streamed event must be counted (the stand-in sends one token per event)."""
    pytest.importorskip("httpx")
    port = free_port()
    subprocess.run([*RUN_CELL, "--dry-run", "--logprobs", "--port", str(port), "--out-dir",
                    str(tmp_path)], cwd=REPO, check=True, timeout=180)  # fmt: skip
    out = tmp_path / "dry-run"
    man = json.loads((out / "manifest.json").read_text())
    assert "--logprobs" in man["client"]["loadgen_cmd"]
    rows = [r for r in csv.DictReader((out / "requests.csv").open()) if r["status"] == "ok"]
    assert rows and {r["max_tokens_per_event"] for r in rows} == {"1"}


def test_a_crashing_load_generator_is_a_failure_not_an_interruption(tmp_path: Path):
    pytest.importorskip("httpx")
    from scripts.gpu_experiment import run_cell

    (tmp_path / "requests_plan.jsonl").write_text("{not json\n")
    cell = {"seed": 1, "time_scale": 0.05}
    rec = run_cell.load_part(cell, "http://127.0.0.1:9/v1/completions", "fake", tmp_path,
                             time.time() + 0.5, {"mean_rate_rps": 1.0})  # fmt: skip
    assert rec["loadgen_returncode"] not in (0, None)
    assert rec["failed"] and rec["interrupted"] is None


def test_single_host_dry_run(tmp_path: Path):
    pytest.importorskip("httpx")
    port = free_port()
    subprocess.run([*RUN_CELL, "--dry-run", "--capacity-rps", "8", "--port", str(port),
                    "--out-dir", str(tmp_path)], cwd=REPO, check=True, timeout=180)  # fmt: skip
    out = tmp_path / "dry-run"
    rows = list(csv.DictReader((out / "requests.csv").open()))
    plan_rows = (out / "requests_plan.jsonl").read_text().splitlines()
    assert len(rows) == len(plan_rows) >= 20 and {r["status"] for r in rows} == {"ok"}
    assert all(float(r["t_first"]) > float(r["t_send"]) for r in rows)
    assert all(r["n_out"] == r["n_out_req"] and r["n_out_source"] == "server_usage" for r in rows)
    man = json.loads((out / "manifest.json").read_text())
    assert man["executed_on_gpu"] is False and man["engine"] == "fake"
    assert man["server"]["lifecycle"]["mode"] == "per-run"
    assert man["server"]["lifecycle"]["warmup_requests"] == 16 and man["loadgen_on_serving_host"]
    assert man["server"]["metrics_available"] and man["interrupted"] is None
    # The plan on disk is the plan the arrivals module makes for this cell (manifest agrees).
    reqs, rec = arrivals.build_plan(man["cell"], man["capacity_rps"])
    assert [json.loads(x) for x in plan_rows] == reqs
    assert man["client"]["plan_record"]["requests"] == rec["requests"] == len(rows)
    metrics = list(csv.DictReader((out / "engine_metrics.csv").open()))
    assert metrics and "fake:num_requests_running" in metrics[0]
    assert fake_servers(port) == []


def test_client_role_never_starts_an_engine(tmp_path: Path):
    port = free_port()
    srv = start_fake(port)
    try:
        t0 = time.time() + 3.0
        r = subprocess.run(
            [*RUN_CELL, "--role", "client", "--url", f"http://127.0.0.1:{port}/v1/completions",
             "--plan", str(write_plan(tmp_path)), "--run-id", "r1", "--capacity-rps", "20",
             "--t0", f"{t0}", "--ready-timeout", "10", "--out-dir", str(tmp_path / "c")],
            cwd=REPO, capture_output=True, text=True, timeout=120,
        )  # fmt: skip
        assert r.returncode == 0, r.stderr
        assert fake_servers(port) == [srv.pid]  # only the remote one
    finally:
        os.killpg(srv.pid, signal.SIGTERM)
        srv.wait(timeout=10)
    out = tmp_path / "c" / "r1"
    names = {p.name for p in out.iterdir()}
    assert "requests.csv" in names and not names & {"server.log", "sysmon.csv", "schedule.json"}
    man = json.loads((out / "manifest_client.json").read_text())
    assert man["engine_started"] is False and man["served_models"] == ["fake"]
    rows = list(csv.DictReader((out / "requests.csv").open()))
    assert rows and {r["status"] for r in rows} == {"ok"}


def test_client_fails_cleanly_when_the_server_is_down(tmp_path: Path):
    r = subprocess.run(
        [*RUN_CELL, "--role", "client", "--url", f"http://127.0.0.1:{free_port()}/v1/completions",
         "--plan", str(write_plan(tmp_path)), "--run-id", "r1", "--t0", f"{time.time() + 30}",
         "--capacity-rps", "20", "--ready-timeout", "2", "--out-dir", str(tmp_path / "c")],
        cwd=REPO, capture_output=True, text=True, timeout=60,
    )  # fmt: skip
    assert r.returncode == 3
    man = json.loads((tmp_path / "c" / "r1" / "manifest_client.json").read_text())
    assert "not ready" in man["failed"] and not (tmp_path / "c" / "r1" / "requests.csv").exists()


def test_client_refuses_a_server_with_the_wrong_model(tmp_path: Path):
    port = free_port()
    srv = start_fake(port, "--served-model", "some-other-model")
    try:
        r = subprocess.run(
            [*RUN_CELL, "--role", "client", "--url", f"http://127.0.0.1:{port}/v1/completions",
             "--plan", str(write_plan(tmp_path)), "--run-id", "r1", "--t0", f"{time.time() + 30}",
             "--capacity-rps", "20", "--ready-timeout", "5", "--out-dir", str(tmp_path / "c")],
            cwd=REPO, capture_output=True, text=True, timeout=60,
        )  # fmt: skip
    finally:
        os.killpg(srv.pid, signal.SIGTERM)
        srv.wait(timeout=10)
    assert r.returncode == 3
    man = json.loads((tmp_path / "c" / "r1" / "manifest_client.json").read_text())
    assert "not the planned model 'fake'" in man["failed"]


def test_missing_telemetry_endpoint_is_recorded_not_fatal(tmp_path: Path):
    port = free_port()
    plan_path = write_plan(tmp_path, fake_engine={"no_metrics": True})
    r = subprocess.run([*RUN_CELL, "--plan", str(plan_path), "--run-id", "r1", "--capacity-rps",
                        "20", "--port", str(port), "--out-dir", str(tmp_path / "camp")],
                       cwd=REPO, capture_output=True, text=True, timeout=120)  # fmt: skip
    assert r.returncode == 0, r.stderr
    man = json.loads((tmp_path / "camp" / "r1" / "manifest.json").read_text())
    assert man["server"]["metrics_available"] is False
    rows = list(csv.DictReader((tmp_path / "camp" / "r1" / "engine_metrics.csv").open()))
    assert rows and all(v == "" for r_ in rows for k, v in r_.items() if k != "t")
    index = json.loads((tmp_path / "camp" / "campaign.json").read_text())
    assert index["runs"][0]["status"] == "complete" and index["runs"][0]["excluded"] is None


def test_interrupted_run_is_recorded_cleaned_up_and_excluded(tmp_path: Path):
    port = free_port()
    plan_path = write_plan(tmp_path, duration_s=30.0)
    camp = tmp_path / "camp"
    p = subprocess.Popen([*RUN_CELL, "--plan", str(plan_path), "--run-id", "r1", "--capacity-rps",
                          "20", "--port", str(port), "--out-dir", str(camp)], cwd=REPO,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE)  # fmt: skip
    req = camp / "r1" / "requests.csv"
    deadline = time.time() + 60
    while time.time() < deadline and (not req.exists() or len(req.read_text().splitlines()) < 20):
        time.sleep(0.2)
    p.send_signal(signal.SIGTERM)
    p.communicate(timeout=120)
    assert p.returncode == 130
    man = json.loads((camp / "r1" / "manifest.json").read_text())
    assert man["interrupted"]
    rows = list(csv.DictReader(req.open()))
    planned = (camp / "r1" / "requests_plan.jsonl").read_text().splitlines()
    assert len(rows) == len(planned) and len({r["rid"] for r in rows}) == len(planned)
    assert "not_sent" in {r["status"] for r in rows}
    assert fake_servers(port) == []  # the engine and its side processes were stopped
    index = json.loads((camp / "campaign.json").read_text())
    assert index["runs"][0]["status"] == "interrupted" and index["runs"][0]["excluded"]
    check = (
        "from pathlib import Path; from experiments.data import load_campaign as L; import sys\n"
        "try:\n    L(Path(sys.argv[1]))\nexcept RuntimeError as e:\n    print('raised', e)\n"
        "print('kept', len(L(Path(sys.argv[1]), on_excluded='skip')))"
    )
    env = dict(os.environ, SIT_TIME_SCALE="0.05")
    out = subprocess.run([sys.executable, "-c", check, str(camp)], cwd=REPO, env=env,
                         capture_output=True, text=True, check=True).stdout  # fmt: skip
    assert "raised" in out and "interrupted" in out and "kept 0" in out


def test_malformed_cell_fails_before_anything_starts(tmp_path: Path):
    plan_path = write_plan(tmp_path, profile="ramp")
    r = subprocess.run([*RUN_CELL, "--plan", str(plan_path), "--run-id", "r1", "--out-dir",
                        str(tmp_path / "camp")], cwd=REPO, capture_output=True, text=True,
                       timeout=60)  # fmt: skip
    assert r.returncode != 0 and "profile must be one of" in r.stderr
    assert not (tmp_path / "camp").exists()


def test_interference_logs_merge_with_one_episode_numbering(tmp_path: Path):
    from scripts.cpu_testbed.interferer import Episode
    from scripts.gpu_experiment.run_cell import merge_interference

    sched = [Episode("cpu", 10.0, 0.0, 5.0, 0.5), Episode("gpu-copy", 30.0, 0.0, 5.0, 0.5),
             Episode("membw", 50.0, 0.0, 5.0, 0.5)]  # fmt: skip
    for name, eps in (("interference_cpu.jsonl", [sched[0], sched[2]]),
                      ("interference_gpu.jsonl", [sched[1]])):  # fmt: skip
        with open(tmp_path / name, "w") as fh:
            for i, e in enumerate(eps):  # each interferer numbers its own episodes from 0
                for kind, t in (("start", e.start_s), ("end", e.end_s)):
                    fh.write(json.dumps({"event": kind, "episode": i, "wall": 1000 + t,
                                         "kind": e.kind, "start_s": e.start_s}) + "\n")  # fmt: skip
    assert merge_interference(tmp_path, sched) == 6
    evs = [json.loads(x) for x in (tmp_path / "interference.jsonl").read_text().splitlines()]
    assert [(e["episode"], e["kind"]) for e in evs if e["event"] == "start"] == [
        (0, "cpu"), (1, "gpu-copy"), (2, "membw")]  # fmt: skip
    assert math.isclose(evs[-1]["wall"], 1055.0)


# --- found by the remediation's reliability audit -----------------------------------------------

FAKE_SMI = """#!/usr/bin/env bash
# A stand-in for nvidia-smi: inventory, memory readings and a 1 Hz logger.
case "$*" in
  *"--query-gpu=memory.used"*) echo 1000 ;;
  *"-l 1"*) [ "${FAKE_SMI_IGNORE_TERM:-0}" = "1" ] && trap '' TERM
            echo "timestamp, utilization.gpu [%]"
            while true; do echo "$(date +%s), 50 %"; sleep 1; done ;;
  *"--query-gpu=name"*) echo "Fake GPU, 1.0, 81920 MiB, 00000000:00:00.0, 1980 MHz, 700 W" ;;
  *) exit 1 ;;
esac
"""


def _fake_smi_env(tmp_path: Path, **extra: str) -> dict[str, str]:
    b = tmp_path / "bin"
    b.mkdir(exist_ok=True)
    (b / "nvidia-smi").write_text(FAKE_SMI)
    (b / "nvidia-smi").chmod(0o755)
    return {**os.environ, "PATH": f"{b}:{os.environ['PATH']}", **extra}


def _dry_cell(split: str = "train") -> dict:
    return dict(next(c for c in dry_run_plan()["runs"] if c["split"] == split))


def test_a_crashed_interferer_fails_the_run_and_its_log_is_kept(tmp_path: Path):
    """Before the fix the run was indexed complete with no interference at all (the GPU
    interferer cannot run here: no GPU, and its failure was discarded)."""
    pytest.importorskip("httpx")
    cell = _dry_cell()
    cell["interference"] = ["gpu-train"]
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"status": "test", "runs": [cell]}))
    r = subprocess.run([*RUN_CELL, "--plan", str(plan), "--run-id", cell["run_id"],
                        "--capacity-rps", "160", "--port", str(free_port()), "--out-dir",
                        str(tmp_path / "camp")], cwd=REPO, env=_fake_smi_env(tmp_path),
                       capture_output=True, text=True, timeout=300)  # fmt: skip
    assert r.returncode == 3, r.stderr[-2000:]
    run = tmp_path / "camp" / cell["run_id"]
    man = json.loads((run / "manifest.json").read_text())
    assert "interferer-gpu exited with code" in man["failed"]
    assert (run / "side-interferer-gpu.log").exists()
    idx = json.loads((tmp_path / "camp" / "campaign.json").read_text())["runs"][0]
    assert idx["status"] == "failed" and idx["excluded"]


def test_stop_kills_children_left_behind_by_a_dead_leader():
    from scripts.gpu_experiment import run_cell

    # The leader starts a long-running child in its own group and exits at once.
    leader = run_cell.spawn([sys.executable, "-c", "import subprocess, sys; subprocess.Popen("
                             "[sys.executable, '-c', 'import time; time.sleep(600)']); print('ok')"],
                            stdout=subprocess.PIPE)  # fmt: skip
    leader.wait(timeout=30)
    time.sleep(0.5)
    assert run_cell.group_members(leader.pid), "the orphaned child should still be running"
    run_cell.stop(leader, 5)
    assert run_cell.group_members(leader.pid) == []


def test_a_signal_during_cleanup_still_stops_the_engine_and_writes_the_manifest(tmp_path: Path):
    """The GPU logger ignores SIGTERM (a hung driver call), so teardown is slow; a SIGTERM to the
    runner during teardown used to raise there, losing the manifest and leaving the engine up."""
    pytest.importorskip("httpx")
    cell = _dry_cell()
    cell["interference"] = []
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"status": "test", "runs": [cell]}))
    port = free_port()
    p = subprocess.Popen([*RUN_CELL, "--plan", str(plan), "--run-id", cell["run_id"],
                          "--capacity-rps", "160", "--port", str(port), "--out-dir",
                          str(tmp_path / "camp")], cwd=REPO,
                         env=_fake_smi_env(tmp_path, FAKE_SMI_IGNORE_TERM="1"),
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE)  # fmt: skip
    run = tmp_path / "camp" / cell["run_id"]
    deadline = time.time() + 240
    while time.time() < deadline and not (run / "loadgen.log").exists():
        time.sleep(0.2)  # the load generator has finished: cleanup is under way
    time.sleep(1.0)
    p.send_signal(signal.SIGTERM)
    p.wait(timeout=120)
    man = json.loads((run / "manifest.json").read_text())
    assert man["interrupted"] and "during cleanup" in man["interrupted"]
    assert fake_servers(port) == []
    idx = json.loads((tmp_path / "camp" / "campaign.json").read_text())["runs"][0]
    assert idx["status"] == "interrupted"


def test_merge_refuses_different_t0_on_the_two_hosts(tmp_path: Path):
    from scripts.gpu_experiment import run_cell

    cell = {**_dry_cell(), "run_id": "r1"}
    srv, cli = tmp_path / "s" / "r1", tmp_path / "c" / "r1"
    srv.mkdir(parents=True)
    cli.mkdir(parents=True)
    clock = {"offset_s": 0.001}
    (srv / "manifest_server.json").write_text(json.dumps({"host": "a", "inventory": {},
                                                          "clock": clock, "t0": 1000.0}))  # fmt: skip
    (cli / "manifest_client.json").write_text(json.dumps({"host": "b", "inventory": {},
                                                          "clock": clock, "url": "u",
                                                          "t0": 4600.0, "t_end": 5000.0}))  # fmt: skip
    run_cell.merge(cell, srv, cli, tmp_path / "m" / "r1", 160.0)
    man = json.loads((tmp_path / "m" / "r1" / "manifest.json").read_text())
    assert "different T0" in man["failed"]


def test_a_stale_engine_on_the_port_is_refused(tmp_path: Path):
    from scripts.gpu_experiment import run_cell

    port = free_port()
    srv = start_fake(port)
    try:
        side = run_cell.ServerSide({**_dry_cell(), "interference": []}, tmp_path, port)
        with pytest.raises(RuntimeError, match="already in use"):
            side.start()
    finally:
        os.killpg(srv.pid, signal.SIGTERM)
        srv.wait(timeout=10)


def test_a_run_folder_without_a_manifest_is_incomplete_and_the_loader_says_so(tmp_path: Path):
    from scripts.gpu_experiment.campaign_index import run_status

    (tmp_path / "r1").mkdir()
    assert run_status(tmp_path / "r1")[0] == "incomplete"
    assert run_status(tmp_path / "never-started")[0] == "planned"
    (tmp_path / "campaign.json").write_text(json.dumps({"runs": [
        {"run_id": "r1", "split": "train"}]}))  # fmt: skip
    code = ("import sys; from pathlib import Path; from experiments.data import load_campaign\n"
            "load_campaign(Path(sys.argv[1]))")  # fmt: skip
    r = subprocess.run([sys.executable, "-c", code, str(tmp_path)], cwd=REPO,
                       capture_output=True, text=True, timeout=60)  # fmt: skip
    assert r.returncode != 0 and "without a manifest" in r.stderr


def _fidelity_run(tmp_path: Path, sends: list[float], planned: list[int]) -> Path:
    run = tmp_path / "run"
    run.mkdir(parents=True)
    with open(run / "offered_load.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["t_start_s", "t_end_s", "planned_requests", "target_requests"])
        for k, n in enumerate(planned):
            w.writerow([k * 15.0, (k + 1) * 15.0, n, float(n)])
    with open(run / "requests.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["rid", "t_send", "status", "sched_delay_ms"])
        for i, t in enumerate(sends):
            w.writerow([i, 1000.0 + t, "ok", 1.0])
    (run / "plan_record.json").write_text(
        json.dumps(
            {"profile": {"kind": "steady"}, "capacity_rps": 1.0, "duration_s": 15.0 * len(planned)}
        )
    )
    return run


def test_a_run_whose_sends_missed_the_plan_is_not_realized_and_excluded(tmp_path: Path):
    """CI once saw an overloaded stand-in client fall behind its schedule; such a run must not
    count as the treatment its cell names (fidelity.py, the loader, the campaign index)."""
    from experiments.data import Run, exclusion_reason
    from scripts.gpu_experiment.campaign_index import run_status
    from scripts.gpu_experiment.fidelity import not_realized_reason, treatment_fidelity

    planned = [10, 10, 10, 10]
    on_time = [k * 15.0 + 1.0 + i for k in range(4) for i in range(10)]
    good = treatment_fidelity(_fidelity_run(tmp_path / "a", on_time, planned), 1000.0)
    assert good["realized"] and good["windows_within_tolerance"] == 1.0
    assert not_realized_reason(good) is None
    # a stall: six of window 1's sends slip into window 2
    late = [t + (16.0 if 15.0 <= t < 21.0 else 0.0) for t in on_time]
    run = _fidelity_run(tmp_path / "b", late, planned)
    bad = treatment_fidelity(run, 1000.0)
    assert not bad["realized"] and bad["windows_within_tolerance"] == 0.5
    assert [w["window"] for w in bad["windows_out_of_tolerance"]] == [1, 2]
    reason = not_realized_reason(bad)
    assert reason and "re-run with the same seed" in reason
    man = {"run_id": "r", "treatment_not_realized": reason}
    (run / "manifest.json").write_text(json.dumps(man))
    assert run_status(run)[0] == "not realized"
    from sit.windows import windows_from_requests

    series = windows_from_requests(np.array([1.0]), np.array([0.1]), 15.0)
    excluded = exclusion_reason(Run("r", "test", "conv", series, extra=man))
    assert excluded and excluded.startswith("planned treatment not realized")
    # requests that were never sent also mean the treatment was not delivered
    short = treatment_fidelity(_fidelity_run(tmp_path / "c", on_time[:-3], planned), 1000.0)
    assert not short["realized"]
