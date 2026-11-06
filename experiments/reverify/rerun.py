"""Re-run a registered analysis from raw data into a temporary folder and compare every output file
with the committed one (remediation, directive section 4: reproduction from raw data).

    python -m experiments.reverify.rerun campaign-b       # raw logs are committed (data/testbed)
    python -m experiments.reverify.rerun freeinference    # raw data: python -m scripts.data...
    python -m experiments.reverify.rerun burstgpt
    python -m experiments.reverify.rerun ghcp

This uses the repository's own pipeline (unlike ``experiments/reverify/campaign_b.py`` and
``production.py``, which recompute independently): it checks that the committed results are what
the current code produces from the raw data, file by file. Each file is reported as
``identical`` (same bytes), ``equal`` (same table or JSON content, different bytes), or
``different`` (with the first differing columns or keys). ``timing.json`` holds wall-clock time and
is skipped. Output: ``results/reverify/rerun_<name>.json`` (no wall-clock time in it); the temporary folder is deleted unless
``--keep`` is given.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import pandas as pd

from experiments.data import REPO

RESULTS = REPO / "results"
SKIP = {"timing.json"}


def _compare_file(a: Path, b: Path) -> dict[str, Any]:
    if not b.exists():
        return {"status": "missing"}
    if hashlib.sha256(a.read_bytes()).digest() == hashlib.sha256(b.read_bytes()).digest():
        return {"status": "identical"}
    try:
        if a.suffix == ".csv":
            x, y = pd.read_csv(a), pd.read_csv(b)
        elif a.suffix == ".parquet":
            x, y = pd.read_parquet(a), pd.read_parquet(b)
        elif a.suffix == ".json":
            jx, jy = json.loads(a.read_text()), json.loads(b.read_text())
            if jx == jy:
                return {"status": "equal"}
            keys = sorted(k for k in set(jx) | set(jy) if jx.get(k) != jy.get(k))
            return {"status": "different", "keys": keys[:10]}
        else:
            return {"status": "different"}
    except Exception as e:  # report, never hide, an unreadable file
        return {"status": "different", "error": repr(e)}
    if x.equals(y):
        return {"status": "equal"}
    cols = [c for c in x.columns if c not in y.columns or not x[c].equals(y.get(c))]
    return {"status": "different", "shape": [list(x.shape), list(y.shape)], "columns": cols[:10]}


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
        res["all_reproduced"] = all(s in ("identical", "equal") for s in status)
        out = RESULTS / "reverify" / f"rerun_{a.name}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(res, indent=1) + "\n")  # deterministic: no wall-clock time
        print(json.dumps({**{k: res[k] for k in ("summary", "all_reproduced")},
                          "elapsed_s": round(time.time() - t0, 1)}))  # fmt: skip
        if a.keep:
            shutil.copytree(tmp, a.keep, dirs_exist_ok=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if not res["all_reproduced"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
