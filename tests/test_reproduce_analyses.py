"""The committed analysis outputs are what the current code computes from the committed per-run
results (remediation, directive section 4: regeneration from committed derived results).

Each test copies a committed results folder, deletes its analysis outputs, re-runs the analysis on
the copy and requires every output to be byte-identical to the committed one. CI runs these on
GitHub's machines (``make test-slow``), so they also check regeneration on a different machine.
The raw production traces are not in the repository; their reproduction from raw data is
``python -m experiments.reverify.rerun <dataset>`` (``results/reverify/``).
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
OUTPUTS = ("paired.csv", "equivalence.json", "robustness.json", "calibration.csv", "auroc.csv")


@pytest.mark.slow
@pytest.mark.parametrize("dataset", ["freeinference", "burstgpt", "ghcp"])
def test_production_analysis_regenerates_byte_identically(dataset: str, tmp_path: Path) -> None:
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
    for f in outputs:
        if (src / f).exists():
            assert (work / f).read_bytes() == (src / f).read_bytes(), f


@pytest.mark.slow
def test_campaign_b_reproduces_from_its_raw_logs() -> None:
    """Campaign B's raw request logs are committed: re-run the registered evaluation and analysis
    from them, and recompute the primary analysis independently (experiments/reverify/)."""
    r = subprocess.run([sys.executable, "-m", "experiments.reverify.rerun", "campaign-b"],
                       cwd=REPO, capture_output=True, text=True, timeout=900)  # fmt: skip
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    r = subprocess.run([sys.executable, "-m", "experiments.reverify.campaign_b", "--check"],
                       cwd=REPO, capture_output=True, text=True, timeout=900)  # fmt: skip
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
