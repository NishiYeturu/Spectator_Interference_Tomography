"""Every experiment, table and figure from the raw data (``make reproduce-all``).

    python -m experiments.reproduce_all              # everything whose inputs are present
    python -m experiments.reproduce_all --check      # rerun, then compare with MANIFEST.sha256
    python -m experiments.reproduce_all --only tables,figures

Steps, in order: theory, synthetic, testbed (primary analysis and the pre-registered SLO
sensitivity at q = 0.8 and 0.95), RCAEval, harness sensitivity, the testbed TEST runs at the
harness-free SLO (post hoc, deviation D7), event study, forecaster weights, overhead
(``--overhead``; timings depend on the machine), tables, figures. A step is
skipped, with a message, when its input data are absent (for example RCAEval before
``make data``).

``results/MANIFEST.sha256`` records a SHA-256 for every deterministic output (CSV, JSON and
generated LaTeX; not figures, Parquet, timings). ``--check`` reruns the pipeline and compares:
on the same software environment every hash must match. Across machines, linear-algebra libraries
may change the last digits of fitted coefficients, which can move a borderline alarm; compare the
summary tables in that case.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import subprocess
import sys
import time
from pathlib import Path

from experiments.data import REPO, TESTBED_DIR

RESULTS = REPO / "results"
MANIFEST = RESULTS / "MANIFEST.sha256"
GEN = REPO / "paper" / "generated"
SKIP_HASH = ("overhead/", "timing.json")


def _rcaeval_dir() -> Path:
    return Path(os.environ.get("SIT_RCAEVAL_DIR", str(REPO / "data" / "external" / "rcaeval")))


STEPS: list[tuple[str, list[str], str]] = [
    ("theory", ["-m", "experiments.theory"], ""),
    ("synthetic", ["-m", "experiments.run_synthetic"], ""),
    ("testbed", ["-m", "experiments.run_eval", "testbed"], "testbed"),
    (
        "slo80",
        ["-m", "experiments.run_eval", "testbed", "--slo-q", "0.8", "--primary-alpha-only"],
        "testbed",
    ),
    (
        "slo95",
        ["-m", "experiments.run_eval", "testbed", "--slo-q", "0.95", "--primary-alpha-only"],
        "testbed",
    ),
    ("rcaeval", ["-m", "experiments.run_eval", "rcaeval"], "rcaeval"),
    ("harness", ["-m", "experiments.harness_sensitivity"], "harness"),
    (
        "harnessfree",
        ["-m", "experiments.run_eval", "testbed", "--slo-harness-free", "--primary-alpha-only"],
        "harnessfree",
    ),
    ("event", ["-m", "experiments.event_study"], ""),
    ("weights", ["-m", "experiments.forecast_weights"], ""),
    ("overhead", ["-m", "experiments.overhead"], "testbed"),
    ("tables", ["-m", "experiments.make_tables"], ""),
    ("figures", ["-m", "experiments.make_figures"], ""),
]


def _available(need: str) -> bool:
    if need == "testbed":
        return (TESTBED_DIR / "campaign.json").exists()
    if need == "rcaeval":
        return (_rcaeval_dir() / "cases.parquet").exists()
    if need == "harness":
        return (TESTBED_DIR / "harness_activity.log").exists() and (
            RESULTS / "testbed" / "windows.parquet"
        ).exists()
    if need == "harnessfree":
        return (TESTBED_DIR / "campaign.json").exists() and (
            RESULTS / "testbed" / "harness_train.csv"
        ).exists()
    return True


def hashes() -> dict[str, str]:
    out = {}
    files = [*RESULTS.rglob("*.csv"), *RESULTS.rglob("*.json"), *GEN.glob("*.tex")]
    for p in sorted(files):
        rel = p.relative_to(REPO).as_posix()
        if any(s in rel for s in SKIP_HASH):
            continue
        out[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--only", default="", help="comma-separated step names")
    ap.add_argument("--overhead", action="store_true", help="also time the detectors (H5)")
    ap.add_argument("--check", action="store_true", help="compare outputs with the manifest")
    a = ap.parse_args()
    only = {s for s in a.only.split(",") if s}
    for name, args, need in STEPS:
        if only and name not in only:
            continue
        if name == "overhead" and not (a.overhead or "overhead" in only):
            continue
        if not _available(need):
            print(f"[skip] {name}: input data not found")
            continue
        t0 = time.time()
        print(f"[run ] {name}: python {' '.join(args)}", flush=True)
        subprocess.run([sys.executable, *args], cwd=REPO, check=True)
        print(f"[done] {name} in {time.time() - t0:.0f}s", flush=True)
    now = hashes()
    if a.check:
        if not MANIFEST.exists():
            sys.exit("no manifest to check against")
        ref = dict(line.split("  ", 1)[::-1] for line in MANIFEST.read_text().splitlines())
        diff = sorted(k for k in ref if k in now and ref[k] != now[k])
        missing = sorted(k for k in ref if k not in now)
        for k in diff:
            print(f"[diff] {k}")
        for k in missing:
            print(f"[miss] {k}")
        if diff or missing:
            sys.exit(f"{len(diff)} outputs differ, {len(missing)} missing")
        print(f"all {len(ref)} manifest entries reproduced exactly")
    elif not only:
        MANIFEST.write_text("".join(f"{h}  {k}\n" for k, h in sorted(now.items())))
        print(f"wrote {MANIFEST.relative_to(REPO)} ({len(now)} files)")


if __name__ == "__main__":
    main()
