"""The committed analysis outputs are what the current code computes from the committed per-run
results, and Campaign B's committed results are what the registered pipeline computes from its
committed raw logs (remediation, directive section 4).

How exact the reproduction must be is set by ``SIT_REPRODUCTION_LEVEL``:

- ``bytes``: every file byte-identical (attainable on the machine and in the software environment
  that produced the committed files, ``requirements-authoring.txt``; ``scripts/verify_all.py``);
- ``close``: every non-float value equal and every float within a relative 1e-9 (another machine
  with the same library versions: its BLAS kernels and SIMD width change last bits; CI runs this
  in the authoring environment);
- ``decisions`` (the default): every decision, count, label and reported number equal, while
  per-window floats may differ (other library versions; CI runs this with the newest ones, where
  pandas 3.1 parses some raw CSV times one unit in the last place differently, finding N42).

Every file that is not byte-identical is reported as a warning, with the columns and the largest
difference, instead of being hidden. The raw production traces are not in the repository; their
reproduction from raw data is ``python -m experiments.reverify.rerun <dataset>``
(``results/reverify/``).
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

from experiments.reverify.rerun import RTOL, SAME_DECISIONS, _compare_file

REPO = Path(__file__).resolve().parents[1]
OUTPUTS = ("paired.csv", "equivalence.json", "robustness.json", "calibration.csv", "auroc.csv")
LEVEL = os.environ.get("SIT_REPRODUCTION_LEVEL", "decisions")
assert LEVEL in ("bytes", "close", "decisions"), LEVEL
REPRODUCED = ("identical", "equal", "close")


def check_reproduced(report: dict[str, dict[str, object]], allowed: tuple[str, ...]) -> None:
    """Fail on any file whose status is not ``allowed``; warn about every one not identical."""
    bad = {f: r for f, r in report.items() if r["status"] not in allowed}
    assert not bad, f"level {LEVEL}: " + json.dumps(bad, indent=1)
    near = {f: r for f, r in report.items() if r["status"] != "identical"}
    if near:
        warnings.warn(f"not byte-identical (rtol {RTOL}): {json.dumps(near)}", stacklevel=2)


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
    # These files hold the reported statistics: at most floating-point noise at any level.
    check_reproduced(report, ("identical",) if LEVEL == "bytes" else REPRODUCED)


@pytest.mark.slow
def test_campaign_b_reproduces_from_its_raw_logs(tmp_path: Path) -> None:
    """Campaign B's raw request logs are committed: re-run the registered evaluation and analysis
    from them, regenerate every macro and table of the manuscript from the re-run, and recompute
    the primary analysis independently (experiments/reverify/).

    Every decision, count and reported number must reproduce at every level; see the module
    docstring for what each level allows of the per-window floats."""
    report = tmp_path / "rerun.json"
    cmd = [
        sys.executable,
        "-m",
        "experiments.reverify.rerun",
        "campaign-b",
        "--report",
        str(report),
    ]
    if LEVEL == "decisions":
        cmd.append("--accept-float-differences")
    r = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, timeout=1800)
    print(r.stdout[-4000:], r.stderr[-4000:])
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    res = json.loads(report.read_text())
    assert res["decisions_reproduced"], json.dumps(res["files"], indent=1)
    assert res["reported"]["reported_numbers_reproduced"], json.dumps(res["reported"], indent=1)
    allowed = {"bytes": ("identical",), "close": REPRODUCED, "decisions": SAME_DECISIONS}[LEVEL]
    check_reproduced(res["files"], allowed)
    r = subprocess.run([sys.executable, "-m", "experiments.reverify.campaign_b", "--check"],
                       cwd=REPO, capture_output=True, text=True, timeout=900)  # fmt: skip
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
