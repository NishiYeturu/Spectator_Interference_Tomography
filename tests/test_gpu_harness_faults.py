"""Faults of the GPU harness and the loader found by the remediation's systems review (review C).

Each test names the behaviour it protects; the comment beside it gives the review's finding number.
Runner tests start the CPU stand-in engine (``fake_server.py``) on local ports; none needs a GPU.
"""

from __future__ import annotations

import csv
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from experiments.data import load_campaign
from scripts.gpu_experiment import campaign_index
from scripts.gpu_experiment.campaign_index import run_status, write_index, write_text_atomic
from scripts.gpu_experiment.exclusion import is_error
from scripts.gpu_experiment.matrix import dry_run_plan

REPO = Path(__file__).resolve().parents[1]
RUN_CELL = [sys.executable, str(REPO / "scripts" / "gpu_experiment" / "run_cell.py")]


def _env_without(program: str, **extra: str) -> dict[str, str]:
    """The environment with every PATH entry that holds ``program`` removed."""
    keep = [p for p in os.environ["PATH"].split(os.pathsep)
            if p and not (Path(p) / program).exists()]  # fmt: skip
    return {**os.environ, "PATH": os.pathsep.join(keep), **extra}


def _dry_cell(split: str = "train") -> dict:
    return dict(next(c for c in dry_run_plan()["runs"] if c["split"] == split))


def _run_folder(root: Path, run_id: str, manifest: dict, rows: list[tuple] | None) -> Path:
    """A run folder with ``manifest`` and, unless ``rows`` is None, a ``requests.csv`` of
    (status, t_send, t_first) rows."""
    d = root / run_id
    d.mkdir(parents=True)
    man = {"run_id": run_id, "t_load_start": 1000.0, "duration_s": 600.0, "trace": "x",
           "time_scale": 1.0, **manifest}  # fmt: skip
    (d / "manifest.json").write_text(json.dumps(man))
    if rows is not None:
        with open(d / "requests.csv", "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["rid", "t_sched", "t_send", "t_first", "status"])
            for i, (status, t_send, t_first) in enumerate(rows):
                w.writerow([i, t_send, t_send, t_first, status])
    return d


def _campaign(root: Path, *run_ids: str) -> None:
    (root / "campaign.json").write_text(
        json.dumps({"runs": [{"run_id": r, "split": "test"} for r in run_ids]})
    )


def _ok_rows(n: int, t0: float = 1000.0) -> list[tuple]:
    return [("ok", t0 + 0.5 * i, t0 + 0.5 * i + 0.2) for i in range(n)]


# --- the loader and the campaign index (findings 1, 14, 15) ----------------------------------


@pytest.mark.parametrize(
    "manifest",
    [{"failed": "RuntimeError: GPU interference planned but no GPU on this host"},
     {"interrupted": "SIGTERM"}, {"server_exited_early": True, "server_returncode": -9},
     {"treatment_not_realized": "0 of 8 planned requests sent"}],
)  # fmt: skip
def test_a_run_excluded_by_its_manifest_is_never_read(tmp_path: Path, manifest: dict):
    """Review C, finding 1: a run that failed or was interrupted before its load started has a
    manifest but no requests.csv; the loader read requests.csv before applying the exclusion
    rule and crashed on the whole block, even with on_excluded="skip"."""
    _run_folder(tmp_path, "r1", manifest, rows=None)
    _run_folder(tmp_path, "r2", {}, rows=_ok_rows(40))
    _campaign(tmp_path, "r1", "r2")
    kept = load_campaign(tmp_path, on_excluded="skip")
    assert [r.run_id for r in kept] == ["r2"]
    with pytest.raises(RuntimeError, match="r1: "):
        load_campaign(tmp_path)
    status, reason, _ = run_status(tmp_path / "r1")
    assert reason and status in {"failed", "interrupted", "complete", "not realized"}


def test_a_run_without_requests_csv_is_excluded_by_the_loader_and_the_index(tmp_path: Path):
    """Review C, finding 1: a manifest that excludes nothing, but no requests.csv."""
    _run_folder(tmp_path, "r1", {}, rows=None)
    _campaign(tmp_path, "r1")
    assert load_campaign(tmp_path, on_excluded="skip") == []
    with pytest.raises(RuntimeError, match=r"r1: no requests\.csv"):
        load_campaign(tmp_path)
    assert run_status(tmp_path / "r1")[:2] == ("failed", "no requests.csv")


def test_a_run_that_failed_at_start_does_not_stop_the_analysis(tmp_path: Path):
    """Review C, finding 1, end to end: GPU interference planned on a host without a GPU fails
    the run before the engine starts; the index says failed and the loader skips it."""
    cell = _dry_cell()
    cell["interference"] = ["gpu-train"]
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"status": "test", "runs": [cell]}))
    camp = tmp_path / "camp"
    env = _env_without("nvidia-smi")
    r = subprocess.run([*RUN_CELL, "--plan", str(plan), "--run-id", cell["run_id"],
                        "--capacity-rps", "160", "--port", "1", "--out-dir", str(camp)],
                       cwd=REPO, env=env, capture_output=True, text=True, timeout=120)  # fmt: skip
    assert r.returncode == 3, r.stderr[-2000:]
    run = camp / cell["run_id"]
    assert not (run / "requests.csv").exists()
    idx = json.loads((camp / "campaign.json").read_text())["runs"][0]
    assert idx["status"] == "failed" and "no GPU on this host" in idx["excluded"]
    code = ("import sys; from pathlib import Path; from experiments.data import load_campaign\n"
            "print('kept', len(load_campaign(Path(sys.argv[1]), on_excluded='skip')))")  # fmt: skip
    out = subprocess.run([sys.executable, "-c", code, str(camp)], cwd=REPO,
                         env={**env, "SIT_TIME_SCALE": repr(cell["time_scale"])},
                         capture_output=True, text=True, timeout=120)  # fmt: skip
    assert out.returncode == 0 and "kept 0" in out.stdout, out.stderr[-2000:]


@pytest.mark.parametrize(
    ("status", "t_first", "error"),
    [("ok", "1000.2", False), ("ok", "nan", True), ("ok", "", True), ("timeout", "nan", False),
     ("timeout", "1000.2", False), ("http_503", "nan", True), ("truncated", "1000.2", True),
     ("malformed", "", True), ("error_ConnectError", "nan", True), ("cancelled", "nan", True),
     ("not_sent", "", True), ("ok", 1000.2, False), ("ok", float("nan"), True)],
)  # fmt: skip
def test_what_counts_as_an_error(status: str, t_first: object, error: bool):
    assert is_error(status, t_first) is error


@pytest.mark.parametrize(("n_ok", "n_empty", "excluded"), [(900, 100, True), (960, 40, False)])
def test_the_index_and_the_loader_apply_the_same_error_rule(
    tmp_path: Path, n_ok: int, n_empty: int, excluded: bool
):
    """Review C, finding 14: rows marked ok without a first token (an engine that ignores
    min_tokens/ignore_eos) were fine for the index and errors for the loader, so the index showed
    a run complete and kept that the loader excluded."""
    rows = _ok_rows(n_ok) + [("ok", 2000.0 + i, "nan") for i in range(n_empty)]
    _run_folder(tmp_path, "r1", {}, rows=rows)
    _campaign(tmp_path, "r1")
    status, reason, _ = run_status(tmp_path / "r1")
    kept = load_campaign(tmp_path, on_excluded="skip")
    assert status == "complete"
    assert (reason is not None) is excluded and (kept == []) is excluded
    if excluded:
        assert reason == f"{n_empty / (n_ok + n_empty):.1%} of requests ended in non-timeout errors"
        with pytest.raises(RuntimeError, match="non-timeout errors"):
            load_campaign(tmp_path)
    else:
        assert kept[0].extra["n_errors"] == n_empty


def _plan_for(root: Path, *run_ids: str) -> Path:
    plan = root / "plan.json"
    plan.write_text(json.dumps({"runs": [
        {"run_id": r, "split": "test", "engine": "fake", "model": "small", "cell": "detection",
         "seed": 1, "duration_s": 600.0} for r in run_ids]}))  # fmt: skip
    return plan


def test_one_unreadable_manifest_does_not_stop_the_index_or_the_loader(tmp_path: Path):
    """Review C, finding 15: a manifest cut short (a crash or a full disk) made every later index
    refresh raise; it is now an incomplete run, re-run like any other."""
    camp = tmp_path / "camp"
    _run_folder(camp, "r1", {}, rows=_ok_rows(10))
    _run_folder(camp, "r2", {}, rows=_ok_rows(10))
    (camp / "r1" / "manifest.json").write_text('{"run_id": "r1", "t_load_')  # cut short
    index = write_index(_plan_for(tmp_path, "r1", "r2"), camp)
    first, second = index["runs"]
    assert first["status"] == "incomplete" and first["excluded"].startswith("unreadable manifest")
    assert second["status"] == "complete" and second["excluded"] is None
    _campaign(camp, "r1", "r2")
    assert [r.run_id for r in load_campaign(camp, on_excluded="skip")] == ["r2"]
    with pytest.raises(RuntimeError, match="r1: unreadable manifest"):
        load_campaign(camp)


def test_an_atomic_write_that_fails_leaves_the_old_file(tmp_path: Path, monkeypatch):
    """Review C, finding 15: manifests and indexes are replaced, never rewritten in place."""
    path = tmp_path / "manifest.json"
    write_text_atomic(path, '{"old": true}')
    assert json.loads(path.read_text()) == {"old": True}

    def broken_fsync(fd: int) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(campaign_index.os, "fsync", broken_fsync)
    with pytest.raises(OSError, match="No space left"):
        write_text_atomic(path, '{"new": true, "padding": "' + "x" * 100_000 + '"}')
    assert json.loads(path.read_text()) == {"old": True}
    assert sorted(p.name for p in tmp_path.iterdir()) == ["manifest.json"]  # no temporary left


def test_the_runner_writes_its_manifests_atomically():
    """Review C, finding 15: every manifest the runner writes goes through write_text_atomic."""
    src = (REPO / "scripts" / "gpu_experiment" / "run_cell.py").read_text()
    assert "manifest" not in "".join(
        line
        for line in src.splitlines()
        if ".write_text(" in line and "write_text_atomic" not in line
    )
    assert src.count("write_text_atomic(") >= 5
