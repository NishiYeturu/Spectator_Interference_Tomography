"""Turn saved campaign runs into tables and figures. Every number in the paper comes from here.

    python experiments/kinetix/analyze.py --phase test --root results/kinetix --out results/kinetix/test_report
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path

import numpy as np

from reckon.stats import holm, mcnemar_exact, paired_diff_ci, ratio_ci, wilson

ARM = re.compile(r"^(?P<regime>[a-z0-9]+)_(?P<arm>[a-z]+)(?:_(?P<par>[asp][0-9.]+))?__s(?P<seed>\d+)\.npz$")
PRIMARY_REGIMES = ("d1", "burst")
FAMILY = {"fixed", "split", "trackfull", "trackipw", "tracknaive", "random", "oracle", "rate", "lsplit", "lrate"}


def load(root: Path) -> dict:
    """{level: {regime: {(arm, par): summary arrays concatenated over eval seeds}}}"""
    data: dict = {}
    for lvl_dir in sorted(p for p in root.iterdir() if p.is_dir()):
        for f in sorted(lvl_dir.glob("*.npz")):
            m = ARM.match(f.name)
            if not m or f.name.endswith(".steps.npz") or m["arm"] not in FAMILY:
                continue
            z = np.load(f)
            slot = data.setdefault(lvl_dir.name, {}).setdefault(m["regime"], {}).setdefault((m["arm"], m["par"] or ""), {})
            for k in z.files:
                if k != "final_tau":
                    slot[k] = np.concatenate([slot[k], z[k]]) if k in slot else z[k]
            slot.setdefault("_tau", []).append(float(z["final_tau"]))
    return data


def rate(s: dict) -> float:
    return float(s["requests"].sum() / s["steps"].sum())


def matched_fixed(arms: dict, r: float) -> tuple[str, dict]:
    """The fixed schedule that spends at least as much as rate ``r`` and is closest to it; if every
    fixed schedule spends less, the one that spends the most."""
    fixed = [(rate(s), par, s) for (arm, par), s in arms.items() if arm == "fixed"]
    at_least = [x for x in fixed if x[0] >= r - 1e-9]
    pick = min(at_least, key=lambda x: x[0]) if at_least else max(fixed, key=lambda x: x[0])
    return pick[1], pick[2]


def summarize(data: dict, rng: np.random.Generator, keep) -> tuple[list[dict], list[dict]]:
    """Per-level and pooled rows for the regimes ``keep`` accepts, drawing from ``rng`` in a fixed order."""
    rows = []
    for level, regimes in data.items():
        for regime, arms in regimes.items():
            if not keep(regime):
                continue
            for (arm, par), s in sorted(arms.items()):
                n = len(s["solved"])
                lo, hi = wilson(float(s["solved"].sum()), n)
                ft, ft_lo, ft_hi = ratio_ci(s["false_triggers"], s["eligible_normal"], rng, 1000)
                row = {"level": level, "regime": regime, "arm": arm, "par": par, "n": n,
                       "solved": float(s["solved"].mean()), "solved_lo": lo, "solved_hi": hi, "rate": rate(s),
                       "false_trigger_rate": ft, "ft_lo": ft_lo, "ft_hi": ft_hi,
                       "stale_frac": float(s["stale_steps"].sum() / s["steps"].sum()),
                       "starved_frac": float(s["starved"].sum() / s["steps"].sum()),
                       "forced_frac": float(s["forced"].sum() / max(s["requests"].sum(), 1)),
                       "final_tau": float(np.mean(s["_tau"]))}  # fmt: skip
                if arm != "fixed" and any(k[0] == "fixed" for k in arms):
                    fpar, f = matched_fixed(arms, row["rate"])
                    d, dlo, dhi = paired_diff_ci(s["solved"], f["solved"], rng, 2000)
                    row.update(vs_fixed=fpar, fixed_rate=rate(f), diff=d, diff_lo=dlo, diff_hi=dhi,
                               p=mcnemar_exact(s["solved"], f["solved"]))  # fmt: skip
                rows.append(row)

    # pooled over levels: episodes stacked, levels weighted equally by construction (same n each)
    pooled = []
    keys = sorted({(r["regime"], r["arm"], r["par"]) for r in rows})
    for regime, arm, par in keys:
        parts = [(lvl, data[lvl][regime][(arm, par)]) for lvl in data if (arm, par) in data[lvl].get(regime, {})]
        if len(parts) < len([lvl for lvl in data if regime in data[lvl]]):
            continue  # arm not finished on every level
        cat = {k: np.concatenate([s[k] for _, s in parts]) for k in parts[0][1] if not k.startswith("_")}
        n = len(cat["solved"])
        lo, hi = wilson(float(cat["solved"].sum()), n)
        ft, ft_lo, ft_hi = ratio_ci(cat["false_triggers"], cat["eligible_normal"], rng, 1000)
        row = {"regime": regime, "arm": arm, "par": par, "levels": len(parts), "n": n,
               "solved": float(cat["solved"].mean()), "solved_lo": lo, "solved_hi": hi, "rate": rate(cat),
               "false_trigger_rate": ft, "ft_lo": ft_lo, "ft_hi": ft_hi,
               "stale_frac": float(cat["stale_steps"].sum() / cat["steps"].sum()),
               "starved_frac": float(cat["starved"].sum() / cat["steps"].sum())}  # fmt: skip
        if arm != "fixed":
            # per level, pair with that level's matched fixed schedule, then stack the pairs
            a_all, f_all = [], []
            for lvl, s in parts:
                _, f = matched_fixed(data[lvl][regime], rate(s))
                a_all.append(s["solved"])
                f_all.append(f["solved"])
            a_cat, f_cat = np.concatenate(a_all), np.concatenate(f_all)
            d, dlo, dhi = paired_diff_ci(a_cat, f_cat, rng, 4000)
            row.update(diff=d, diff_lo=dlo, diff_hi=dhi, p=mcnemar_exact(a_cat, f_cat))
        pooled.append(row)
    return rows, pooled


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", required=True)
    ap.add_argument("--root", default="results/kinetix")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    root, out = Path(a.root) / a.phase, Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    data = load(root)
    # The secondary study (d2) gets its own random stream, so adding it leaves every bootstrap
    # interval of the primary regimes exactly as it was.
    rows, pooled = [], []
    for regs, rng in ((PRIMARY_REGIMES, np.random.default_rng(0)), (None, np.random.default_rng(1))):
        r_, p_ = summarize(data, rng, lambda g, regs=regs: (g in regs) if regs else (g not in PRIMARY_REGIMES))
        rows += r_
        pooled += p_
    # Holm over the protocol's primary contrasts only; every other p-value is descriptive
    primary = {("split", "a0.2"), ("lsplit", "a0.2"), ("rate", "p0.2"), ("lrate", "p0.2")}
    with_p = [r for r in pooled if "p" in r and (r["arm"], r["par"]) in primary and r["regime"] in ("d1", "burst")]
    for r in pooled:
        r["primary"] = int(r in with_p)
    for r, adj in zip(with_p, holm([r["p"] for r in with_p]), strict=True):
        r["p_holm"] = adj
    # Secondary study (d2): the same four contrasts, Holm-corrected within d2 only, reported separately
    sec = [r for r in pooled if "p" in r and (r["arm"], r["par"]) in primary and r["regime"] == "d2"]
    if len(sec) == len(primary):
        for r, adj in zip(sec, holm([r["p"] for r in sec]), strict=True):
            r["p_holm_sec"] = adj

    def write_csv(name: str, table: list[dict]) -> str:
        cols = list(dict.fromkeys(k for r in table for k in r))
        lines = [",".join(cols)] + [",".join("" if r.get(c) is None else (f"{r[c]:.6g}" if isinstance(r[c], float) else str(r[c])) for c in cols) for r in table]  # fmt: skip
        (out / name).write_text("\n".join(lines) + "\n")
        return hashlib.sha256((out / name).read_bytes()).hexdigest()

    sha = {"per_level.csv": write_csv("per_level.csv", rows), "pooled.csv": write_csv("pooled.csv", pooled)}
    commit = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    (out / "provenance.json").write_text(json.dumps(
        {"phase": a.phase, "commit": commit, "levels": sorted(data), "sha256": sha}, indent=1))  # fmt: skip
    print(f"{len(rows)} per-level rows, {len(pooled)} pooled rows -> {out}")


if __name__ == "__main__":
    main()
