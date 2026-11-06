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


# --- the runner: clocks, crashes, re-runs, left-behind processes (findings 3, 13, 16-18) -------


def _free_port() -> int:
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _fake_servers(port: int) -> list[int]:
    """PIDs of stand-in engines listening on ``port``."""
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


def _rc():
    from scripts.gpu_experiment import run_cell

    return run_cell


def _stub(tmp: Path, name: str, script: str) -> Path:
    b = tmp / "bin"
    b.mkdir(exist_ok=True)
    (b / name).write_text(script)
    (b / name).chmod(0o755)
    return b


CHRONY_OK = (
    "C0A80101,192.168.1.1,3,1793900000.0,-0.000120,0.0,0.0,1.8,0.0,0.01,0.004,0.002,64.4,Normal"
)
CHRONY_FAR = (
    "C0A80101,192.168.1.1,3,1793900000.0,0.100,0.0,0.0,1.8,0.0,0.01,0.400,1.200,64.4,Normal"
)
CHRONY_UNSYNC = "00000000,,0,0.0,0.0,0.0,0.0,0.000,0.000,0.000,1.0,1.0,0.0,Not synchronised"


def test_chrony_tracking_gives_an_error_bound_and_a_leap_status():
    """Review C, finding 3: |system time| + root dispersion + root delay / 2, and leap status."""
    rc = _rc()
    ok = rc.parse_chrony_tracking(CHRONY_OK)
    assert ok["leap_status"] == "Normal" and ok["offset_s"] == pytest.approx(0.00012)
    assert ok["error_bound_s"] == pytest.approx(0.00012 + 0.002 + 0.004 / 2)
    assert rc.parse_chrony_tracking(CHRONY_FAR)["error_bound_s"] == pytest.approx(1.5)
    assert rc.parse_chrony_tracking(CHRONY_UNSYNC)["leap_status"] == "Not synchronised"
    assert rc.parse_chrony_tracking("garbage") == {} and rc.parse_chrony_tracking("") == {}


@pytest.mark.parametrize(
    ("chrony", "timedatectl", "bound", "synchronized"),
    [(CHRONY_OK, None, 0.00412, True), (CHRONY_UNSYNC, None, 1.5, False),
     (None, "NTP=yes\nNTPSynchronized=no\n", None, False),
     (None, "NTP=yes\nNTPSynchronized=yes\n", None, True)],
)  # fmt: skip
def test_clock_state_reads_chrony_then_timedatectl(tmp_path, monkeypatch, chrony, timedatectl,
                                                   bound, synchronized):  # fmt: skip
    rc = _rc()
    b = tmp_path / "bin"
    b.mkdir()
    for name, out in (("chronyc", chrony), ("timedatectl", timedatectl)):
        if out is not None:
            _stub(tmp_path, name, f"#!/bin/sh\nprintf '%s\\n' '{out}'\n")
    # Only the stubs: a host's own chronyc or timedatectl (GitHub's runners have both) must not
    # answer for a tool the case leaves out.
    monkeypatch.setenv("PATH", str(b))
    st = rc.clock_state()
    assert st["synchronized"] is synchronized
    assert (
        (st["error_bound_s"] is None)
        if bound is None
        else st["error_bound_s"] == pytest.approx(bound)
    )
    assert {"wall", "monotonic"} <= st.keys()


def _role_dirs(tmp: Path, srv_clock: dict | None, cli_clock: dict | None, *, step: float = 0.0):
    """Role folders whose manifests carry the given clock states at start and end."""
    s, c = tmp / "s" / "r1", tmp / "c" / "r1"
    s.mkdir(parents=True)
    c.mkdir(parents=True)

    def pair(st: dict | None) -> dict:
        if st is None:
            return {}
        start = {**st, "wall": 1000.0, "monotonic": 50.0}
        end = {**st, "wall": 1100.0 + step, "monotonic": 150.0}
        return {"clock_start": start, "clock": end}

    (s / "manifest_server.json").write_text(json.dumps(
        {"host": "gpu", "inventory": {}, "t0": 1000.0, **pair(srv_clock)}))  # fmt: skip
    (c / "manifest_client.json").write_text(json.dumps(
        {"host": "load", "inventory": {}, "url": "u", "t0": 1000.0, "t_end": 1100.0,
         **pair(cli_clock)}))  # fmt: skip
    return s, c


GOOD_CLOCK = {"offset_s": 0.0001, "error_bound_s": 0.004, "synchronized": True}
UNKNOWN_CLOCK = {"offset_s": None, "error_bound_s": None, "synchronized": None}


@pytest.mark.parametrize(
    ("srv", "cli", "allow", "expect"),
    [(GOOD_CLOCK, GOOD_CLOCK, False, None),
     (GOOD_CLOCK, UNKNOWN_CLOCK, False, "clock error unknown on the client host"),
     (GOOD_CLOCK, UNKNOWN_CLOCK, True, None),
     (GOOD_CLOCK, {**GOOD_CLOCK, "synchronized": False, "leap_status": "Not synchronised"}, True,
      "clock not synchronized on the client host"),
     ({**GOOD_CLOCK, "error_bound_s": 7.5}, GOOD_CLOCK, False, "clock error up to 7.500 s"),
     ({"offset_s": 0.2, "error_bound_s": 1.5, "synchronized": True}, GOOD_CLOCK, True,
      "clock error up to 1.500 s on the server host")],
)  # fmt: skip
def test_merge_fails_two_host_runs_whose_clocks_are_not_known_to_agree(tmp_path, srv, cli, allow,
                                                                        expect):  # fmt: skip
    """Review C, finding 3: an unknown offset (no chrony) or an unsynchronized chronyd (offset 0,
    leap status "Not synchronised") passed the merge; the bound now includes chrony's root delay
    and dispersion, and an unknown clock passes only with --allow-unverified-clock, recorded."""
    rc = _rc()
    cell = {**_dry_cell("test"), "run_id": "r1"}
    s, c = _role_dirs(tmp_path, srv, cli)
    m = rc.merge(cell, s, c, tmp_path / "m" / "r1", 160.0, allow_unverified_clock=allow)
    on_disk = json.loads((tmp_path / "m" / "r1" / "manifest.json").read_text())
    assert on_disk["failed"] == m["failed"]
    if expect is None:
        assert not m["failed"]
    else:
        assert expect in m["failed"]
    if allow and cli is UNKNOWN_CLOCK:
        assert m["clock_check_override"] == ["client host at the start", "client host at the end"]
        assert any("not verified" in w for w in m["warnings"])


def test_merge_fails_a_two_host_run_whose_clock_stepped(tmp_path: Path):
    """Review C, finding 18: a step moves the interference logs off the request times."""
    rc = _rc()
    cell = {**_dry_cell("test"), "run_id": "r1"}
    s, c = _role_dirs(tmp_path, GOOD_CLOCK, GOOD_CLOCK, step=20.0)
    m = rc.merge(cell, s, c, tmp_path / "m" / "r1", 160.0)
    assert m["clock_steps_s"]["server"] == pytest.approx(20.0)
    assert "wall clock stepped during the run" in m["failed"]
    assert rc.step_warning({"server": 0.2, "client": None, "load generator": 0.01}) is None
    assert "load generator" in rc.step_warning({"load generator": -0.7})


def test_a_merge_of_a_crashed_role_is_a_failed_run_not_a_crash(tmp_path: Path):
    """Review C, finding 13: a role that died of an uncaught exception left a fallback manifest
    without host, inventory or clock; merge raised KeyError after creating the run folder, the
    reason was lost, and a second merge refused because the folder existed."""
    rc = _rc()
    cell = {**_dry_cell("test"), "run_id": "r1"}
    s, c = _role_dirs(tmp_path, GOOD_CLOCK, GOOD_CLOCK)
    (s / "manifest_server.json").unlink()
    (s / "server.log").write_text("engine log\n")
    with (
        pytest.raises(subprocess.TimeoutExpired),
        rc.fallback_manifest(s / "manifest_server.json", cell, t0=1000.0),
    ):
        raise subprocess.TimeoutExpired(["nvidia-smi"], 30)
    out = tmp_path / "camp" / "r1"
    m = rc.merge(cell, s, c, out, 160.0)
    assert "TimeoutExpired" in m["failed"] and (out / "server.log").exists()
    assert run_status(out)[0] == "failed"
    with pytest.raises(FileExistsError) as err:
        rc.merge(cell, s, c, out, 160.0)
    assert err.value.filename == str(out)
    (c / "manifest_client.json").unlink()  # a role that left no manifest at all
    m2 = rc.merge(cell, s, c, tmp_path / "camp2" / "r1", 160.0)
    assert "the client role left no readable manifest_client.json" in m2["failed"]


def test_a_failed_merge_leaves_no_folder_behind(tmp_path: Path, monkeypatch):
    """Review C, finding 13: the merged folder is built under a temporary name."""
    rc = _rc()
    cell = {**_dry_cell("test"), "run_id": "r1"}
    s, c = _role_dirs(tmp_path, GOOD_CLOCK, GOOD_CLOCK)

    def broken(*a, **k):
        raise KeyError("host")

    monkeypatch.setattr(rc, "manifest", broken)
    with pytest.raises(KeyError):
        rc.merge(cell, s, c, tmp_path / "camp" / "r1", 160.0)
    assert list((tmp_path / "camp").iterdir()) == []


SMI_STALL = """#!/usr/bin/env bash
# answers the first memory query, then hangs like a wedged driver
case "$*" in
  *"--query-gpu=memory.used"*)
     if [ -e "$SMI_STATE/started" ]; then exec sleep 40; fi
     touch "$SMI_STATE/started"; echo 1000 ;;
  *) exit 1 ;;
esac
"""


def test_a_stalled_nvidia_smi_at_teardown_is_recorded_and_the_run_completes(tmp_path, monkeypatch):
    """Review C, finding 13: a teardown memory query that hung past its timeout raised out of
    finish(); a run whose load had completed got only the fallback manifest."""
    pytest.importorskip("httpx")
    rc = _rc()
    b = _stub(tmp_path, "nvidia-smi", SMI_STALL)
    (tmp_path / "state").mkdir()
    monkeypatch.setenv("PATH", f"{b}:{os.environ['PATH']}")
    monkeypatch.setenv("SMI_STATE", str(tmp_path / "state"))
    monkeypatch.setattr(rc, "SMI_TIMEOUT_S", 0.5)
    port = _free_port()
    srv = rc.ServerSide({**_dry_cell(), "interference": []}, tmp_path, port)
    try:
        srv.start()
        assert srv.lifecycle["gpu_memory_before_mib"] == [1000.0]
    finally:
        rec = srv.finish(wait_for_until=False)
    assert "failed" not in rec
    assert rec["lifecycle"]["gpu_memory_released"] is None
    assert any("timed out" in e for e in rec["lifecycle"]["gpu_query_errors"])
    assert _fake_servers(port) == []


def test_an_unexpected_error_still_ends_in_a_full_manifest(tmp_path, monkeypatch):
    """Review C, finding 13: the roles caught only RuntimeError, OSError, ValueError and
    HTTPException; anything else left a fallback manifest without lifecycle, roles or clocks."""
    pytest.importorskip("httpx")
    rc = _rc()

    def stalled(*a, **k):
        raise subprocess.TimeoutExpired(["openai_loadgen.py"], 30)

    monkeypatch.setattr(rc, "load_part", stalled)
    port = _free_port()
    m = rc.run_both({**_dry_cell(), "interference": []}, tmp_path, 160.0, port)
    assert m["failed"].startswith("runner error: TimeoutExpired")
    assert "TimeoutExpired" in m["server"]["runner_traceback"]
    assert m["server"]["lifecycle"]["engine_ready"] and m["roles"]["server"]["host"]
    assert m["roles"]["server"]["clock_start"]["wall"] <= m["roles"]["server"]["clock"]["wall"]
    assert _fake_servers(port) == []

    def broken_plan(*a, **k):
        raise KeyError("source")

    monkeypatch.setattr(rc, "plan_part", broken_plan)
    rec = rc.run_client(_dry_cell(), tmp_path / "c", "http://127.0.0.1:9/v1/completions", "fake",
                        0.0, 160.0, 1.0)  # fmt: skip
    assert rec["failed"] == "runner error: KeyError: 'source'"
    assert {"host", "inventory", "clock", "clock_start"} <= rec.keys()


def _failing_run(tmp: Path, *extra: str) -> subprocess.CompletedProcess[str]:
    """A run that fails at once on a host without nvidia-smi (GPU interference planned)."""
    cell = _dry_cell()
    cell["interference"] = ["gpu-train"]
    plan = tmp / "plan.json"
    plan.write_text(json.dumps({"status": "test", "runs": [cell]}))
    return subprocess.run([*RUN_CELL, "--plan", str(plan), "--run-id", cell["run_id"],
                           "--capacity-rps", "160", "--port", "1", "--out-dir", str(tmp / "camp"),
                           *extra], cwd=REPO, env=_env_without("nvidia-smi"),
                          capture_output=True, text=True, timeout=120)  # fmt: skip


def test_an_excluded_run_is_re_run_and_its_earlier_attempt_kept(tmp_path: Path):
    """Review C, finding 16: the protocol re-runs an excluded run with the same seed, but the
    runner refused (FileExistsError, a traceback) unless its only record was deleted first."""
    run_id = _dry_cell()["run_id"]
    camp = tmp_path / "camp"
    assert _failing_run(tmp_path).returncode == 3
    first = (camp / run_id / "manifest.json").read_text()
    again = _failing_run(tmp_path)
    assert again.returncode == 2 and "--rerun" in again.stderr
    assert (camp / run_id / "manifest.json").read_text() == first  # nothing was touched
    rerun = _failing_run(tmp_path, "--rerun")
    assert rerun.returncode == 3, rerun.stderr[-2000:]
    kept = camp / "attempts" / f"{run_id}-attempt1"
    assert (kept / "manifest.json").read_text() == first
    man = json.loads((camp / run_id / "manifest.json").read_text())
    assert [a["path"] for a in man["attempts"]] == [f"attempts/{run_id}-attempt1"]
    assert man["attempts"][0]["status"] == "failed"
    idx = json.loads((camp / "campaign.json").read_text())["runs"][0]
    assert [a["attempt"] for a in idx["attempts"]] == [1] and idx["status"] == "failed"
    assert _failing_run(tmp_path, "--rerun").returncode == 3
    assert (camp / "attempts" / f"{run_id}-attempt2").is_dir()


def test_a_kept_run_cannot_be_re_run(tmp_path: Path):
    """Review C, finding 16: only runs the protocol excludes are re-run."""
    cell = _dry_cell()
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"status": "test", "runs": [cell]}))
    camp = tmp_path / "camp"
    _run_folder(camp, cell["run_id"], {}, rows=_ok_rows(40))
    r = subprocess.run([*RUN_CELL, "--plan", str(plan), "--run-id", cell["run_id"],
                        "--capacity-rps", "160", "--port", "1", "--out-dir", str(camp), "--rerun"],
                       cwd=REPO, capture_output=True, text=True, timeout=120)  # fmt: skip
    assert r.returncode == 2 and "complete and kept" in r.stderr
    assert not (camp / "attempts").exists()


def _sleeper() -> subprocess.Popen[bytes]:
    return subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"],
                            start_new_session=True)  # fmt: skip


def test_groups_left_by_a_killed_runner_are_stopped_at_the_next_start(tmp_path: Path):
    """Review C, finding 17: SIGKILL of the runner left the engine, telemetry and load running,
    with no record of their process groups; the next run on the port could not start."""
    if not Path("/proc/self/stat").exists():
        pytest.skip("needs /proc")
    rc = _rc()
    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead_ticks = rc.start_ticks(dead.pid)
    dead.wait()
    orphan, mine, stranger = _sleeper(), _sleeper(), _sleeper()
    try:
        for folder, runner, groups in (
            ("r-old", {"pid": dead.pid, "start_ticks": dead_ticks},
             [{"name": "engine", "pgid": orphan.pid, "start_ticks": rc.start_ticks(orphan.pid)},
              {"name": "reused", "pgid": stranger.pid, "start_ticks": 1}]),
            ("r-live", {"pid": os.getpid(), "start_ticks": rc.start_ticks(os.getpid())},
             [{"name": "engine", "pgid": mine.pid, "start_ticks": rc.start_ticks(mine.pid)}]),
        ):  # fmt: skip
            (tmp_path / folder).mkdir()
            (tmp_path / folder / "processes.json").write_text(json.dumps(
                {"runner": runner, "boot_id": rc.boot_id(), "groups": groups}))  # fmt: skip
        stopped = rc.stop_stale_groups(tmp_path)
        assert [(s["run_folder"], s["name"], s["stopped"]) for s in stopped] == [
            ("r-old", "engine", True)]  # fmt: skip
        assert orphan.wait(timeout=10) is not None
        assert mine.poll() is None and stranger.poll() is None  # live runner; a reused ID
    finally:
        for p in (orphan, mine, stranger):
            if p.poll() is None:
                p.kill()
                p.wait()


def test_children_stop_when_the_runner_is_killed(tmp_path: Path):
    """Review C, finding 17: on Linux every child gets SIGTERM when the runner dies, and the
    run folder records the groups it started."""
    if not sys.platform.startswith("linux"):
        pytest.skip("PR_SET_PDEATHSIG is Linux-only")
    pytest.importorskip("httpx")
    import signal
    import time

    cell = _dry_cell()
    cell["interference"] = []
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"status": "test", "runs": [cell]}))
    port = _free_port()
    p = subprocess.Popen([*RUN_CELL, "--plan", str(plan), "--run-id", cell["run_id"],
                          "--capacity-rps", "160", "--port", str(port), "--out-dir",
                          str(tmp_path / "camp")], cwd=REPO, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)  # fmt: skip
    run = tmp_path / "camp" / cell["run_id"]
    rc = _rc()
    try:
        deadline = time.time() + 120
        while time.time() < deadline and not (
            (run / "requests.csv").exists() and len((run / "requests.csv").read_text()) > 2000
        ):
            time.sleep(0.2)
        p.send_signal(signal.SIGKILL)
        p.wait()
        groups = json.loads((run / "processes.json").read_text())["groups"]
        assert {"engine", "sysmon", "load generator"} <= {g["name"] for g in groups}
        deadline = time.time() + 30
        while time.time() < deadline and any(rc.group_members(g["pgid"]) for g in groups):
            time.sleep(0.2)
        assert not any(rc.group_members(g["pgid"]) for g in groups)
        assert _fake_servers(port) == []
    finally:  # never leave the engine behind, even when the assertions fail
        if p.poll() is None:
            p.kill()
            p.wait()
        rc.stop_stale_groups(tmp_path / "camp")
    rows = list(csv.DictReader((run / "requests.csv").open()))
    planned = (run / "requests_plan.jsonl").read_text().splitlines()
    assert len(rows) == len(planned)  # the generator still wrote a row for every request
