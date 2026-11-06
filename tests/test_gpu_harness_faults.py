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


# --- the load generator (findings 2, 12, 18) ---------------------------------------------------

LOADGEN = [sys.executable, str(REPO / "scripts" / "gpu_experiment" / "openai_loadgen.py")]
URL = "http://engine.test/v1/completions"
GOOD = [b'data: {"choices": [{"index": 0, "text": " a", "finish_reason": "length"}]}\n\n',
        b'data: {"choices": [], "usage": {"completion_tokens": 1}}\n\n', b"data: [DONE]\n\n"]  # fmt: skip


def _lg():  # imported per test: httpx is an optional dependency
    pytest.importorskip("httpx")
    from scripts.gpu_experiment import openai_loadgen

    return openai_loadgen


def _drive(tmp: Path, handler, plan: list[dict]) -> tuple[list[dict], dict]:
    import asyncio
    import time

    import httpx

    lg = _lg()
    out = tmp / "requests.csv"
    counts = asyncio.run(lg.drive(plan, URL, "m", time.time() + 0.05, out, 0, 10.0,
                                  transport=httpx.MockTransport(handler)))  # fmt: skip
    return list(csv.DictReader(out.open())), counts


def _first_request_gets(first_body) -> object:
    """A handler: the first request's response comes from ``first_body``; every other request
    streams a normal answer after 0.2 s, so it is still in flight when the first one ends."""
    import asyncio

    import httpx

    calls = [0]

    def handler(request: httpx.Request) -> httpx.Response:
        calls[0] += 1
        if calls[0] == 1:
            return first_body(request)

        async def body():
            await asyncio.sleep(0.2)
            for c in GOOD:
                yield c

        return httpx.Response(200, content=body())

    return handler


def _plan(n: int, n_out: int = 1) -> list[dict]:
    return [{"rid": k, "t_offset": 0.02 * k, "n_in": 4, "n_out": n_out} for k in range(n)]


@pytest.mark.parametrize(
    "bad",
    [b'data: {"choices": "server overloaded"}\n\n', b'data: {"choices": {"0": {"text": " a"}}}\n\n',
     b'data: {"choices": [], "usage": {"completion_tokens": "n/a"}}\n\n',
     b'data: {"choices": [{"index": 0, "text": 7}]}\n\n', b'data: {"choices": ["a"]}\n\n',
     b'data: {"choices": [], "usage": {"completion_tokens": true}}\n\n'],
)  # fmt: skip
def test_a_wrongly_typed_event_is_malformed_and_every_planned_row_is_written(tmp_path, bad):
    """Review C, finding 12: a JSON event with fields of the wrong type raised out of measure(),
    gather() re-raised it, and the rows of the requests still in flight were never written."""
    import httpx

    def first(request: httpx.Request) -> httpx.Response:
        async def body():
            yield bad

        return httpx.Response(200, content=body())

    rows, counts = _drive(tmp_path, _first_request_gets(first), _plan(8))
    assert len(rows) == 8 and counts["task_errors"] == 0
    assert [r["status"] for r in rows if r["rid"] == "0"] == ["malformed"]
    assert {r["status"] for r in rows if r["rid"] != "0"} == {"ok"}


def test_an_unexpected_exception_in_one_request_becomes_its_status(tmp_path: Path):
    """Review C, finding 12: measure() caught only timeouts, cancellation and httpx errors."""
    import httpx

    def first(request: httpx.Request) -> httpx.Response:
        raise RuntimeError("a bug in a transport")

    rows, counts = _drive(tmp_path, _first_request_gets(first), _plan(6))
    assert len(rows) == 6 and counts["task_errors"] == 0
    assert [r["status"] for r in rows if r["rid"] == "0"] == ["error_RuntimeError"]
    assert {r["status"] for r in rows if r["rid"] != "0"} == {"ok"}


def test_a_task_that_fails_outside_its_measurement_still_gets_a_row(tmp_path, monkeypatch):
    """Review C, finding 12: gather() without return_exceptions lost every in-flight row when
    one task raised; now each task gets a row, and the failure is counted (and fails the run)."""
    import httpx

    lg = _lg()
    real = lg.request_body

    def request_body(model: str, ids: list[int], n_out: int, logprobs: bool = False) -> dict:
        if n_out == 7:
            raise ValueError("a request the generator cannot build")
        return real(model, ids, n_out, logprobs)

    monkeypatch.setattr(lg, "request_body", request_body)
    plan = _plan(6)
    plan[0]["n_out"] = 7
    rows, counts = _drive(tmp_path, _first_request_gets(lambda r: httpx.Response(200, content=GOOD[0])),
                          plan)  # fmt: skip
    assert len(rows) == 6 and counts["task_errors"] == 1
    assert [r["status"] for r in rows if r["rid"] == "0"] == ["error_ValueError"]
    assert lg.outcome(counts)[0] == 1


def test_the_in_flight_bound_counts_the_sends_within_one_timeout():
    lg = _lg()
    assert lg.peak_in_flight([], 120.0) == 0
    assert lg.peak_in_flight([0.0, 1.0, 2.0, 3.0], 1.5) == 2
    assert lg.peak_in_flight([0.0, 1.0, 2.0, 3.0], 10.0) == 4
    steady = [0.5 * k for k in range(1200)]  # 2 requests per second for 600 s
    assert lg.peak_in_flight(steady, 120.0) == 240
    burst = [0.0] * 50 + [100.0 + k for k in range(10)]
    assert lg.peak_in_flight(burst, 30.0) == 50


def _loadgen_run(tmp: Path, nofile: tuple[int, int], n: int, gap: float, timeout: float):
    """The generator as run_cell starts it, under an open-file limit, against a closed port."""
    import resource
    import time

    plan = tmp / "plan.jsonl"
    plan.write_text("".join(json.dumps({"rid": k, "t_offset": gap * k, "n_in": 4, "n_out": 1})
                            + "\n" for k in range(n)))  # fmt: skip

    def limit() -> None:
        resource.setrlimit(resource.RLIMIT_NOFILE, nofile)

    r = subprocess.run([*LOADGEN, "--requests", str(plan), "--url", "http://127.0.0.1:9/v1/completions",
                        "--model", "fake", "--t0", repr(time.time() + 0.5), "--out",
                        str(tmp / "requests.csv"), "--timeout", str(timeout), "--meta",
                        str(tmp / "loadgen.json")],
                       preexec_fn=limit, capture_output=True, text=True, timeout=120)  # fmt: skip
    return r, json.loads((tmp / "loadgen.json").read_text())


def test_the_generator_raises_its_open_file_limit_and_records_it(tmp_path: Path):
    """Review C, finding 2: one connection per request in flight, and the soft limit (often 1024)
    was never raised, so overload showed up as connection errors booked against the server."""
    _lg()
    import resource

    hard = resource.getrlimit(resource.RLIMIT_NOFILE)[1]
    if hard != resource.RLIM_INFINITY and hard < 1024:
        pytest.skip("this host's hard open-file limit is below 1024")
    r, meta = _loadgen_run(tmp_path, (64, hard), n=3, gap=0.01, timeout=5.0)
    assert r.returncode == 0, r.stderr[-2000:]
    assert meta["rlimit_nofile"]["soft_before"] == 64
    assert meta["rlimit_nofile"]["soft"] in (hard, 1 << 20, 1 << 16)
    assert meta["counts"]["planned"] == meta["counts"]["sent"] == 3 and meta["failed"] is None
    assert abs(meta["clock"]["step_s"]) < 0.5  # finding 18: the clock pair is recorded


def test_the_generator_refuses_a_plan_that_could_exhaust_its_open_files(tmp_path: Path):
    """Review C, finding 2: 150 requests within one 30 s timeout need more than 64 files."""
    _lg()
    r, meta = _loadgen_run(tmp_path, (64, 64), n=150, gap=0.01, timeout=30.0)
    assert r.returncode == 4
    assert meta["peak_in_flight_bound"] == 150 and "requests in flight" in meta["failed"]
    assert not (tmp_path / "requests.csv").exists()  # refused before sending anything


def test_running_out_of_file_descriptors_is_a_client_fault_that_fails_the_run(tmp_path: Path):
    """Review C, finding 2: a connect that fails with EMFILE (httpx wraps it a few levels deep)
    is recorded as client_fd_limit, not as a server's connection error, and fails the run."""
    import errno

    import httpx

    lg = _lg()

    def emfile() -> httpx.ConnectError:
        try:
            try:
                raise OSError(errno.EMFILE, "Too many open files")
            except OSError as e:
                raise OSError("All connection attempts failed") from e
        except OSError as e:
            exc = httpx.ConnectError("All connection attempts failed")
            exc.__cause__ = e
            return exc

    assert lg.fd_exhausted(emfile()) and not lg.fd_exhausted(httpx.ConnectError("refused"))

    def first(request: httpx.Request) -> httpx.Response:
        raise emfile()

    rows, counts = _drive(tmp_path, _first_request_gets(first), _plan(5))
    assert [r["status"] for r in rows if r["rid"] == "0"] == ["client_fd_limit"]
    assert counts["client_fd_limit"] == 1
    code, why = lg.outcome(counts)
    assert code == 5 and "file descriptors" in why
    assert is_error("client_fd_limit", "nan")  # and never an ok request


def test_the_generator_records_a_wall_clock_step(monkeypatch):
    """Review C, finding 18: the anchored timeline keeps latencies right, but after a step the
    other logs no longer line up; the generator's clock pair shows the step."""
    import time

    lg = _lg()
    clock = lg.Clock()
    assert abs(clock.record()["step_s"]) < 0.05
    real = time.time
    monkeypatch.setattr(lg.time, "time", lambda: real() + 20.0)
    assert 19.9 < clock.record()["step_s"] < 20.1
