"""The testbed's request builder: exact mean rate per run, trace burstiness preserved."""

import importlib.util
import sys
from pathlib import Path

import numpy as np
import pytest

_PATH = Path(__file__).resolve().parents[1] / "scripts" / "cpu_testbed" / "workload.py"
_spec = importlib.util.spec_from_file_location("sit_testbed_workload", _PATH)
assert _spec is not None and _spec.loader is not None
workload = importlib.util.module_from_spec(_spec)
sys.modules["sit_testbed_workload"] = workload
_spec.loader.exec_module(workload)


@pytest.mark.parametrize("seed", [1, 7, 16, 101])
def test_every_run_has_exactly_the_target_rate(seed: int) -> None:
    reqs = workload.build_requests("conv", 1200.0, 2.5, seed, length_scale=32)
    t = np.array([r.t_offset for r in reqs])
    assert len(reqs) == 3000
    assert t[0] == 0.0 and t[-1] < 1200.0
    assert np.all(np.diff(t) >= 0)
    assert [r.rid for r in reqs] == list(range(3000))


def test_deterministic_and_seed_dependent() -> None:
    a = workload.build_requests("conv", 300.0, 2.0, 3)
    b = workload.build_requests("conv", 300.0, 2.0, 3)
    c = workload.build_requests("conv", 300.0, 2.0, 4)
    assert a == b
    assert a != c


def test_relative_timing_is_the_trace_segment() -> None:
    t_trace, _, _ = workload._read_trace(workload.TRACES["conv"])
    reqs = workload.build_requests("conv", 600.0, 2.5, 5)
    t = np.array([r.t_offset for r in reqs])
    gaps = np.diff(t)
    # Uniform rescaling: inter-arrival gaps are proportional to some contiguous run of trace gaps.
    tg = np.diff(t_trace)
    ratio = gaps[gaps > 0][:50] / gaps[gaps > 0][0]
    found = False
    for i in range(len(tg) - len(gaps)):
        seg = tg[i : i + len(gaps)]
        if np.allclose(seg[seg > 0][:50] / seg[seg > 0][0], ratio, rtol=1e-6):
            found = True
            break
    assert found


def test_wraps_around_the_trace_end() -> None:
    t_trace, _, _ = workload._read_trace(workload.TRACES["conv"])
    n = len(t_trace) + 500
    reqs = workload.build_requests("conv", float(n), 1.0, 11)
    t = np.array([r.t_offset for r in reqs])
    assert len(reqs) == n
    assert np.all(np.diff(t) >= 0)


def test_rejects_bad_arguments() -> None:
    with pytest.raises(ValueError):
        workload.build_requests("conv", 0.0, 2.5, 1)
