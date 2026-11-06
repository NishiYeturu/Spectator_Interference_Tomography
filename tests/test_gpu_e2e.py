"""The documented GPU workflow end to end on the CPU stand-in engine (audit F03, gate G2).

plan -> traffic -> engine -> measurements -> manifests -> campaign index -> load_campaign ->
registered analysis -> results, including the two-host path for the TEST run. About four minutes;
``make test-e2e`` runs it, and CI runs it on the oldest and newest supported Python.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]


@pytest.mark.e2e
def test_fake_engine_campaign_through_the_registered_analysis(tmp_path: Path):
    pytest.importorskip("httpx")
    out = tmp_path / "gpu-dry"
    r = subprocess.run(
        [sys.executable, "scripts/gpu_experiment/dry_run.py", "--out-dir", str(out)],
        cwd=REPO, capture_output=True, text=True, timeout=1500,
    )  # fmt: skip
    assert r.returncode == 0, r.stdout[-3000:] + r.stderr[-3000:]
    s = json.loads((out / "summary.json").read_text())
    assert set(s["index_status"].values()) == {"complete"}
    for run_id, info in s["runs"].items():
        t = info["treatment"]
        assert t["sent"] == t["planned"], run_id
        assert t["windows_within_tolerance"] >= 0.95, run_id
        assert set(t["statuses"]) == {"ok"}, run_id
        if t["profile"] in ("step", "sinusoid"):
            # Realized phase rates follow the profile; what remains is the source's burstiness.
            assert t["phase_max_rel_error"] < 0.25, run_id
    test_run = next(v for v in s["runs"].values() if v["split"] == "test")
    assert test_run["client_role_dir"] == "client-side"
    a = s["analysis"]
    assert a["splits"]["test"] and a["splits"]["train"] and a["test_episode_rows"] > 0
    assert {"runs.csv", "episodes.csv", "meta.json"} <= set(a["files"])
    meta = json.loads((out / "results" / "fake-small" / "meta.json").read_text())
    assert meta["campaign_dir"] == "fake-small" or meta["campaign_dir"].endswith("fake-small")


@pytest.mark.e2e
def test_capacity_probe_stops_below_the_fake_engines_batch_limit(tmp_path: Path):
    """Pilot step P2 on the stand-in engine: two request slots of 50 ms each serve at most 40
    requests per second, so the probe must stop, and report a capacity at or below that."""
    pytest.importorskip("httpx")
    import socket
    import time

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = int(s.getsockname()[1])
    srv = subprocess.Popen(
        [sys.executable, str(REPO / "scripts" / "gpu_experiment" / "fake_server.py"), "--port",
         str(port), "--max-concurrency", "2", "--base-ms", "50", "--prefill-ms-per-token", "0",
         "--itl-ms", "0", "--served-model", "fake"], start_new_session=True,
    )  # fmt: skip
    try:
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
                break
            except OSError:
                time.sleep(0.05)
        r = subprocess.run(
            [sys.executable, "scripts/gpu_experiment/capacity.py", "--url",
             f"http://127.0.0.1:{port}/v1/completions", "--model", "fake", "--out",
             str(tmp_path / "cap"), "--start-rps", "10", "--factor", "1.5", "--step-s", "4",
             "--warm-s", "1", "--max-out", "1", "--timeout", "30"],
            cwd=REPO, capture_output=True, text=True, timeout=300,
        )  # fmt: skip
    finally:
        srv.terminate()
        srv.wait(timeout=10)
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    res = json.loads((tmp_path / "cap" / "capacity.json").read_text())
    assert 10.0 <= res["capacity_rps"] <= 40.0
    assert res["stop_reason"] and res["stopped_at_step"] >= 1
    steps = (tmp_path / "cap" / "steps.csv").read_text().splitlines()
    assert len(steps) == res["stopped_at_step"] + 2  # header + every step up to the stop
