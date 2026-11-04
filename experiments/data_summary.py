"""Inventory of the testbed campaign: per-run request outcomes, host load and interference.

    python -m experiments.data_summary [--campaign data/testbed/campaign-2026-11]

Writes ``results/testbed/data_summary.csv`` and prints a Markdown table for ``docs/DATA.md``.
Host statistics come from the 1 Hz ``sysmon.csv`` of each run; "during episodes" means inside a
logged noisy-neighbor episode (from ``interference.jsonl``), "quiet" means outside all episodes.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from experiments.data import REPO, TESTBED_DIR, TESTBED_WARMUP_S, read_testbed_requests


def episode_intervals(run_dir: Path) -> list[tuple[float, float, str]]:
    log = run_dir / "interference.jsonl"
    if not log.exists():
        return []
    starts: dict[int, tuple[float, str]] = {}
    out = []
    for line in log.read_text().splitlines():
        ev = json.loads(line)
        if ev["event"] == "start":
            starts[ev["episode"]] = (float(ev["wall"]), str(ev["kind"]))
        elif ev["event"] == "end" and ev["episode"] in starts:
            s, kind = starts.pop(ev["episode"])
            out.append((s, float(ev["wall"]), kind))
    return out


def summarize_run(run_dir: Path, split: str) -> dict[str, object]:
    obs, man = read_testbed_requests(run_dir)
    req = pd.read_csv(run_dir / "requests.csv")
    t0 = float(man["t_load_start"])
    dur = float(man["duration_s"])
    eps = episode_intervals(run_dir)
    sm = pd.read_csv(run_dir / "sysmon.csv")
    sm = sm[(sm["t"] >= t0 + TESTBED_WARMUP_S) & (sm["t"] <= t0 + dur)]
    in_ep = np.zeros(len(sm), dtype=bool)
    for a, b, _ in eps:
        in_ep |= (sm["t"].to_numpy() >= a) & (sm["t"].to_numpy() <= b)
    ttft = obs["ttft"].to_numpy()
    after = obs["t_obs"].to_numpy() >= t0 + TESTBED_WARMUP_S
    return {
        "run_id": man["run_id"],
        "split": split,
        "trace": man["trace"],
        "rate_req_s": float(man["rate"]),
        "requests": int(man["n_requests"]),
        "ok": int(req["status"].eq("ok").sum()),
        "timeouts": int(man["n_timeouts"]),
        "errors": int(man["n_errors"]),
        "error_share": float(man["n_errors"]) / max(int(man["n_requests"]), 1),
        "episodes": len(eps),
        "episodes_cpu": sum(1 for e in eps if e[2] == "cpu"),
        "episodes_membw": sum(1 for e in eps if e[2] == "membw"),
        "episode_time_share": float(in_ep.mean()) if len(in_ep) else float("nan"),
        "ttft_p50_s": float(np.quantile(ttft[after], 0.5)),
        "ttft_p95_s": float(np.quantile(ttft[after], 0.95)),
        "cpu_busy_quiet": float(sm["cpu_busy"][~in_ep].mean()),
        "cpu_busy_episodes": float(sm["cpu_busy"][in_ep].mean()) if in_ep.any() else float("nan"),
        "steal_mean": float(sm["cpu_steal"].mean()),
        "steal_max": float(sm["cpu_steal"].max()),
        "server_rss_max_mb": float(sm["server_rss_mb"].max()),
        "llama_cpp_commit": man.get("llama_cpp_commit"),
        "repo_commit": man.get("repo_commit"),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--campaign", type=Path, default=TESTBED_DIR)
    a = ap.parse_args()
    plan = json.loads((a.campaign / "campaign.json").read_text())
    rows = [
        summarize_run(a.campaign / r["run_id"], r["split"])
        for r in plan["runs"]
        if (a.campaign / r["run_id"] / "manifest.json").exists()
    ]
    df = pd.DataFrame(rows)
    out = REPO / "results" / "testbed"
    out.mkdir(parents=True, exist_ok=True)
    df.to_csv(out / "data_summary.csv", index=False)
    cols = [
        "run_id",
        "split",
        "requests",
        "timeouts",
        "errors",
        "episodes",
        "ttft_p50_s",
        "ttft_p95_s",
        "cpu_busy_quiet",
        "cpu_busy_episodes",
        "steal_mean",
        "server_rss_max_mb",
    ]
    print("| " + " | ".join(cols) + " |")
    print("|" + "---|" * len(cols))
    for _, r in df[cols].iterrows():
        cells = []
        for c in cols:
            v = r[c]
            if isinstance(v, float):
                cells.append(f"{v:.2f}" if c.startswith(("ttft", "cpu", "steal")) else f"{v:.0f}")
            else:
                cells.append(str(v))
        print("| " + " | ".join(cells) + " |")
    print(
        f"\ntotal requests {int(df['requests'].sum())}, timeouts {int(df['timeouts'].sum())}, "
        f"errors {int(df['errors'].sum())}, episodes {int(df['episodes'].sum())}; "
        f"max error share {df['error_share'].max():.4f}"
    )


if __name__ == "__main__":
    main()
