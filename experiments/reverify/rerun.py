"""Re-run a registered analysis from raw data into a temporary folder and compare every output file
with the committed one (remediation, directive section 4: reproduction from raw data).

    python -m experiments.reverify.rerun campaign-b       # raw logs are committed (data/testbed)
    python -m experiments.reverify.rerun freeinference    # raw data: python -m scripts.data...
    python -m experiments.reverify.rerun burstgpt
    python -m experiments.reverify.rerun ghcp

This uses the repository's own pipeline (unlike ``experiments/reverify/campaign_b.py`` and
``production.py``, which recompute independently): it checks that the committed results are what
the current code produces from the raw data, file by file. Each file is reported as
``identical`` (same bytes), ``equal`` (same table or JSON content, different bytes), ``close``
(every float within a relative 1e-9, everything else equal: the last-bit differences of another
machine's BLAS or SIMD sums), or ``different`` (with the columns or keys that differ, and for
float columns how many cells and by how much). ``timing.json`` holds wall-clock time and
is skipped. Output: ``results/reverify/rerun_<name>.json`` (or ``--report PATH``), with the
software and machine it ran on and no wall-clock time; the temporary folder is deleted unless
``--keep`` is given. The command fails if any file is missing or ``different``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from experiments.data import REPO

RESULTS = REPO / "results"
SKIP = {"timing.json"}


RTOL = 1e-9  #: "close": every float within this relative tolerance, everything else equal


def _close_values(x: Any, y: Any) -> bool:
    if isinstance(x, dict) and isinstance(y, dict):
        return x.keys() == y.keys() and all(_close_values(x[k], y[k]) for k in x)
    if isinstance(x, list) and isinstance(y, list):
        return len(x) == len(y) and all(_close_values(a, b) for a, b in zip(x, y, strict=True))
    if isinstance(x, float) or isinstance(y, float):
        try:
            fx, fy = float(x), float(y)
        except (TypeError, ValueError):
            return False
        return (math.isnan(fx) and math.isnan(fy)) or math.isclose(
            fx, fy, rel_tol=RTOL, abs_tol=1e-12
        )
    return bool(x == y)


def _frame_diff(x: pd.DataFrame, y: pd.DataFrame) -> dict[str, Any]:
    """'equal', 'close' (floats within RTOL) or 'different', with the columns that differ."""
    if x.shape != y.shape or list(x.columns) != list(y.columns):
        return {"status": "different", "shape": [list(x.shape), list(y.shape)]}
    detail: dict[str, Any] = {}
    close = True
    for c in x.columns:
        a, b = x[c], y[c]
        if a.equals(b):
            continue
        if pd.api.types.is_float_dtype(a) and pd.api.types.is_float_dtype(b):
            av, bv = a.to_numpy(float), b.to_numpy(float)
            same = np.isclose(av, bv, rtol=RTOL, atol=1e-12, equal_nan=True)
            diff = np.abs(av - bv)[~(np.isnan(av) & np.isnan(bv))]
            detail[c] = {
                "cells": int((~same).sum()),
                "max_abs": float(np.nanmax(diff)) if diff.size else 0.0,
            }
            close &= bool(same.all())
        else:
            detail[c] = {"cells": int((a.astype(str) != b.astype(str)).sum())}
            close = False
    status = "equal" if not detail else "close" if close else "different"
    return {"status": status, "columns": detail} if detail else {"status": status}


def _compare_file(a: Path, b: Path) -> dict[str, Any]:
    if not b.exists():
        return {"status": "missing"}
    if hashlib.sha256(a.read_bytes()).digest() == hashlib.sha256(b.read_bytes()).digest():
        return {"status": "identical"}
    try:
        if a.suffix == ".csv":
            return _frame_diff(pd.read_csv(a), pd.read_csv(b))
        if a.suffix == ".parquet":
            return _frame_diff(pd.read_parquet(a), pd.read_parquet(b))
        if a.suffix == ".json":
            jx, jy = json.loads(a.read_text()), json.loads(b.read_text())
            if jx == jy:
                return {"status": "equal"}
            if _close_values(jx, jy):
                return {"status": "close"}
            keys = sorted(k for k in set(jx) | set(jy) if not _close_values(jx.get(k), jy.get(k)))
            return {"status": "different", "keys": keys[:10]}
        return {"status": "different"}
    except Exception as e:  # report, never hide, an unreadable file
        return {"status": "different", "error": repr(e)}


def environment() -> dict[str, Any]:
    """The software and machine a re-run used (floating-point results can depend on both)."""
    import platform
    from importlib import metadata

    pkgs = ("numpy", "pandas", "scipy", "scikit-learn", "pyarrow")
    versions = {}
    for p in pkgs:
        try:
            versions[p] = metadata.version(p)
        except metadata.PackageNotFoundError:
            versions[p] = None
    try:
        cfg = np.show_config(mode="dicts")
        blas = cfg["Build Dependencies"]["blas"]
        blas_s = f"{blas.get('name')} {blas.get('version')}"
    except Exception as e:  # informational only: record why it is unknown
        blas_s = f"unknown ({e!r})"
    return {
        "python": platform.python_version(),
        "packages": versions,
        "blas": blas_s,
        "machine": platform.machine(),
        "processor": _cpu_model(),
    }


def _cpu_model() -> str:
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    import platform

    return platform.processor() or "unknown"


def compare_tree(committed: Path, fresh: Path) -> dict[str, Any]:
    out = {}
    for f in sorted(committed.rglob("*")):
        if f.is_file() and f.name not in SKIP:
            rel = f.relative_to(committed)
            out[str(rel)] = _compare_file(f, fresh / rel)
    extra = sorted(
        str(f.relative_to(fresh))
        for f in fresh.rglob("*")
        if f.is_file() and f.name not in SKIP and not (committed / f.relative_to(fresh)).exists()
    )
    return {"files": out, "only_in_rerun": extra}


def rerun_campaign_b(tmp: Path) -> tuple[Path, Path]:
    import experiments.campaign_b as cb
    import experiments.run_eval as re_

    re_.RESULTS = tmp  # testbed() writes RESULTS / out
    cb.RESULTS = tmp  # analysis() and hb5() read and write RESULTS / "testbed-b"
    re_.testbed(out="testbed-b", root=cb.ROOT)
    cb.analysis(cb.ROOT)
    return RESULTS / "testbed-b", tmp / "testbed-b"


def rerun_production(dataset: str, tmp: Path) -> tuple[Path, Path]:
    import experiments.production.run as pr
    from experiments.production import analyze

    pr.OUT = tmp
    sys.argv = ["run", dataset, "--test"]
    pr.main()
    sys.argv = ["analyze", str(tmp / dataset / "test")]
    analyze.main()
    return RESULTS / "production" / dataset / "test", tmp / dataset / "test"


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("name", choices=["campaign-b", "freeinference", "burstgpt", "ghcp"])
    ap.add_argument("--keep", type=Path, default=None, help="keep the re-run outputs here")
    ap.add_argument("--report", type=Path, default=None,
                    help="write the comparison here instead of results/reverify/")  # fmt: skip
    a = ap.parse_args()
    tmp = Path(tempfile.mkdtemp(prefix=f"sit-rerun-{a.name}-"))
    t0 = time.time()
    try:
        if a.name == "campaign-b":
            committed, fresh = rerun_campaign_b(tmp)
        else:
            committed, fresh = rerun_production(a.name, tmp)
        res = compare_tree(committed, fresh)
        status = [v["status"] for v in res["files"].values()]
        res["summary"] = {s: status.count(s) for s in sorted(set(status))}
        # Across machines, floating-point sums may differ in the last bits (BLAS, SIMD):
        # "close" counts as reproduced; locally every file is expected to be identical.
        res["all_reproduced"] = all(s in ("identical", "equal", "close") for s in status)
        res["byte_identical"] = all(s == "identical" for s in status)
        res["environment"] = environment()
        out = a.report or RESULTS / "reverify" / f"rerun_{a.name}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(res, indent=1) + "\n")  # deterministic: no wall-clock time
        print(json.dumps({**{k: res[k] for k in ("summary", "all_reproduced", "byte_identical")},
                          "elapsed_s": round(time.time() - t0, 1)}))  # fmt: skip
        if a.keep:
            shutil.copytree(tmp, a.keep, dirs_exist_ok=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if not res["all_reproduced"]:
        bad = {
            k: v
            for k, v in res["files"].items()
            if v["status"] not in ("identical", "equal", "close")
        }
        print(json.dumps(bad, indent=1), file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
