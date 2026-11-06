"""The GPU campaign's index: which planned runs exist, their splits, treatments and status.

    python scripts/gpu_experiment/campaign_index.py --plan gpu-plan.json --campaign data/testbed/gpu-campaign

``experiments/data.py:load_campaign`` reads ``campaign.json`` in the folder it is given. This writes

- ``<campaign>/campaign.json``: every planned run in planned (execution) order, with its block,
  cell, split, workload and treatment, execution status, manifest path and exclusion decision;
- ``<campaign>/blocks/<engine>-<model>/campaign.json``: the detection runs of one block, for the
  registered analysis (``SIT_TESTBED_DIR=<campaign>/blocks/<block>``). Engines and models are never
  pooled under one SLO, so the analysis runs once per block.

Exclusion decisions use only the manifest and the request statuses (the protocol's operational
rule: an early server exit, an interrupted run, or more than 5% non-timeout errors), never a
latency, so the index can be refreshed during a campaign without reading held-out outcomes.
``run_cell.py`` refreshes it after every run.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import time
from pathlib import Path
from typing import Any

MAX_ERROR_SHARE = 0.05  # the CPU testbed's rule (experiments/data.py, protocol section 3.1)
OK_STATUSES = {"ok", "timeout"}
TREATMENT_KEYS = (
    "source", "profile", "utilization", "amplitude", "period_s", "steps_s", "prompt_scale",
    "output_scale", "max_in", "max_out", "max_num_seqs", "mem_fraction_scale", "interference",
    "time_scale",
)  # fmt: skip


def block_name(run: dict[str, Any]) -> str:
    return f"{run['engine']}-{run['model']}"


def run_status(run_dir: Path) -> tuple[str, str | None, dict[str, Any] | None]:
    """(status, exclusion reason, manifest) from the run's manifest and request statuses only."""
    mpath = run_dir / "manifest.json"
    if not mpath.exists():
        if run_dir.exists():  # started, then stopped before it could write a manifest
            return ("incomplete", "run folder without a manifest", None)
        return ("planned", None, None)
    man = json.loads(mpath.read_text())
    if man.get("interrupted"):
        return ("interrupted", f"run interrupted ({man.get('interrupted')})", man)
    if man.get("failed"):
        return ("failed", f"run failed ({man.get('failed')})", man)
    if man.get("treatment_not_realized"):
        return ("not realized", f"planned treatment not realized ({man['treatment_not_realized']})",
                man)  # fmt: skip
    if man.get("server_exited_early"):
        return (
            "complete",
            f"server exited during the run (code {man.get('server_returncode')})",
            man,
        )
    req = run_dir / "requests.csv"
    if not req.exists():
        return ("failed", "no requests.csv", man)
    with open(req, newline="") as fh:
        statuses = [r["status"] for r in csv.DictReader(fh)]
    errors = sum(s not in OK_STATUSES for s in statuses)
    share = errors / max(len(statuses), 1)
    if share > MAX_ERROR_SHARE:
        return ("complete", f"{share:.1%} of requests ended in non-timeout errors", man)
    return ("complete", None, man)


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
    (campaign / "campaign.json").write_text(json.dumps(index, indent=1))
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
        (d / "campaign.json").write_text(json.dumps(sub, indent=1))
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
