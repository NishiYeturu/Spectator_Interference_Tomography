"""The committed analysis outputs are what the current code computes from the committed per-run
results (remediation, directive section 4: regeneration from committed derived results).

Each test copies a committed results folder, deletes its analysis outputs, re-runs the analysis on
the copy and compares every output with the committed one (``experiments.reverify.rerun``): every
non-float value must be equal and every float within a relative 1e-9. Byte identity is required
only where it is attainable, on the machine and environment that produced the committed files
(``SIT_REQUIRE_BYTE_IDENTICAL=1``, set by ``scripts/verify_all.py``). On another machine the last
bits of floating-point sums can differ (BLAS kernels, SIMD width, library versions); CI runs these
tests on GitHub's machines (``make test-slow``) and reports every file that is not byte-identical
as a warning, with the columns and the largest difference, instead of hiding it.

The raw production traces are not in the repository; their reproduction from raw data is
``python -m experiments.reverify.rerun <dataset>`` (``results/reverify/``).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import warnings
from pathlib import Path

import pytest

from experiments.reverify.rerun import RTOL, _compare_file

REPO = Path(__file__).resolve().parents[1]
OUTPUTS = ("paired.csv", "equivalence.json", "robustness.json", "calibration.csv", "auroc.csv")
STRICT = os.environ.get("SIT_REQUIRE_BYTE_IDENTICAL") == "1"
REPRODUCED = ("identical", "equal", "close")


def check_reproduced(report: dict[str, dict[str, object]]) -> None:
    """Fail on any file that is missing or differs beyond floating-point noise; under STRICT, on
    any file that is not byte-identical; otherwise warn about each one that is not."""
    bad = {f: r for f, r in report.items() if r["status"] not in REPRODUCED}
    assert not bad, json.dumps(bad, indent=1)
    near = {f: r for f, r in report.items() if r["status"] != "identical"}
    if STRICT:
        assert not near, "not byte-identical: " + json.dumps(near, indent=1)
    elif near:
        warnings.warn(
            f"reproduced within rtol {RTOL} but not byte-identical: {json.dumps(near)}",
            stacklevel=2,
        )


@pytest.mark.slow
@pytest.mark.parametrize("dataset", ["freeinference", "burstgpt", "ghcp"])
def test_production_analysis_regenerates(dataset: str, tmp_path: Path) -> None:
    src = REPO / "results" / "production" / dataset / "test"
    work = tmp_path / "test"
    shutil.copytree(src, work)
    outputs = [*OUTPUTS, "gbt_seeds.csv"]
    for f in outputs:
        (work / f).unlink(missing_ok=True)
    r = subprocess.run(
        [sys.executable, "-m", "experiments.production.analyze", str(work)],
        cwd=REPO, capture_output=True, text=True, timeout=900,
    )  # fmt: skip
    assert r.returncode == 0, r.stderr[-2000:]
    report = {f: _compare_file(src / f, work / f) for f in outputs if (src / f).exists()}
    assert len(report) >= len(OUTPUTS), sorted(report)
    print(json.dumps({"dataset": dataset, "files": report}))
    check_reproduced(report)


@pytest.mark.slow
def test_campaign_b_reproduces_from_its_raw_logs(tmp_path: Path) -> None:
    """Campaign B's raw request logs are committed: re-run the registered evaluation and analysis
    from them, and recompute the primary analysis independently (experiments/reverify/)."""
    r = subprocess.run(
        [sys.executable, "-m", "experiments.reverify.rerun", "campaign-b",
         "--report", str(tmp_path / "rerun.json")],
        cwd=REPO, capture_output=True, text=True, timeout=900,
    )  # fmt: skip
    print(r.stdout[-4000:], r.stderr[-4000:])
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    check_reproduced(json.loads((tmp_path / "rerun.json").read_text())["files"])
    r = subprocess.run([sys.executable, "-m", "experiments.reverify.campaign_b", "--check"],
                       cwd=REPO, capture_output=True, text=True, timeout=900)  # fmt: skip
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
