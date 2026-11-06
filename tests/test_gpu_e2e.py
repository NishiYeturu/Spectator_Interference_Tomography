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
