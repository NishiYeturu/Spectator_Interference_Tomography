"""Re-run a registered analysis from raw data into a temporary folder and compare every output file
with the committed one (remediation, directive section 4: reproduction from raw data).

    python -m experiments.reverify.rerun campaign-b       # raw logs are committed (data/testbed)
    python -m experiments.reverify.rerun freeinference    # raw data: python -m scripts.data...
    python -m experiments.reverify.rerun burstgpt
    python -m experiments.reverify.rerun ghcp
    python -m experiments.reverify.rerun chutes           # needs the local extract (chutes.py extract)

This uses the repository's own pipeline (unlike ``experiments/reverify/campaign_b.py`` and
``production.py``, which recompute independently): it checks that the committed results are what
the current code produces from the raw data, file by file. Each file is reported as

- ``identical``: the same bytes;
- ``equal``: the same table or JSON content in different bytes;
- ``close``: every float within a relative 1e-9 and everything else equal (the last-bit
  differences of another machine's BLAS or SIMD sums);
- ``floats differ``: some floats differ by more than that, but no count, flag, label, string or
  missing value does (for example a library that parses the raw CSV times differently in the
  last bit, finding N42);
- ``different``: a non-float value, a missing value or the shape differs;
- ``missing``: the re-run did not write the file.

Every non-identical file lists the columns or keys that differ, with how many cells and by how
much. Then the manuscript's macros and tables are regenerated with the re-run's outputs in place
of the committed ones (``experiments/make_tables_v2.py``) and compared with ``paper/generated``:
``reported_numbers_reproduced`` says whether every reported number is the same.
``timing.json`` holds wall-clock time and is skipped. Output: ``results/reverify/rerun_<name>.json``
(or ``--report PATH``), with the software and machine it ran on and no wall-clock time; the
temporary folder is deleted unless ``--keep`` is given.

Exit status 0 when every file is identical, equal or close; with ``--accept-float-differences``,
also when floats differ but every decision, count and reported number is the same.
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
GENERATED = REPO / "paper" / "generated"
SKIP = {"timing.json"}
#: Post-hoc outputs written into the one-year trace's TEST folder by other scripts (not by the
#: registered run and analyses), which a re-run of the registered pipeline does not reproduce.
POST_HOC_FILES = {"crossing.json", "crossing_w60.json", "day_level_checks.json", "posthoc.json", "analyze.log",
                  "figure_episode.csv"}  # fmt: skip
RTOL = 1e-9  #: "close": every float within this relative tolerance, everything else equal
ATOL = 1e-12
REPRODUCED = ("identical", "equal", "close")
SAME_DECISIONS = (*REPRODUCED, "floats differ")
_RANK = {"equal": 0, "close": 1, "floats differ": 2, "different": 3}


def _value_kind(x: Any, y: Any) -> str:
    """'equal', 'close', 'floats differ' or 'different' for two decoded JSON values."""
    if isinstance(x, dict) and isinstance(y, dict):
        if x.keys() != y.keys():
            return "different"
        return max((_value_kind(x[k], y[k]) for k in x), key=_RANK.__getitem__, default="equal")
    if isinstance(x, list) and isinstance(y, list):
        if len(x) != len(y):
            return "different"
        kinds = (_value_kind(a, b) for a, b in zip(x, y, strict=True))
        return max(kinds, key=_RANK.__getitem__, default="equal")
    if isinstance(x, float) or isinstance(y, float):
        if isinstance(x, bool) or isinstance(y, bool) or not isinstance(x, (int, float)):
            return "different"
        if not isinstance(y, (int, float)):
            return "different"
        fx, fy = float(x), float(y)
        if math.isnan(fx) or math.isnan(fy):
            return "equal" if math.isnan(fx) and math.isnan(fy) else "different"
        if fx == fy:
            return "equal"
        if math.isinf(fx) or math.isinf(fy):
            return "different"
        return "close" if math.isclose(fx, fy, rel_tol=RTOL, abs_tol=ATOL) else "floats differ"
    return "equal" if x == y else "different"


def _close_values(x: Any, y: Any) -> bool:
    return _value_kind(x, y) in ("equal", "close")


def _frame_diff(x: pd.DataFrame, y: pd.DataFrame) -> dict[str, Any]:
    """Compare two tables column by column (see the module docstring for the statuses)."""
    if x.shape != y.shape or list(x.columns) != list(y.columns):
        return {"status": "different", "shape": [list(x.shape), list(y.shape)]}
    detail: dict[str, Any] = {}
    worst = "equal"
    for c in x.columns:
        a, b = x[c], y[c]
        if a.equals(b):
            continue
        if pd.api.types.is_float_dtype(a) and pd.api.types.is_float_dtype(b):
            av, bv = a.to_numpy(float), b.to_numpy(float)
            # a value turning missing or infinite (a tracker starting at the top) is not noise
            nan_changed = (np.isnan(av) != np.isnan(bv)) | (np.isinf(av) != np.isinf(bv))
            nan_changed |= np.isinf(av) & np.isinf(bv) & (np.sign(av) != np.sign(bv))
            both = np.isfinite(av) & np.isfinite(bv)
            same = av[both] == bv[both]
            close = np.isclose(av[both], bv[both], rtol=RTOL, atol=ATOL)
            with np.errstate(invalid="ignore"):
                diff = np.where(same, 0.0, np.abs(av[both] - bv[both]))
            denom = np.maximum(np.abs(av[both]), np.abs(bv[both]))
            with np.errstate(invalid="ignore", divide="ignore"):
                rel = np.where(same, 0.0, diff / denom)
            detail[c] = {
                "cells": int((~same).sum()),
                "beyond_tolerance": int((~close).sum()),
                "max_abs": float(np.nanmax(diff)) if diff.size else 0.0,
                "max_rel": float(np.nanmax(rel)) if rel.size else 0.0,
            }
            if nan_changed.any():
                detail[c]["missing_changed"] = int(nan_changed.sum())
                kind = "different"
            else:
                kind = "close" if close.all() else "floats differ"
        else:
            detail[c] = {"cells": int((a.astype(str) != b.astype(str)).sum())}
            kind = "different"
        worst = max(worst, kind, key=_RANK.__getitem__)
    return {"status": worst, "columns": detail} if detail else {"status": worst}


def _json_diff(a: Path, b: Path) -> dict[str, Any]:
    jx, jy = json.loads(a.read_text()), json.loads(b.read_text())
    kind = _value_kind(jx, jy)
    out: dict[str, Any] = {"status": kind}
    if kind != "equal" and isinstance(jx, dict) and isinstance(jy, dict):
        keys = {k: _value_kind(jx.get(k), jy.get(k)) for k in sorted(set(jx) | set(jy))}
        out["keys"] = {k: v for k, v in keys.items() if v != "equal"}
    return out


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
            return _json_diff(a, b)
        return {"status": "different"}
    except Exception as e:  # report, never hide, an unreadable file
        return {"status": "different", "error": repr(e)}


def compare_tree(committed: Path, fresh: Path) -> dict[str, Any]:
    out = {}
    for f in sorted(committed.rglob("*")):
        if f.is_file() and f.name not in SKIP and f.name not in POST_HOC_FILES:
            rel = f.relative_to(committed)
            out[str(rel)] = _compare_file(f, fresh / rel)
    extra = sorted(
        str(f.relative_to(fresh))
        for f in fresh.rglob("*")
        if f.is_file() and f.name not in SKIP and not (committed / f.relative_to(fresh)).exists()
    )
    return {"files": out, "only_in_rerun": extra}


def environment() -> dict[str, Any]:
    """The software and machine a re-run used (floating-point results can depend on both)."""
    import platform
    from importlib import metadata

    versions: dict[str, str | None] = {}
    for p in ("numpy", "pandas", "scipy", "scikit-learn", "pyarrow"):
        try:
            versions[p] = metadata.version(p)
        except metadata.PackageNotFoundError:
            versions[p] = None
    try:
        blas = np.show_config(mode="dicts")["Build Dependencies"]["blas"]
        blas_s = f"{blas.get('name')} {blas.get('version')}"
    except Exception as e:  # informational only: record why it is unknown
        blas_s = f"unknown ({e!r})"
    return {"python": platform.python_version(), "packages": versions, "blas": blas_s,
            "machine": platform.machine(), "processor": _cpu_model()}  # fmt: skip


def _cpu_model() -> str:
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    import platform

    return platform.processor() or "unknown"


# --- the reported numbers ----------------------------------------------------------------------


def _overlay(src: Path, dst: Path, rel: Path, replacement: Path) -> None:
    """Make ``dst`` a tree of symbolic links to ``src``, except that ``dst / rel`` links to
    ``replacement`` (only the folders on the way to ``rel`` are real)."""
    dst.mkdir(parents=True, exist_ok=True)
    head, rest = rel.parts[0], Path(*rel.parts[1:]) if len(rel.parts) > 1 else None
    for child in src.iterdir():
        if child.name != head:
            (dst / child.name).symlink_to(child)
    if rest is None:
        (dst / head).symlink_to(replacement)
    else:
        _overlay(src / head, dst / head, rest, replacement)


def compare_reported(rel: Path, fresh: Path) -> dict[str, Any]:
    """Regenerate every macro and table of the manuscript with ``fresh`` in place of
    ``results / rel`` and compare them with the committed ``paper/generated``."""
    import experiments.make_tables_v2 as mt

    saved = (mt.RES, mt.GEN, mt.PROD, mt.REM, dict(mt.macros))
    with tempfile.TemporaryDirectory(prefix="sit-reported-") as d:
        res, gen = Path(d) / "results", Path(d) / "generated"
        _overlay(RESULTS, res, rel, fresh)
        gen.mkdir()
        mt.RES, mt.GEN, mt.PROD, mt.REM = res, gen, res / "production", res / "remediation"
        mt.macros.clear()
        try:
            mt.main()
        finally:
            mt.RES, mt.GEN, mt.PROD, mt.REM = saved[:4]
            mt.macros.clear()
            mt.macros.update(saved[4])
        new = {p.name: p.read_text() for p in gen.glob("*.tex")}
    old = {p.name: p.read_text() for p in GENERATED.glob("*.tex") if p.name in new}

    def macro_values(text: str) -> dict[str, str]:
        out = {}
        for line in text.splitlines():
            if line.startswith("\\newcommand{\\"):
                name, _, value = line[len("\\newcommand{\\") :].partition("}{")
                out[name] = value[:-1]
        return out

    mo, mn = (
        macro_values(old.get("numbers_v2.tex", "")),
        macro_values(new.get("numbers_v2.tex", "")),
    )
    macros = {
        k: [mo.get(k), mn.get(k)] for k in sorted(set(mo) | set(mn)) if mo.get(k) != mn.get(k)
    }
    tables = sorted(k for k in new if k != "numbers_v2.tex" and old.get(k) != new[k])
    return {"macros_compared": len(set(mo) | set(mn)), "tables_compared": len(new) - 1,
            "macros_differing": macros, "tables_differing": tables,
            "reported_numbers_reproduced": not macros and not tables}  # fmt: skip


# --- the re-runs -------------------------------------------------------------------------------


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
    committed = RESULTS / "production" / dataset / "test"
    if dataset == "chutes":  # its registered analyses include the day-level analysis (HP4-3)
        from experiments.production import day_level

        sys.argv = ["day_level", str(tmp / dataset / "test")]
        day_level.main()
        # Post-hoc outputs kept in the same folder feed other macros; they are not part of the
        # registered pipeline, so the committed ones are carried over (and not compared).
        for name in POST_HOC_FILES:
            if (committed / name).exists() and not (tmp / dataset / "test" / name).exists():
                shutil.copy2(committed / name, tmp / dataset / "test" / name)
    return committed, tmp / dataset / "test"


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("name", choices=["campaign-b", "freeinference", "burstgpt", "ghcp", "chutes"])
    ap.add_argument("--keep", type=Path, default=None, help="keep the re-run outputs here")
    ap.add_argument("--report", type=Path, default=None,
                    help="write the comparison here instead of results/reverify/")  # fmt: skip
    ap.add_argument("--accept-float-differences", action="store_true",
                    help="succeed when only floats differ and every reported number is the same")  # fmt: skip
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
        res["all_reproduced"] = all(s in REPRODUCED for s in status)
        res["byte_identical"] = all(s == "identical" for s in status)
        res["decisions_reproduced"] = all(s in SAME_DECISIONS for s in status)
        res["reported"] = compare_reported(committed.relative_to(RESULTS), fresh)
        res["environment"] = environment()
        out = a.report or RESULTS / "reverify" / f"rerun_{a.name}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(res, indent=1) + "\n")  # deterministic: no wall-clock time
        keys = ("summary", "all_reproduced", "byte_identical", "decisions_reproduced")
        print(json.dumps({**{k: res[k] for k in keys},
                          "reported_numbers_reproduced": res["reported"]["reported_numbers_reproduced"],
                          "elapsed_s": round(time.time() - t0, 1)}))  # fmt: skip
        if a.keep:
            shutil.copytree(tmp, a.keep, dirs_exist_ok=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    ok = res["all_reproduced"] or (
        a.accept_float_differences
        and res["decisions_reproduced"]
        and res["reported"]["reported_numbers_reproduced"]
    )
    if not res["all_reproduced"]:
        bad = {k: v for k, v in res["files"].items() if v["status"] not in REPRODUCED}
        print(json.dumps({"files": bad, "reported": res["reported"]}, indent=1), file=sys.stderr)
    if not ok:
        sys.exit(1)


if __name__ == "__main__":
    main()
