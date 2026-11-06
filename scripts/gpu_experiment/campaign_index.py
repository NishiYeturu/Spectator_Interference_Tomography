"""The GPU campaign's index: which planned runs exist, their splits, treatments and status.

    python scripts/gpu_experiment/campaign_index.py --plan gpu-plan.json --campaign data/testbed/gpu-campaign

``experiments/data.py:load_campaign`` reads ``campaign.json`` in the folder it is given. This writes

- ``<campaign>/campaign.json``: every planned run in planned (execution) order, with its block,
  cell, split, workload and treatment, execution status, manifest path and exclusion decision;
- ``<campaign>/blocks/<engine>-<model>/campaign.json``: the detection runs of one block, for the
  registered analysis (``SIT_TESTBED_DIR=<campaign>/blocks/<block>``). Engines and models are never
  pooled under one SLO, so the analysis runs once per block.

Exclusion decisions use only the manifest and the request statuses, never a latency, so the index
can be refreshed during a campaign without reading held-out outcomes. The rule is the loader's
(``exclusion.py``, shared with ``experiments/data.py``): an interrupted or failed run, an early
server exit, an unrealized treatment, a missing ``requests.csv``, or more than 5% non-timeout
errors. Earlier attempts of a re-run (``run_cell.py --rerun``, kept under ``<campaign>/attempts/``)
are listed with each run. ``run_cell.py`` refreshes the index after every run. Manifests and the
index are written atomically (a temporary file, fsync, rename), and an unreadable manifest makes
its run "incomplete" instead of stopping every later refresh (review C, finding 15).
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import hashlib
import json
import os
import re
import tempfile
import time
from pathlib import Path
from typing import Any

try:  # imported as part of the scripts.gpu_experiment package
    from .exclusion import MAX_ERROR_SHARE as MAX_ERROR_SHARE
    from .exclusion import error_exclusion, is_error, manifest_exclusion
except ImportError:  # run as a script, or imported from this folder (run_cell.py, dry_run.py)
    from exclusion import MAX_ERROR_SHARE as MAX_ERROR_SHARE  # type: ignore[no-redef]
    from exclusion import error_exclusion, is_error, manifest_exclusion  # type: ignore[no-redef]
TREATMENT_KEYS = (
    "source", "profile", "utilization", "amplitude", "period_s", "steps_s", "prompt_scale",
    "output_scale", "max_in", "max_out", "max_num_seqs", "mem_fraction_scale", "interference",
    "time_scale",
)  # fmt: skip


def block_name(run: dict[str, Any]) -> str:
    return f"{run['engine']}-{run['model']}"


def write_text_atomic(path: Path, text: str) -> None:
    """Replace ``path`` with ``text`` so that a reader sees the old file or the new one, never a
    file cut short by a crash or a full disk: a temporary file beside it, fsync, rename, then
    fsync of the folder."""
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise
    with contextlib.suppress(OSError):  # not every platform can fsync a folder
        dfd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)


def read_manifest(path: Path) -> tuple[dict[str, Any] | None, str | None]:
    """(manifest, None), or (None, why it cannot be read)."""
    try:
        man = json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        return None, f"{type(exc).__name__}: {exc}"
    if not isinstance(man, dict):
        return None, "not a JSON object"
    return man, None


def run_status(run_dir: Path) -> tuple[str, str | None, dict[str, Any] | None]:
    """(status, exclusion reason, manifest) from the run's manifest and request statuses only."""
    mpath = run_dir / "manifest.json"
    if not mpath.exists():
        if run_dir.exists():  # started, then stopped before it could write a manifest
            return ("incomplete", "run folder without a manifest", None)
        return ("planned", None, None)
    man, why = read_manifest(mpath)
    if man is None:  # a write cut short: the run is re-run like any other incomplete run
        return ("incomplete", f"unreadable manifest ({why})", None)
    hit = manifest_exclusion(man)
    if hit is not None:
        return (hit[0], hit[1], man)
    req = run_dir / "requests.csv"
    if not req.exists():
        return ("failed", "no requests.csv", man)
    with open(req, newline="") as fh:
        rows = [(r.get("status", ""), r.get("t_first", "")) for r in csv.DictReader(fh)]
    errors = sum(is_error(status, t_first) for status, t_first in rows)
    return ("complete", error_exclusion(errors, len(rows)), man)


def attempts_of(campaign: Path, run_id: str) -> list[dict[str, Any]]:
    """Earlier attempts of a run that was re-run (``run_cell.py --rerun``), oldest first."""
    folder = campaign / "attempts"
    if not folder.is_dir():
        return []
    pat = re.compile(rf"^{re.escape(run_id)}-attempt(\d+)$")
    found = sorted((int(m.group(1)), p) for p in folder.iterdir()
                   if p.is_dir() and (m := pat.match(p.name)))  # fmt: skip
    out = []
    for n, p in found:
        status, reason, _ = run_status(p)
        out.append({"attempt": n, "path": f"attempts/{p.name}", "status": status,
                    "excluded": reason})  # fmt: skip
    return out


def build_index(plan: dict[str, Any], plan_path: Path, campaign: Path) -> dict[str, Any]:
    runs = []
    for order, r in enumerate(plan["runs"]):
        status, reason, man = run_status(campaign / r["run_id"])
        runs.append(
            {
                "run_id": r["run_id"],
                "order": order,
                "split": r["split"],
                "block": block_name(r),
                "engine": r["engine"],
                "model": r["model"],
                "cell": r["cell"],
                "seed": r["seed"],
                "duration_s": r["duration_s"],
                "treatment": {k: r[k] for k in TREATMENT_KEYS if k in r},
                "status": status,
                "excluded": reason,
                "path": r["run_id"],
                "manifest": f"{r['run_id']}/manifest.json" if man is not None else None,
                "t_load_start": man.get("t_load_start") if man else None,
                "executed_on_gpu": man.get("executed_on_gpu") if man else None,
                "lifecycle": (man or {}).get("lifecycle", {}).get("mode"),
                "warnings": list((man or {}).get("warnings") or []),
                "attempts": attempts_of(campaign, r["run_id"]),
            }
        )
    return {
        "schema": 1,
        "status": plan.get("status", ""),
        "plan": plan_path.name,
        "plan_sha256": hashlib.sha256(plan_path.read_bytes()).hexdigest(),
        "generated_at": time.time(),
        "runs": runs,
    }


def write_index(plan_path: Path, campaign: Path) -> dict[str, Any]:
    plan = json.loads(plan_path.read_text())
    index = build_index(plan, plan_path, campaign)
    campaign.mkdir(parents=True, exist_ok=True)
    write_text_atomic(campaign / "campaign.json", json.dumps(index, indent=1))
    for block in sorted({r["block"] for r in index["runs"]}):
        det = [
            {**r, "path": f"../../{r['run_id']}"}
            for r in index["runs"]
            if r["block"] == block and r["cell"] == "detection"
        ]
        if not det:
            continue
        d = campaign / "blocks" / block
        d.mkdir(parents=True, exist_ok=True)
        sub = {**index, "runs": det, "block": block}
        write_text_atomic(d / "campaign.json", json.dumps(sub, indent=1))
    return index


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--plan", type=Path, required=True)
    ap.add_argument("--campaign", type=Path, required=True)
    a = ap.parse_args()
    index = write_index(a.plan, a.campaign)
    counts: dict[str, int] = {}
    for r in index["runs"]:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    print(json.dumps({"runs": len(index["runs"]), **counts}))


if __name__ == "__main__":
    main()
