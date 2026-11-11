"""Figures for the manuscript, from the analysis tables only.

    python experiments/kinetix/figures.py --report results/kinetix/test_report
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

# colorblind-safe (Okabe-Ito)
COLORS = {"fixed": "#000000", "random": "#999999", "oracle": "#009E73", "split": "#0072B2",
          "lsplit": "#56B4E9", "rate": "#D55E00", "lrate": "#E69F00", "trackfull": "#CC79A7",
          "trackipw": "#0072B2", "tracknaive": "#D55E00"}  # fmt: skip
LABELS = {"fixed": "fixed schedule", "random": "random (rate-matched control)", "oracle": "oracle (label)",
          "split": "drift, split conformal", "lsplit": "learned, split conformal", "rate": "drift, rate tracking",
          "lrate": "learned, rate tracking", "trackfull": "tracking, all labels",
          "trackipw": "tracking, audits + weights", "tracknaive": "tracking, request labels only"}  # fmt: skip
REGIMES = {"d1": "delay 1", "d2": "delay 2", "burst": "bursty delay (1 or 3)"}


def read(path: Path) -> list[dict]:
    with open(path) as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        for k, v in r.items():
            try:
                r[k] = float(v)
            except (TypeError, ValueError):
                pass
    return rows


def frontier(rows: list[dict], out: Path) -> None:
    regimes = [g for g in REGIMES if any(r["regime"] == g for r in rows)]
    fig, axes = plt.subplots(1, len(regimes), figsize=(7.16, 2.4), sharey=True, squeeze=False)
    for ax, g in zip(axes[0], regimes, strict=True):
        sub = [r for r in rows if r["regime"] == g]
        fx = sorted((r for r in sub if r["arm"] == "fixed"), key=lambda r: r["rate"])
        ax.plot([r["rate"] for r in fx], [r["solved"] for r in fx], "-o", color=COLORS["fixed"], ms=3,
                lw=1, label=LABELS["fixed"])  # fmt: skip
        for arm, marker in (("random", "x"), ("split", "s"), ("lsplit", "D"), ("rate", "^"), ("lrate", "v"), ("oracle", "*")):
            pts = sorted((r for r in sub if r["arm"] == arm), key=lambda r: r["rate"])
            if pts:
                ax.plot([r["rate"] for r in pts], [r["solved"] for r in pts], marker, color=COLORS[arm], ms=4,
                        ls="--" if arm in ("random", "rate", "lrate") else "none", lw=0.8, label=LABELS[arm])  # fmt: skip
        ax.set_title(REGIMES[g], fontsize=8)
        ax.set_xlabel("requests per control step", fontsize=8)
        ax.tick_params(labelsize=7)
        ax.grid(alpha=0.3, lw=0.5)
    axes[0][0].set_ylabel("solve rate", fontsize=8)
    handles, labels = axes[0][0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="lower center", ncol=4, fontsize=6.5, frameon=False, bbox_to_anchor=(0.5, -0.12))
    fig.tight_layout()
    fig.savefig(out / "frontier.pdf", bbox_inches="tight")
    fig.savefig(out / "frontier.png", dpi=200, bbox_inches="tight")
    plt.close(fig)


def calibration(rows: list[dict], out: Path) -> None:
    regimes = [g for g in REGIMES if any(r["regime"] == g for r in rows)]
    fig, axes = plt.subplots(1, len(regimes), figsize=(7.16, 2.3), sharey=True, squeeze=False)
    for ax, g in zip(axes[0], regimes, strict=True):
        sub = [r for r in rows if r["regime"] == g]
        ax.plot([0, 0.5], [0, 0.5], ":", color="#555555", lw=0.8, label="nominal = empirical")
        for k, arm in enumerate(("split", "lsplit", "trackfull", "trackipw", "tracknaive")):
            pts = sorted((r for r in sub if r["arm"] == arm and str(r["par"]).startswith("a")), key=lambda r: r["par"])
            if not pts:
                continue
            x = [float(str(r["par"])[1:]) + (k - 2) * 0.006 for r in pts]
            y = [r["false_trigger_rate"] for r in pts]
            err = [[r["false_trigger_rate"] - r["ft_lo"] for r in pts], [r["ft_hi"] - r["false_trigger_rate"] for r in pts]]
            ax.errorbar(x, y, yerr=err, fmt="o", ms=3, lw=0.8, capsize=1.5, color=COLORS[arm], label=LABELS[arm])
        ax.set_title(REGIMES[g], fontsize=8)
        ax.set_xlabel("nominal false-trigger rate", fontsize=8)
        ax.tick_params(labelsize=7)
        ax.grid(alpha=0.3, lw=0.5)
    axes[0][0].set_ylabel("empirical false-trigger rate", fontsize=8)
    handles, labels = axes[0][0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="lower center", ncol=3, fontsize=6.5, frameon=False, bbox_to_anchor=(0.5, -0.14))
    fig.tight_layout()
    fig.savefig(out / "calibration.pdf", bbox_inches="tight")
    fig.savefig(out / "calibration.png", dpi=200, bbox_inches="tight")
    plt.close(fig)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", required=True)
    a = ap.parse_args()
    rep = Path(a.report)
    rows = read(rep / "pooled.csv")
    frontier(rows, rep)
    calibration(rows, rep)
    prov = json.loads((rep / "provenance.json").read_text())
    prov["figures"] = ["frontier.pdf", "calibration.pdf"]
    (rep / "provenance.json").write_text(json.dumps(prov, indent=1))
    print("figures written to", rep)


if __name__ == "__main__":
    main()
