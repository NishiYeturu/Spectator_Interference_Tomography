"""Run one planned cell of the GPU study (``matrix.py``) on one host, or one side of it on two hosts.

One host (engine, telemetry, interference and load generator on the GPU machine)::

    python scripts/gpu_experiment/run_cell.py --plan PLAN.json --run-id RUN --capacity-rps C \
        --out-dir data/testbed/gpu-campaign

Two hosts, sharing a start time T0 (wall clock; both hosts NTP-synchronized, their clock state is
recorded in the manifest)::

    GPU host:   run_cell.py --role server --plan PLAN.json --run-id RUN --capacity-rps C \
                    --t0 T0 --out-dir server-out
    load host:  run_cell.py --role client --url http://GPU-HOST:8000/v1/completions \
                    --plan PLAN.json --run-id RUN --capacity-rps C --t0 T0 --out-dir client-out
    afterwards: run_cell.py --merge --plan PLAN.json --run-id RUN --server-dir server-out \
                    --client-dir client-out --out-dir data/testbed/gpu-campaign

Roles. The **server** role owns the engine's lifecycle (one fresh engine per run: start, wait until
healthy, send unrecorded warm-up requests, settle, run, stop, wait for GPU memory to be released;
``engines.LIFECYCLE``) and everything that must observe or disturb the serving host: the host
monitor, ``nvidia-smi``, the engine-gauge scraper and the interferers. The **client** role never
starts an engine or an interferer: it checks that the remote server is healthy and serves the
planned model, waits for T0 and runs the load generator. ``both`` does all of it on one host and
records that the load generator shared the serving host.

Outputs, merged into ``--out-dir/<run-id>/`` (the CPU testbed's schema plus the GPU files):
``requests_plan.jsonl``, ``plan_record.json`` and ``offered_load.csv`` (the planned treatment);
``requests.csv`` (client clock); ``engine_metrics.csv`` (engine-internal gauges scraped on the
serving host); ``sysmon.csv`` and ``gpu.csv`` (serving host); ``schedule.json`` and
``interference.jsonl`` (all interferers, one global episode numbering, actual start and end times);
``server.log``; and ``manifest.json`` (roles, hosts, clock state, lifecycle, treatment, status).
A run stopped by SIGINT or SIGTERM still writes its manifest, marked ``interrupted``; the campaign
index and the analysis exclude it.

Clocks (review C, findings 3 and 18). Each role records its clock state at its start and end:
chrony's tracking (offset, root delay and dispersion, leap status), else ``timedatectl``'s
``NTPSynchronized``, plus a wall/monotonic pair. ``--merge`` fails a two-host run when either host's
clock error bound (``|offset| + root dispersion + root delay / 2``) exceeds 1 s, when a host is not
synchronized (leap status other than Normal), when the bound is unknown (no chrony) unless
``--allow-unverified-clock`` is given (the manifest records that it was), or when a host's wall
clock moved more than 0.5 s against its monotonic clock during the run (a step: the interference
logs would sit off the request times by that much). One-host runs record such a step as a warning.

Re-runs (finding 16). An excluded run is re-run with the same seed (protocol section 6):
``--rerun`` moves the earlier attempt to ``<out-dir>/attempts/<run-id>-attemptN`` and records every
attempt in the new manifest; a run the index keeps cannot be re-run. Without ``--rerun`` an existing
run folder is refused before anything starts.

Processes (finding 17). Every process group a run starts is recorded in ``processes.json`` in its
folder. On Linux each child also gets SIGTERM if the runner dies (``PR_SET_PDEATHSIG``), and a run
first stops any group that an earlier, killed runner left behind in the same output folder.

``--dry-run`` runs a one-run plan against the CPU stand-in engine; ``dry_run.py`` runs the whole fake
pipeline through the campaign index and the registered analysis.
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import errno
import http.client
import json
import math
import os
import platform
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request
from dataclasses import asdict
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "cpu_testbed"))

from arrivals import build_plan, profile_from_cell, save_plan  # noqa: E402
from campaign_index import (  # noqa: E402
    attempts_of,
    read_manifest,
    run_status,
    write_index,
    write_text_atomic,
)
from engines import (  # noqa: E402
    LIFECYCLE,
    MODELS,
    SETTLE_S,
    VERSIONS,
    WARMUP_REQUESTS,
    EngineConfig,
    base_url,
)
from fidelity import not_realized_reason, treatment_fidelity  # noqa: E402
from interferer import Episode, make_schedule  # noqa: E402

KINDS = {"cpu", "membw", "gpu-train", "gpu-copy", "fake-slow"}
TIMEOUT_S = 120.0  # client timeout per request (scaled in dry runs)
WINDOW_S = 15.0  # the analysis window; offered load is recorded per window


class Interrupted(Exception):
    """SIGINT or SIGTERM reached the runner."""


_SIGNALLED: list[str] = []
_DEFER = [False]


def _on_signal(signum: int, _frame: object) -> None:
    """Raise once; later signals are ignored so that cleanup can finish. A signal that arrives
    during cleanup is only recorded: raising there would skip stopping the engine and writing the
    manifest (remediation finding N34)."""
    if _SIGNALLED:
        return
    _SIGNALLED.append(signal.Signals(signum).name)
    if _DEFER[0]:
        return
    raise Interrupted(_SIGNALLED[0])


@contextlib.contextmanager
def cleanup_phase() -> Any:
    """Signals during the block are recorded, not raised (see ``_on_signal``)."""
    prev = _DEFER[0]
    _DEFER[0] = True
    try:
        yield
    finally:
        _DEFER[0] = prev


def signalled_during_cleanup(record: dict[str, Any]) -> None:
    """Mark a run interrupted if a signal arrived while it was cleaning up."""
    if _SIGNALLED and not record.get("interrupted"):
        record["interrupted"] = f"{_SIGNALLED[0]} (during cleanup)"


_HTTP_ERRORS = (OSError, urllib.error.HTTPError, http.client.HTTPException)


def wait_ready(url: str, timeout_s: float, proc: subprocess.Popen[bytes] | None = None) -> float:
    """Seconds until ``url`` answers 200; fails early if the local engine process exits."""
    start = time.monotonic()
    while time.monotonic() - start < timeout_s:
        if proc is not None and proc.poll() is not None:
            raise RuntimeError(f"engine exited with code {proc.returncode} before it was ready")
        try:
            with urllib.request.urlopen(url, timeout=3) as r:
                if r.status == 200:
                    return time.monotonic() - start
        except _HTTP_ERRORS:
            pass
        time.sleep(0.25)
    raise RuntimeError(f"server not ready at {url} after {timeout_s:.0f} s")


def served_models(base: str) -> list[str]:
    try:
        with urllib.request.urlopen(f"{base}/v1/models", timeout=10) as r:
            data = json.loads(r.read().decode())
        return [str(m.get("id")) for m in data.get("data", [])]
    except (*_HTTP_ERRORS, ValueError, AttributeError) as e:
        raise RuntimeError(f"cannot read the model list at {base}/v1/models: {e!r}") from e


def check_model(base: str, model: str) -> list[str]:
    """The server's model list; fails loudly if the planned model is not among them."""
    models = served_models(base)
    if model not in models:
        raise RuntimeError(f"{base} serves {models}, not the planned model {model!r}")
    return models


MAX_CLOCK_OFFSET_S = 1.0  #: two-host runs fail when a host's clock error bound exceeds this
MAX_CLOCK_STEP_S = 0.5  #: a larger move of the wall clock against the monotonic one is a step


def parse_chrony_tracking(text: str) -> dict[str, Any]:
    """Offset, root delay and dispersion, error bound and leap status from ``chronyc -c
    tracking`` (fields 5, 11, 12 and 14). The bound on the clock's error is chrony's own:
    ``|system time offset| + root dispersion + root delay / 2``."""
    f = [x.strip() for x in text.strip().splitlines()[0].split(",")] if text.strip() else []
    if len(f) < 14:
        return {}
    out: dict[str, Any] = {"leap_status": f[13]}
    with contextlib.suppress(ValueError):
        offset, delay, disp = abs(float(f[4])), float(f[10]), float(f[11])
        out.update(offset_s=offset, root_delay_s=delay, root_dispersion_s=disp,
                   error_bound_s=offset + disp + delay / 2)  # fmt: skip
    return out


def clock_state() -> dict[str, Any]:
    """Synchronization state of this host's clock (recorded, never assumed), with a wall and a
    monotonic reading taken together.

    ``error_bound_s`` bounds this host's offset from NTP time (chrony), ``synchronized`` is chrony's
    leap status being Normal, else ``timedatectl``'s NTPSynchronized; both are None when unknown."""
    out: dict[str, Any] = {"wall": time.time(), "monotonic": time.monotonic(), "offset_s": None,
                           "error_bound_s": None, "synchronized": None}  # fmt: skip
    for cmd in (["chronyc", "-c", "tracking"], ["timedatectl", "show"]):
        if not shutil.which(cmd[0]):
            continue
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=10)
        except (subprocess.SubprocessError, OSError) as exc:
            out[cmd[0]] = f"failed: {type(exc).__name__}"
            continue
        out[cmd[0]] = r.stdout.strip()[:2000] or r.stderr.strip()[:500]
        if r.returncode != 0:
            continue
        if cmd[0] == "chronyc":
            out.update(parse_chrony_tracking(r.stdout))
            if "leap_status" in out:
                out["synchronized"] = out["leap_status"] == "Normal"
        else:
            keys = dict(line.split("=", 1) for line in r.stdout.splitlines() if "=" in line)
            if "NTPSynchronized" in keys:
                out["ntp_synchronized"] = keys["NTPSynchronized"]
                if out["synchronized"] is None:
                    out["synchronized"] = keys["NTPSynchronized"] == "yes"
    if "chronyc" not in out and "timedatectl" not in out:
        out["sync"] = "unknown (no chronyc or timedatectl on this host)"
    return out


def clock_step(start: Any, end: Any) -> float | None:
    """How far the wall clock moved against the monotonic clock between two clock states."""
    try:
        return (end["wall"] - start["wall"]) - (end["monotonic"] - start["monotonic"])
    except (KeyError, TypeError):
        return None


def clock_steps(roles: dict[str, Any], client: dict[str, Any] | None) -> dict[str, float | None]:
    """The step of each role's clock over the role, and of the load generator's over its run."""
    steps = {name: clock_step((r or {}).get("clock_start"), (r or {}).get("clock"))
             for name, r in roles.items()}  # fmt: skip
    lg = ((client or {}).get("loadgen") or {}).get("clock") or {}
    steps["load generator"] = lg.get("step_s")
    return steps


def step_warning(steps: dict[str, float | None]) -> str | None:
    """A description of every clock step above ``MAX_CLOCK_STEP_S``, or None (finding 18)."""
    big = {k: round(v, 3) for k, v in steps.items() if v is not None and abs(v) > MAX_CLOCK_STEP_S}
    if not big:
        return None
    return (f"wall clock stepped during the run ({big} s against the monotonic clock): the "
            "interference and telemetry logs are off the request times by that much")  # fmt: skip


def clock_checks(roles: dict[str, Any], allow_unverified: bool) -> tuple[list[str], list[str]]:
    """(problems that fail a two-host run, states accepted unverified) from every recorded clock
    state of both roles, at their start and end (review C, finding 3)."""
    problems: list[str] = []
    unverified: list[str] = []
    for role, r in roles.items():
        for when, st in (("start", (r or {}).get("clock_start")), ("end", (r or {}).get("clock"))):
            where = f"{role} host at the {when}"
            if not isinstance(st, dict):
                st = {}
            if st.get("synchronized") is False:
                detail = st.get("leap_status") or f"NTPSynchronized={st.get('ntp_synchronized')}"
                problems.append(f"clock not synchronized on the {where} ({detail})")
                continue
            bound = st["error_bound_s"] if "error_bound_s" in st else st.get("offset_s")
            if bound is None:
                if allow_unverified:
                    unverified.append(where)
                else:
                    problems.append(f"clock error unknown on the {where} (no chrony tracking); "
                                    "--allow-unverified-clock accepts it and records that")  # fmt: skip
            elif bound > MAX_CLOCK_OFFSET_S:
                problems.append(f"clock error up to {bound:.3f} s on the {where}, above "
                                f"{MAX_CLOCK_OFFSET_S} s")  # fmt: skip
    return problems, unverified


SMI_TIMEOUT_S = 30.0  #: a query of a wedged driver can hang; it is given up after this


def nvidia_smi(args: list[str], timeout_s: float | None = None) -> tuple[str | None, str | None]:
    """(stdout, problem) of one ``nvidia-smi`` query. A stall or a failure is returned as the
    problem, never raised (review C, finding 13); (None, None) means there is no nvidia-smi."""
    if not shutil.which("nvidia-smi"):
        return None, None
    timeout = SMI_TIMEOUT_S if timeout_s is None else timeout_s
    try:
        r = subprocess.run(["nvidia-smi", *args], capture_output=True, text=True, check=False,
                           timeout=timeout)  # fmt: skip
    except subprocess.TimeoutExpired:
        return None, f"nvidia-smi timed out after {timeout:.0f} s"
    except (subprocess.SubprocessError, OSError) as exc:
        return None, f"nvidia-smi failed: {type(exc).__name__}: {exc}"
    if r.returncode != 0:
        return r.stdout, f"nvidia-smi exited with code {r.returncode}: {r.stderr.strip()[:200]}"
    return r.stdout, None


def inventory() -> dict[str, Any]:
    inv: dict[str, Any] = {
        "host": platform.node(),
        "cpu": platform.processor() or platform.machine(),
        "nproc": os.cpu_count(),
        "python": sys.version.split()[0],
        "kernel": platform.release(),
        "gpus": [],
    }
    q = "name,driver_version,memory.total,pci.bus_id,clocks.max.sm,power.limit"
    out, problem = nvidia_smi([f"--query-gpu={q}", "--format=csv,noheader"])
    inv["gpus"] = (out or "").strip().splitlines()
    if problem:
        inv["gpu_query_error"] = problem
    return inv


def gpu_memory_used_mib(timeout_s: float | None = None) -> tuple[list[float], str | None]:
    """GPU memory in use per GPU, and a problem if nvidia-smi failed or stalled ([] without it)."""
    out, problem = nvidia_smi(["--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                              timeout_s)  # fmt: skip
    try:
        return [float(x) for x in (out or "").split() if x.strip()], problem
    except ValueError:
        return [], problem or f"nvidia-smi gave no numbers: {(out or '').strip()[:100]!r}"


def scrape(url: str, gauges: tuple[str, ...], until: float, out: Path, flag: dict) -> None:
    """Engine gauges at 1 Hz (Prometheus text format); a missing endpoint leaves empty values.
    A failure of the scraper itself is recorded in ``flag["error"]``, never lost with the thread."""
    try:
        with open(out, "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["t", *gauges])
            while time.time() < until and not flag.get("stop"):
                row = [f"{time.time():.3f}"]
                try:
                    with urllib.request.urlopen(url, timeout=0.5) as r:
                        text = r.read().decode(errors="replace")
                    flag["answered"] = True
                except _HTTP_ERRORS:
                    text = ""
                for g in gauges:
                    m = re.search(rf"^{re.escape(g)}(?:{{[^}}]*}})?\s+(\S+)", text, re.MULTILINE)
                    row.append(m.group(1) if m else "")
                w.writerow(row)
                fh.flush()
                time.sleep(1.0)
    except Exception as e:  # recorded in the manifest (metrics_error)
        flag["error"] = f"{type(e).__name__}: {e}"


def scaled(cell: dict[str, Any]) -> float:
    s = float(cell.get("time_scale", 1.0))
    if not 0 < s <= 1:
        raise ValueError("time_scale must be in (0, 1]")
    return s


def schedule_for(cell: dict[str, Any]) -> list[Episode]:
    """The cell's interference episodes, drawn from its seed (time-scaled in dry runs)."""
    kinds = tuple(cell.get("interference", ()))
    if not kinds:
        return []
    bad = set(kinds) - KINDS
    if bad:
        raise ValueError(f"unknown interference kinds {sorted(bad)}")
    s = scaled(cell)
    return make_schedule(
        int(cell["seed"]), float(cell["duration_s"]), warmup_s=150.0 * s, mean_gap_s=150.0 * s,
        min_gap_s=90.0 * s, tail_s=60.0 * s, kinds=kinds,
        ramps=tuple(r * s for r in (0.0, 15.0, 30.0, 60.0)), plateau=(20.0 * s, 90.0 * s),
    )  # fmt: skip


def engine_config(cell: dict[str, Any], port: int) -> EngineConfig:
    fake = cell.get("fake_engine", {})
    fake_args: list[str] = []
    for k, v in fake.items():
        if k == "slowdown_max":
            continue
        flag = "--" + k.replace("_", "-")
        if v is True:
            fake_args.append(flag)
        elif v is not False:
            fake_args += [flag, str(v)]
    return EngineConfig(
        str(cell["engine"]), str(cell["model"]), port=port,
        max_num_seqs=int(cell.get("max_num_seqs", 256)),
        mem_fraction=0.6 * float(cell.get("mem_fraction_scale", 1.0)), fake_args=tuple(fake_args),
    )  # fmt: skip


def warmup(base: str, model: str, n: int, timeout_s: float) -> dict[str, Any]:
    """Unrecorded requests that bring the fresh engine to a steady state before T0."""
    body = json.dumps(
        {"model": model, "prompt": list(range(1000, 1128)), "max_tokens": 16, "min_tokens": 16,
         "ignore_eos": True, "temperature": 0.0, "stream": False}
    ).encode()  # fmt: skip
    start = time.monotonic()
    failures = 0
    for _ in range(n):
        req = urllib.request.Request(
            f"{base}/v1/completions", data=body, headers={"Content-Type": "application/json"}
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout_s) as r:
                r.read()
        except _HTTP_ERRORS:
            failures += 1
    if failures == n:
        raise RuntimeError("every warm-up request failed")
    return {"warmup_requests": n, "warmup_failures": failures, "warmup_s": time.monotonic() - start}


def group_members(pgid: int) -> list[int]:
    """Live (not zombie) processes in process group ``pgid``: from /proc on Linux, else a probe."""
    proc = Path("/proc")
    if not proc.is_dir():
        try:
            os.killpg(pgid, 0)
        except ProcessLookupError:
            return []
        except PermissionError:
            pass
        return [pgid]
    members = []
    for d in proc.iterdir():
        if not d.name.isdigit():
            continue
        try:
            rest = (d / "stat").read_text().rsplit(")", 1)[-1].split()
        except OSError:
            continue
        if len(rest) >= 3 and rest[0] != "Z" and rest[2] == str(pgid):
            members.append(int(d.name))
    return members


def stop_group(pgid: int, timeout_s: float) -> bool:
    """SIGTERM, then SIGKILL, to every process of group ``pgid``; whether the group is gone."""
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(pgid, signal.SIGTERM)
    deadline = time.monotonic() + timeout_s
    while group_members(pgid) and time.monotonic() < deadline:
        time.sleep(0.1)
    if group_members(pgid):
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(pgid, signal.SIGKILL)
        end = time.monotonic() + 10
        while group_members(pgid) and time.monotonic() < end:
            time.sleep(0.1)
    return not group_members(pgid)


def stop(proc: subprocess.Popen[bytes] | None, timeout_s: float) -> int | None:
    """Stop a process and everything it started (its own session), even if the session's leader
    has already exited and left children behind; returns the leader's exit code."""
    if proc is None:
        return None
    pgid = proc.pid
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(pgid, signal.SIGTERM)
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if proc.poll() is not None and not group_members(pgid):
            return proc.returncode
        time.sleep(0.1)
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(pgid, signal.SIGKILL)
    with contextlib.suppress(subprocess.TimeoutExpired):
        proc.wait(timeout=30)
    end = time.monotonic() + 10
    while group_members(pgid) and time.monotonic() < end:
        time.sleep(0.1)
    return proc.returncode


#: Run before a child's own program on Linux: SIGTERM when the runner dies (PR_SET_PDEATHSIG), so
#: a runner killed with SIGKILL does not leave the engine, telemetry and load running (finding 17).
_PDEATHSIG = (
    "import ctypes, os, signal, sys\n"
    "try:\n    ctypes.CDLL(None).prctl(1, int(signal.SIGTERM))\nexcept Exception:\n    pass\n"
    "if os.getppid() != int(sys.argv[1]):\n    sys.exit(0)\n"
    "os.execvp(sys.argv[2], sys.argv[2:])\n"
)
PROCESSES = "processes.json"  #: every process group a run started (finding 17)


def with_parent_death_signal(cmd: list[str]) -> list[str]:
    if not sys.platform.startswith("linux"):
        return list(cmd)
    return [sys.executable, "-c", _PDEATHSIG, str(os.getpid()), *map(str, cmd)]


def _proc_stat(pid: int) -> list[str] | None:
    """Fields 3 onwards of /proc/<pid>/stat, or None."""
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    except (OSError, IndexError):
        return None


def start_ticks(pid: int) -> int | None:
    """When process ``pid`` started (clock ticks since boot; field 22 of /proc/<pid>/stat)."""
    f = _proc_stat(pid)
    return int(f[19]) if f is not None and len(f) > 19 else None


def boot_id() -> str | None:
    with contextlib.suppress(OSError):
        return Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    return None


def record_process(run_dir: Path | None, name: str, proc: subprocess.Popen[bytes]) -> None:
    """Add a process group this runner started to ``<run_dir>/processes.json``."""
    if run_dir is None:
        return
    path = run_dir / PROCESSES
    rec = read_manifest(path)[0] if path.exists() else None
    if rec is None:
        me = os.getpid()
        rec = {"runner": {"pid": me, "start_ticks": start_ticks(me)}, "boot_id": boot_id(),
               "groups": []}  # fmt: skip
    rec.setdefault("groups", []).append({"name": name, "pgid": proc.pid,
                                        "start_ticks": start_ticks(proc.pid),
                                        "started": time.time()})  # fmt: skip
    write_text_atomic(path, json.dumps(rec, indent=1))


def stop_stale_groups(root: Path) -> list[dict[str, Any]]:
    """Stop the process groups that an earlier runner, killed before its cleanup, left behind in
    any run folder under ``root`` (review C, finding 17).

    A group counts as left behind only if this boot started it, the runner that started it is no
    longer running, and the group is still the one it started: its leader has the recorded start
    time, or the leader is gone and the remaining members are in the leader's session (Linux does
    not reuse a process ID while it names a live group or session)."""
    me = boot_id()
    if me is None:  # no /proc: nothing can be identified safely
        return []
    stopped = []
    for path in sorted([*root.glob(f"*/{PROCESSES}"), *root.glob(f"attempts/*/{PROCESSES}")]):
        rec = read_manifest(path)[0]
        if not rec or rec.get("boot_id") != me:
            continue
        runner = rec.get("runner") or {}
        pid, ticks = runner.get("pid"), runner.get("start_ticks")
        if isinstance(pid, int) and ticks is not None and start_ticks(pid) == ticks:
            continue  # its runner is still running: not left behind
        for g in rec.get("groups", []):
            pgid = g.get("pgid")
            if not isinstance(pgid, int):
                continue
            leader = start_ticks(pgid)
            if leader is not None and leader != g.get("start_ticks"):
                continue  # the ID now belongs to another process
            members = [m for m in group_members(pgid)
                       if (f := _proc_stat(m)) is not None and len(f) > 3 and f[3] == str(pgid)]  # fmt: skip
            if not members:
                continue
            gone = stop_group(pgid, 10)
            stopped.append({"run_folder": str(path.parent.relative_to(root)), "name": g.get("name"),
                            "pgid": pgid, "members": members, "stopped": gone})  # fmt: skip
    return stopped


def spawn(
    cmd: list[str], record: Path | None = None, name: str = "", **kw: Any
) -> subprocess.Popen[bytes]:
    """Start ``cmd`` in its own session (``stop`` ends the whole group), with the parent-death
    signal, and record the group in ``record/processes.json``."""
    proc = subprocess.Popen(with_parent_death_signal(cmd), start_new_session=True, **kw)
    record_process(record, name or Path(str(cmd[0])).name, proc)
    return proc


def merge_interference(out: Path, sched: list[Episode]) -> int:
    """One ``interference.jsonl`` with episode numbers of the full schedule (the interferers each
    number their own sub-schedule)."""
    key = {(e.kind, round(e.start_s, 3)): i for i, e in enumerate(sched)}
    events = []
    for name in ("interference_cpu.jsonl", "interference_gpu.jsonl", "interference_fake.jsonl"):
        p = out / name
        if not p.exists():
            continue
        for line in p.read_text().splitlines():
            ev = json.loads(line)
            ev["episode"] = key[(ev["kind"], round(float(ev["start_s"]), 3))]
            ev["log"] = name
            events.append(ev)
    events.sort(key=lambda e: (e["wall"], e["event"] == "start"))
    (out / "interference.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events))
    return len(events)


class ServerSide:
    """The serving host's part of one run."""

    def __init__(self, cell: dict[str, Any], out: Path, port: int) -> None:
        self.cell, self.out = cell, out
        self.ec = engine_config(cell, port)
        self.base = f"http://127.0.0.1:{port}"
        self.scale = scaled(cell)
        self.sched = schedule_for(cell)
        self.engine: subprocess.Popen[bytes] | None = None
        self.side: list[subprocess.Popen[bytes]] = []
        self.side_names: list[str] = []
        self.side_logs: list[Any] = []
        self.flag: dict[str, Any] = {}
        self.lifecycle: dict[str, Any] = {"mode": LIFECYCLE}
        self.gpu_problems: list[str] = []
        self.slog: Any = None
        self.gpu_log: Any = None

    def _side(self, name: str, cmd: list[str], **kw: Any) -> None:
        log = open(self.out / f"side-{name}.log", "w")  # noqa: SIM115 - closed in finish()
        self.side_logs.append(log)
        self.side.append(spawn(cmd, self.out, name, stderr=log, **({"stdout": log} | kw)))
        self.side_names.append(name)

    def _gpu_memory(self, when: str) -> list[float]:
        mem, problem = gpu_memory_used_mib()
        if problem:
            self.gpu_problems.append(f"{when}: {problem}")
        return mem

    def start(self) -> None:
        with (
            contextlib.suppress(OSError),
            socket.create_connection(("127.0.0.1", self.ec.port), timeout=1),
        ):
            raise RuntimeError(
                f"port {self.ec.port} is already in use (a stale engine from an earlier run?)"
            )
        kinds = {e.kind for e in self.sched}
        if kinds & {"gpu-train", "gpu-copy"} and not shutil.which("nvidia-smi"):
            raise RuntimeError("GPU interference planned but no GPU on this host")
        if "fake-slow" in kinds and self.ec.engine != "fake":
            raise RuntimeError("fake-slow interference only exists for the fake engine")
        self.lifecycle["gpu_memory_before_mib"] = self._gpu_memory("before the run")
        self.slog = open(self.out / "server.log", "w")  # noqa: SIM115 - closed in finish()
        self.lifecycle["engine_start"] = time.time()
        self.engine = spawn(self.ec.command(), self.out, "engine", stdout=self.slog,
                            stderr=subprocess.STDOUT)  # fmt: skip
        timeout = 60.0 if self.ec.engine == "fake" else 900.0
        self.lifecycle["startup_s"] = wait_ready(f"{self.base}/health", timeout, self.engine)
        self.lifecycle["engine_ready"] = time.time()
        self.lifecycle["served_models"] = check_model(self.base, self.ec.served_model())
        self.lifecycle.update(warmup(self.base, self.ec.served_model(), WARMUP_REQUESTS, 600.0))
        self.lifecycle["settle_s"] = SETTLE_S * self.scale

    def run_side(self, t0: float, until: float) -> None:
        """Telemetry and interference from ``t0`` (both stop at ``until``)."""
        self.until = until
        py = sys.executable
        threading.Thread(
            target=scrape,
            args=(f"{self.base}/metrics", self.ec.queue_gauges(), until,
                  self.out / "engine_metrics.csv", self.flag),
            daemon=True,
        ).start()  # fmt: skip
        self._side("sysmon", [py, str(HERE.parent / "cpu_testbed" / "sysmon.py"), "--out",
                              str(self.out / "sysmon.csv"), "--until", str(until),
                              "--metrics-url", f"{self.base}/metrics"])  # fmt: skip
        if shutil.which("nvidia-smi"):
            self.gpu_log = open(self.out / "gpu.csv", "w")  # noqa: SIM115 - closed in finish()
            q = ("timestamp,utilization.gpu,utilization.memory,memory.used,clocks.sm,"
                 "temperature.gpu,power.draw,clocks_throttle_reasons.active")  # fmt: skip
            self._side("nvidia-smi", ["nvidia-smi", f"--query-gpu={q}", "--format=csv", "-l", "1"],
                       stdout=self.gpu_log)  # fmt: skip
        (self.out / "schedule.json").write_text(
            json.dumps([asdict(e) for e in self.sched], indent=1)
        )
        dur = str(self.cell["duration_s"])
        cpu = [e for e in self.sched if e.kind in ("cpu", "membw")]
        gpu = [e for e in self.sched if e.kind.startswith("gpu")]
        fake = [e for e in self.sched if e.kind == "fake-slow"]
        if cpu:
            (self.out / "schedule_cpu.json").write_text(json.dumps([asdict(e) for e in cpu]))
            self._side("interferer-cpu", [py, str(HERE.parent / "cpu_testbed" / "interferer.py"),
                                          "--schedule", str(self.out / "schedule_cpu.json"),
                                          "--t-load-start", str(t0), "--duration", dur, "--log",
                                          str(self.out / "interference_cpu.jsonl")])  # fmt: skip
        if gpu:
            (self.out / "schedule_gpu.json").write_text(json.dumps([asdict(e) for e in gpu]))
            self._side("interferer-gpu", [py, str(HERE / "gpu_interferer.py"), "--seed",
                                          str(self.cell["seed"]), "--t-load-start", str(t0),
                                          "--duration", dur, "--schedule",
                                          str(self.out / "schedule_gpu.json"), "--log",
                                          str(self.out / "interference_gpu.jsonl")])  # fmt: skip
        if fake:
            factor = float(self.cell.get("fake_engine", {}).get("slowdown_max", 4.0))
            body = json.dumps({"t0": t0, "episodes": [asdict(e) for e in fake],
                               "max_factor": factor}).encode()  # fmt: skip
            req = urllib.request.Request(f"{self.base}/admin/slowdown", data=body)
            with urllib.request.urlopen(req, timeout=10) as r:
                r.read()
            with open(self.out / "interference_fake.jsonl", "w") as fh:  # applied by the clock
                for e in fake:
                    for ev, t in (("start", e.start_s), ("end", e.end_s)):
                        fh.write(json.dumps({"event": ev, "episode": 0, "wall": t0 + t,
                                             "rel": t, **asdict(e)}) + "\n")  # fmt: skip

    def wait(self, until: float) -> None:
        while time.time() < until:
            if self.engine is not None and self.engine.poll() is not None:
                return
            time.sleep(0.2)

    def emergency_stop(self) -> None:
        """Stop every process of the run, ignoring errors (after a failure inside ``finish``)."""
        for p in [*self.side, *([self.engine] if self.engine is not None else [])]:
            with contextlib.suppress(Exception):
                stop(p, 10)
        for f in [*self.side_logs, self.gpu_log, self.slog]:
            with contextlib.suppress(Exception):
                if f is not None:
                    f.close()

    def finish(self, wait_for_until: bool) -> dict[str, Any]:
        """Stop telemetry, interferers and the engine; returns the server-side record. An
        exception inside it still stops every process and becomes the record's failure (review C,
        finding 13).

        With ``wait_for_until`` (the server role on its own host, which cannot see when the load
        ends) telemetry and interferers run until ``until``; otherwise they are stopped at once."""
        try:
            return self._finish(wait_for_until)
        except Exception as exc:
            self.emergency_stop()
            return {"failed": f"teardown error: {type(exc).__name__}: {exc}",
                    "runner_traceback": traceback.format_exc()[-4000:],
                    "lifecycle": self.lifecycle, "server_cmd": self.ec.command(),
                    "served_model": self.ec.served_model(), "server_exited_early": False,
                    "server_returncode": None}  # fmt: skip

    def _finish(self, wait_for_until: bool) -> dict[str, Any]:
        early = self.engine is not None and self.engine.poll() is not None
        code = self.engine.returncode if early and self.engine is not None else None
        side: list[dict[str, Any]] = []
        for name, p in zip(self.side_names, self.side, strict=True):
            if wait_for_until and name != "nvidia-smi":  # nvidia-smi -l never ends itself
                remaining = max(getattr(self, "until", 0.0) - time.time(), 0.0)
                with contextlib.suppress(subprocess.TimeoutExpired):
                    p.wait(timeout=remaining + 10)
            own = p.poll()  # exited on its own before we stopped it?
            stop(p, 10)
            side.append({"name": name, "exited_on_its_own": own is not None,
                         "returncode": own if own is not None else p.returncode})  # fmt: skip
        for log in self.side_logs:
            log.close()
        self.flag["stop"] = True
        t = time.monotonic()
        stop(self.engine, 60)
        if self.gpu_log is not None:
            self.gpu_log.close()
        if self.slog is not None:
            self.slog.close()
        before = self.lifecycle.get("gpu_memory_before_mib") or []
        released: bool | None = None
        if before:
            released = False
            deadline = time.monotonic() + 120
            while time.monotonic() < deadline:
                now = self._gpu_memory("teardown")
                if not now:  # nvidia-smi stalled or failed: the release cannot be checked
                    released = None
                    break
                if all(a <= b + 512 for a, b in zip(now, before, strict=False)):
                    released = True
                    break
                time.sleep(1)
        self.lifecycle.update(teardown_s=time.monotonic() - t, gpu_memory_released=released)
        if self.gpu_problems:
            self.lifecycle["gpu_query_errors"] = self.gpu_problems
        n_events = merge_interference(self.out, self.sched) if self.sched else 0
        rec: dict[str, Any] = {
            "server_cmd": self.ec.command(),
            "served_model": self.ec.served_model(),
            "server_exited_early": early,
            "server_returncode": code,
            "lifecycle": self.lifecycle,
            "metrics_available": bool(self.flag.get("answered")) and not self.flag.get("error"),
            "metrics_error": self.flag.get("error"),
            "side_processes": side,
            "n_episodes": len(self.sched),
            "interference_events": n_events,
        }
        # A run whose interference did not happen as planned is not the planned treatment.
        crashed = [s for s in side if s["name"].startswith("interferer")
                   and s["exited_on_its_own"] and s["returncode"] != 0]  # fmt: skip
        if crashed:
            rec["failed"] = "; ".join(f"{s['name']} exited with code {s['returncode']} "
                                      f"(side-{s['name']}.log)" for s in crashed)  # fmt: skip
        elif self.sched and self.engine is not None and n_events != 2 * len(self.sched):
            rec["failed"] = (f"interference incomplete: {n_events} of {2 * len(self.sched)} "
                             "start and end events logged")  # fmt: skip
        return rec


def plan_part(cell: dict[str, Any], out: Path, capacity: float) -> dict[str, Any]:
    """The planned treatment, written before anything starts (it depends on nothing measured)."""
    plan, record = build_plan(cell, capacity)
    save_plan(plan, record, cell, out, WINDOW_S * scaled(cell))
    return record


def load_part(
    cell: dict[str, Any], url: str, model: str, out: Path, t0: float, record: dict[str, Any],
    logprobs: bool = False,
) -> dict[str, Any]:  # fmt: skip
    """The load generator from T0 (a subprocess, stopped cleanly on a signal). A generator that
    exits non-zero on its own is a failure; one stopped by our signal is an interruption. Its own
    record (``loadgen.json``: open-file limits, clock pair, counts, why it failed) goes into the
    client's record as ``loadgen``."""
    if time.time() > t0 + 1.0:
        raise RuntimeError(f"T0 passed {time.time() - t0:.1f} s ago before the load could start")
    meta_path = out / "loadgen.json"
    cmd = [sys.executable, str(HERE / "openai_loadgen.py"), "--requests",
           str(out / "requests_plan.jsonl"), "--url", url, "--model", model, "--t0", str(t0),
           "--out", str(out / "requests.csv"), "--seed", str(cell["seed"]), "--timeout",
           str(TIMEOUT_S * scaled(cell)), "--meta", str(meta_path)]  # fmt: skip
    if logprobs:
        cmd.append("--logprobs")
    # Its own session: a signal to our process group reaches it only through us, once, so its
    # cleanup (writing a row for every planned request) is not cut short by a second signal.
    gen = subprocess.Popen(with_parent_death_signal(cmd), stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, start_new_session=True)  # fmt: skip
    record_process(out, "load generator", gen)
    interrupted = None
    try:
        stdout, stderr = gen.communicate()
    except Interrupted as exc:
        interrupted = str(exc)
        gen.send_signal(signal.SIGTERM)
        try:
            stdout, stderr = gen.communicate(timeout=60)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(gen.pid, signal.SIGKILL)
            stdout, stderr = gen.communicate()
            interrupted += " (load generator killed after 60 s)"
    meta: dict[str, Any] | None = None
    with contextlib.suppress(OSError, ValueError):
        meta = json.loads(meta_path.read_text())
    failed = None
    if gen.returncode != 0 and interrupted is None:
        why = (meta or {}).get("failed")
        failed = f"load generator exited with code {gen.returncode}" + (f": {why}" if why else "")
    (out / "loadgen.log").write_bytes(stdout + stderr)
    return {
        "loadgen_cmd": cmd,
        "loadgen_returncode": gen.returncode,
        "loadgen": meta,
        "interrupted": interrupted,
        "failed": failed,
        "plan_record": record,
        "rate": record["mean_rate_rps"],
    }


def manifest(
    cell: dict[str, Any], t0: float, capacity: float, server: dict | None, client: dict | None,
    roles: dict[str, Any], t_end: float, out: Path | None = None,
) -> dict[str, Any]:  # fmt: skip
    """The run's manifest. With ``out`` (the run folder, holding the plan and ``requests.csv``),
    it also records whether the planned treatment was delivered (``fidelity.py``). A failure or an
    interruption on either side is carried over, both if both sides report one."""
    engine = str(cell["engine"])

    def both(key: str) -> str | None:
        found = [str(v) for v in ((client or {}).get(key), (server or {}).get(key)) if v]
        return "; ".join(dict.fromkeys(found)) or None

    m = {
        "run_id": cell["run_id"],
        "cell": cell,
        "seed": cell["seed"],
        "trace": cell["source"],
        "rate": (client or {}).get("rate"),
        "capacity_rps": capacity,
        "duration_s": cell["duration_s"],
        "time_scale": scaled(cell),
        "t_load_start": t0,
        "t_end": t_end,
        "engine": engine,
        "model": cell["model"],
        "model_id": MODELS[cell["model"]]["id"] if engine != "fake" else "fake",
        "versions": VERSIONS,
        "executed_on_gpu": engine != "fake"
        and bool(((roles.get("server") or {}).get("inventory") or {}).get("gpus")),
        "interrupted": both("interrupted"),
        "failed": both("failed"),
        "server_exited_early": bool((server or {}).get("server_exited_early")),
        "server_returncode": (server or {}).get("server_returncode"),
        "loadgen_on_serving_host": (roles.get("server") or {}).get("host")
        == (roles.get("client") or {}).get("host"),
        "server": server,
        "client": client,
        "roles": roles,
        "clock_steps_s": clock_steps(roles, client),
        "warnings": [],
        "repo_commit": subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=REPO, capture_output=True, text=True, check=False
        ).stdout.strip() or "unknown",
    }  # fmt: skip
    files = ("requests.csv", "offered_load.csv", "plan_record.json")
    if (out is not None and not m["interrupted"] and not m["failed"] and math.isfinite(t0)
            and all((out / f).exists() for f in files)):  # fmt: skip
        try:
            fid = treatment_fidelity(out, t0)
        except (OSError, ValueError, KeyError) as exc:
            m["failed"] = f"treatment fidelity could not be computed: {type(exc).__name__}: {exc}"
        else:
            m["treatment_fidelity"] = fid
            reason = not_realized_reason(fid)
            if reason:
                m["treatment_not_realized"] = reason
    return m


def run_both(
    cell: dict[str, Any], out: Path, capacity: float, port: int, logprobs: bool = False
) -> dict[str, Any]:
    clock_start = clock_state()
    srv = ServerSide(cell, out, port)
    server: dict[str, Any] = {}
    client: dict[str, Any] | None = None
    t0 = t_end = float("nan")
    stopped: dict[str, str] = {}
    try:
        record = plan_part(cell, out, capacity)
        srv.start()
        t0 = time.time() + srv.lifecycle["settle_s"]
        until = t0 + float(cell["duration_s"]) + TIMEOUT_S * scaled(cell) + 2.0
        srv.run_side(t0, until)
        url = f"{srv.base}/v1/completions"
        client = load_part(cell, url, srv.ec.served_model(), out, t0, record, logprobs)
        t_end = time.time()
    except Interrupted as exc:
        stopped["interrupted"] = str(exc)
    except (RuntimeError, OSError, ValueError, http.client.HTTPException) as exc:
        stopped["failed"] = f"{type(exc).__name__}: {exc}"
    except Exception as exc:  # anything else still ends in a full manifest (review C, 13)
        stopped["failed"] = f"runner error: {type(exc).__name__}: {exc}"
        stopped["runner_traceback"] = traceback.format_exc()[-4000:]
    finally:
        # One host: the load generator has finished (or stopped), so stop everything now.
        with cleanup_phase():
            server = srv.finish(wait_for_until=False)
    with cleanup_phase():
        if "failed" in server and "failed" in stopped:
            stopped["failed"] += "; " + server["failed"]
        server.update(stopped)
        signalled_during_cleanup(server)
        role = {"host": platform.node(), "inventory": inventory(), "clock": clock_state(),
                "clock_start": clock_start}  # fmt: skip
        m = manifest(cell, t0, capacity, server, client, {"server": role, "client": role},
                     t_end, out=out)  # fmt: skip
        warning = step_warning(m["clock_steps_s"])
        if warning:  # one host: recorded, not failed (finding 18)
            m["warnings"].append(warning)
        return m


def run_server(cell: dict[str, Any], out: Path, port: int, t0: float) -> dict[str, Any]:
    record: dict[str, Any] = {"clock_start": clock_state()}
    srv = ServerSide(cell, out, port)
    try:
        srv.start()
        if time.time() + srv.lifecycle["settle_s"] > t0:
            raise RuntimeError("the engine was not ready and settled before T0; choose a later T0")
        until = t0 + float(cell["duration_s"]) + TIMEOUT_S * scaled(cell) + 2.0
        srv.run_side(t0, until)
        srv.wait(until)
    except Interrupted as exc:
        record["interrupted"] = str(exc)
    except (RuntimeError, OSError, ValueError, http.client.HTTPException) as exc:
        record["failed"] = f"{type(exc).__name__}: {exc}"
    except Exception as exc:  # anything else still ends in a full manifest (review C, 13)
        record["failed"] = f"runner error: {type(exc).__name__}: {exc}"
        record["runner_traceback"] = traceback.format_exc()[-4000:]
    finally:
        with cleanup_phase():
            fin = srv.finish(wait_for_until=not (record.get("interrupted") or record.get("failed")))
            if fin.get("failed") and record.get("failed"):
                fin["failed"] = record["failed"] + "; " + fin["failed"]
            record.update({k: v for k, v in fin.items() if k != "failed" or v})
    with cleanup_phase():
        signalled_during_cleanup(record)
        record.update(role="server", host=platform.node(), inventory=inventory(),
                      clock=clock_state())  # fmt: skip
    return record


def run_client(
    cell: dict[str, Any], out: Path, url: str, model: str, t0: float, capacity: float,
    ready_timeout: float, logprobs: bool = False,
) -> dict[str, Any]:  # fmt: skip
    """The load host's part. It starts no engine and no interferer, whatever happens."""
    base = base_url(url)
    record: dict[str, Any] = {"role": "client", "url": url, "engine_started": False,
                              "clock_start": clock_state()}  # fmt: skip
    try:
        plan_record = plan_part(cell, out, capacity)
        record["server_ready_wait_s"] = wait_ready(f"{base}/health", ready_timeout)
        record["served_models"] = check_model(base, model)
        while time.time() < t0 - 0.5:
            time.sleep(0.1)
        record.update(load_part(cell, url, model, out, t0, plan_record, logprobs))
    except Interrupted as exc:
        record["interrupted"] = str(exc)
    except (RuntimeError, OSError, ValueError, http.client.HTTPException) as exc:
        record["failed"] = f"{type(exc).__name__}: {exc}"
    except Exception as exc:  # anything else still ends in a full manifest (review C, 13)
        record["failed"] = f"runner error: {type(exc).__name__}: {exc}"
        record["runner_traceback"] = traceback.format_exc()[-4000:]
    with cleanup_phase():
        signalled_during_cleanup(record)
        record["t_end"] = time.time()
        record.update(host=platform.node(), inventory=inventory(), clock=clock_state())
    return record


SERVER_FILES = (
    "server.log",
    "sysmon.csv",
    "gpu.csv",
    "engine_metrics.csv",
    "schedule.json",
    "schedule_cpu.json",
    "schedule_gpu.json",
    "interference.jsonl",
    "interference_cpu.jsonl",
    "interference_gpu.jsonl",
    "interference_fake.jsonl",
)
CLIENT_FILES = ("requests_plan.jsonl", "plan_record.json", "offered_load.csv", "requests.csv",
                "loadgen.log", "loadgen.json")  # fmt: skip


def _role_manifest(path: Path, role: str) -> dict[str, Any]:
    """A role's manifest; a missing or unreadable one is a failure of that role, not a crash."""
    man, why = read_manifest(path)
    if man is None:
        return {"failed": f"the {role} role left no readable {path.name} ({why})"}
    return man


def _float(x: Any) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return float("nan")


def merge(
    cell: dict[str, Any], server_dir: Path, client_dir: Path, out: Path, capacity: float,
    allow_unverified_clock: bool = False, attempts: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:  # fmt: skip
    """One run folder from the two hosts' folders (files copied, manifests combined).

    The folder is built under a temporary name and renamed into place when complete, so a merge
    that fails leaves nothing behind; a role that crashed before writing a full manifest makes the
    run failed instead of stopping the merge (review C, finding 13). The clock checks are in
    ``clock_checks`` and ``clock_steps``."""
    if out.exists():
        raise FileExistsError(errno.EEXIST, "an earlier attempt exists (re-run with --rerun)",
                              str(out))  # fmt: skip
    srv = _role_manifest(server_dir / "manifest_server.json", "server")
    cli = _role_manifest(client_dir / "manifest_client.json", "client")
    tmp = out.parent / f".{out.name}.merging-{os.getpid()}"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    try:
        for name in SERVER_FILES:
            if (server_dir / name).exists():
                shutil.copy2(server_dir / name, tmp / name)
        for name in CLIENT_FILES:
            if (client_dir / name).exists():
                shutil.copy2(client_dir / name, tmp / name)
        roles = {
            "server": {k: srv.get(k) for k in ("host", "inventory", "clock", "clock_start")},
            "client": {k: cli.get(k) for k in ("host", "inventory", "clock", "clock_start", "url")},
        }
        drop = ("inventory", "clock", "clock_start", "t0")
        srv_rec = {k: v for k, v in srv.items() if k not in drop}
        cli_rec = {k: v for k, v in cli.items() if k not in drop}
        t0_srv, t0_cli = _float(srv.get("t0")), _float(cli.get("t0"))
        t0 = t0_cli if math.isfinite(t0_cli) else t0_srv
        m = manifest(cell, t0, capacity, srv_rec, cli_rec, roles, _float(cli.get("t_end")),
                     out=tmp)  # fmt: skip
        problems = []
        if not math.isclose(t0_srv, t0_cli, rel_tol=0.0, abs_tol=1e-6):
            problems.append(f"server and client used different T0 ({srv.get('t0')} and "
                            f"{cli.get('t0')})")  # fmt: skip
        m["clock_offsets_s"] = {r: (roles[r]["clock"] or {}).get("offset_s") for r in roles}
        clock_problems, unverified = clock_checks(roles, allow_unverified_clock)
        problems += clock_problems
        if unverified:
            m["clock_check_override"] = unverified
            m["warnings"].append("clock error not verified (--allow-unverified-clock) on the "
                                 + ", ".join(unverified))  # fmt: skip
        warning = step_warning(m["clock_steps_s"])
        if warning:  # two hosts: the logs can no longer be aligned, so the run fails (finding 18)
            problems.append(warning)
        if problems:
            m["failed"] = "; ".join(filter(None, [m.get("failed"), *problems]))
        if attempts:
            m["attempts"] = attempts
        write_text_atomic(tmp / "manifest.json", json.dumps(m, indent=1, default=str))
        os.rename(tmp, out)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return m


@contextlib.contextmanager
def fallback_manifest(path: Path, cell: dict[str, Any], **extra: Any) -> Any:
    """If the role fails in a way it does not catch itself, still leave a manifest that marks the
    run failed or interrupted, so that the campaign index and the loader exclude it."""
    try:
        yield
    except BaseException as exc:
        if not path.exists():
            key = "interrupted" if isinstance(exc, (Interrupted, KeyboardInterrupt)) else "failed"
            rec = {"run_id": cell.get("run_id"), "cell": cell, "time_scale": scaled(cell),
                   key: f"runner error: {type(exc).__name__}: {exc}", **extra}  # fmt: skip
            write_text_atomic(path, json.dumps(rec, indent=1, default=str))
        raise


def keep_earlier_attempt(root: Path, run_id: str) -> Path:
    """Move ``root/run_id`` to ``root/attempts/<run_id>-attemptN`` (the next free N)."""
    folder = root / "attempts"
    folder.mkdir(parents=True, exist_ok=True)
    n = 1
    while (folder / f"{run_id}-attempt{n}").exists():
        n += 1
    dest = folder / f"{run_id}-attempt{n}"
    os.rename(root / run_id, dest)
    return dest


def prepare_run_folder(root: Path, run_id: str, rerun: bool, full_run: bool) -> str | None:
    """Make way for a new attempt of ``run_id`` under ``root``; returns why not, if it cannot.

    Without ``rerun`` an existing folder is refused. With it, a full run folder (one host, or a
    merged run) must be one the protocol excludes; a role's folder (two hosts) is always kept
    as an attempt, since the other role may be the one that failed (review C, finding 16)."""
    d = root / run_id
    if not d.exists():
        return None
    if not rerun:
        return (f"{d} exists (an earlier attempt of this run); --rerun keeps it under "
                f"{root / 'attempts'} and runs it again")  # fmt: skip
    if full_run:
        status, reason, _ = run_status(d)
        if reason is None and status == "complete":
            return (f"{run_id} is complete and kept by the exclusion rule; the protocol re-runs "
                    "only excluded runs (docs/PROTOCOL_GPU_PILOT.md section 6)")  # fmt: skip
    keep_earlier_attempt(root, run_id)
    return None


def role_attempts(root: Path, run_id: str) -> list[str]:
    folder = root / "attempts"
    if not folder.is_dir():
        return []
    return sorted(f"attempts/{p.name}" for p in folder.glob(f"{run_id}-attempt*") if p.is_dir())


DRY_CELL = {
    "run_id": "dry-run", "block": 0, "engine": "fake", "model": "small", "cell": "steady-u60",
    "split": "characterization", "seed": 1, "duration_s": 8, "source": "azure-2023-conv",
    "profile": "steady", "utilization": 0.6, "max_out": 32, "time_scale": 0.25,
}  # fmt: skip


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--plan", type=Path)
    ap.add_argument("--run-id")
    cap = ap.add_mutually_exclusive_group()
    cap.add_argument("--capacity-rps", type=float, default=None, help="measured capacity")
    cap.add_argument("--capacity-file", type=Path, help="capacity.json written by capacity.py")
    ap.add_argument("--role", choices=["both", "server", "client"], default=None)
    ap.add_argument("--url", help="the remote engine's completions URL (client role)")
    ap.add_argument("--t0", type=float, help="shared wall-clock load start (two hosts)")
    ap.add_argument("--port", type=int, default=None)
    ap.add_argument("--ready-timeout", type=float, default=900.0)
    ap.add_argument("--merge", action="store_true")
    ap.add_argument("--server-dir", type=Path)
    ap.add_argument("--client-dir", type=Path)
    ap.add_argument("--out-dir", type=Path, required=True)
    ap.add_argument("--no-index", action="store_true", help="do not refresh campaign.json")
    ap.add_argument("--dry-run", action="store_true", help="fake engine, 8 s, no GPU")
    ap.add_argument("--logprobs", action="store_true", help="read tokens per streamed event")
    ap.add_argument("--rerun", action="store_true",
                    help="keep an existing, excluded attempt under <out-dir>/attempts/ and run "
                         "again with the same seed (protocol section 6)")  # fmt: skip
    ap.add_argument("--allow-unverified-clock", action="store_true",
                    help="--merge: accept hosts whose clock error cannot be read (no chrony); "
                         "recorded in the manifest")  # fmt: skip
    a = ap.parse_args()
    signal.signal(signal.SIGTERM, _on_signal)
    signal.signal(signal.SIGINT, _on_signal)
    if a.dry_run:
        cell = dict(DRY_CELL)
        port = a.port or 18765
    else:
        if a.plan is None or a.run_id is None:
            ap.error("--plan and --run-id are required")
        plan = json.loads(a.plan.read_text())
        matches = [r for r in plan["runs"] if r["run_id"] == a.run_id]
        if len(matches) != 1:
            ap.error(f"run {a.run_id!r} is not in {a.plan}")
        cell = matches[0]
        port = a.port or (18765 if cell["engine"] == "fake" else 8000)
    profile_from_cell(cell)  # malformed treatments fail here, before anything starts
    schedule_for(cell)
    role = a.role or ("client" if a.url else "both")
    if a.capacity_file is not None:
        a.capacity_rps = float(json.loads(a.capacity_file.read_text())["capacity_rps"])
    if a.capacity_rps is None:
        # A planned rate is a share of the engine's measured capacity; a silent default would run
        # a different treatment than the plan says. Only the server role and the dry run need none.
        if a.dry_run:
            a.capacity_rps = 10.0
        elif a.merge or role != "server":
            ap.error("--capacity-rps or --capacity-file is required (measure it: capacity.py)")
    if a.capacity_rps is not None and not a.capacity_rps > 0:
        ap.error("the capacity must be positive")
    status: dict[str, str] = {}
    run_id = str(cell["run_id"])
    if a.merge:
        if not (a.server_dir and a.client_dir):
            ap.error("--merge needs --server-dir and --client-dir")
        why = prepare_run_folder(a.out_dir, run_id, a.rerun, full_run=True)
        if why:
            ap.error(why)
        man = merge(cell, a.server_dir / run_id, a.client_dir / run_id, a.out_dir / run_id,
                    a.capacity_rps, a.allow_unverified_clock, attempts_of(a.out_dir, run_id))  # fmt: skip
        status = {k: man[k] for k in ("interrupted", "failed") if man.get(k)}
    elif role == "both":
        if a.url:
            ap.error("--url means the engine runs elsewhere: use --role client")
        why = prepare_run_folder(a.out_dir, run_id, a.rerun, full_run=True)
        if why:
            ap.error(why)
        stale = stop_stale_groups(a.out_dir)
        out = a.out_dir / run_id
        out.mkdir(parents=True, exist_ok=False)
        with fallback_manifest(out / "manifest.json", cell):
            man = run_both(cell, out, a.capacity_rps, port, a.logprobs)
            man.update(attempts=attempts_of(a.out_dir, run_id), stale_groups_stopped=stale)
            write_text_atomic(out / "manifest.json", json.dumps(man, indent=1, default=str))
        status = {k: man[k] for k in ("interrupted", "failed") if man.get(k)}
    elif role == "server":
        if a.t0 is None:
            ap.error("--role server needs --t0")
        why = prepare_run_folder(a.out_dir, run_id, a.rerun, full_run=False)
        if why:
            ap.error(why)
        stale = stop_stale_groups(a.out_dir)
        out = a.out_dir / run_id
        out.mkdir(parents=True, exist_ok=False)
        with fallback_manifest(out / "manifest_server.json", cell, t0=a.t0):
            rec = run_server(cell, out, port, a.t0)
            rec.update(t0=a.t0, attempts=role_attempts(a.out_dir, run_id),
                       stale_groups_stopped=stale)  # fmt: skip
            write_text_atomic(out / "manifest_server.json", json.dumps(rec, indent=1, default=str))
        status = {k: rec[k] for k in ("interrupted", "failed") if rec.get(k)}
    else:
        if not a.url or a.t0 is None:
            ap.error("--role client needs --url and --t0")
        why = prepare_run_folder(a.out_dir, run_id, a.rerun, full_run=False)
        if why:
            ap.error(why)
        stale = stop_stale_groups(a.out_dir)
        out = a.out_dir / run_id
        out.mkdir(parents=True, exist_ok=False)
        model = engine_config(cell, port).served_model()
        with fallback_manifest(out / "manifest_client.json", cell, t0=a.t0):
            rec = run_client(cell, out, a.url, model, a.t0, a.capacity_rps, a.ready_timeout,
                             a.logprobs)  # fmt: skip
            rec.update(t0=a.t0, attempts=role_attempts(a.out_dir, run_id),
                       stale_groups_stopped=stale)  # fmt: skip
            write_text_atomic(out / "manifest_client.json", json.dumps(rec, indent=1, default=str))
        status = {k: rec[k] for k in ("interrupted", "failed") if rec.get(k)}
    if a.plan is not None and not a.no_index and (a.merge or role == "both"):
        write_index(a.plan, a.out_dir)
    if status:
        print(json.dumps({"run_id": cell["run_id"], **status}), file=sys.stderr)
        sys.exit(3 if "failed" in status else 130)


if __name__ == "__main__":
    main()
