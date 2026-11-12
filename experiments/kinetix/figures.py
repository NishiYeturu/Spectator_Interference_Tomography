"""Manuscript figures, built only from the analysis tables.

    python experiments/kinetix/figures.py --report results/kinetix/test_report

Design rules (checked by eye on every render):
- one axis per panel, solid hairline grid, left and bottom spines only;
- at most two hues, validated for colour-vision deficiency (blue = drift score, orange = learned
  score); everything else is ink or grey, and shape carries the calibration type;
- every series has a legend entry, and the ones that matter are also labelled directly;
- no label may overlap another label or a mark.
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

import matplotlib
import matplotlib.ticker

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402

INK, INK2, MUTED, GRID, SURFACE = "#0b0b0b", "#52514e", "#8a8984", "#e6e5e1", "#ffffff"
BLUE, ORANGE = "#2a78d6", "#eb6834"  # validated pair (all-pairs CVD dE 24.7, normal 33.6)
REGIMES = {"d1": "Constant delay, $d=1$", "burst": "Bursty delay, $d\\in\\{1,3\\}$", "d2": "Constant delay, $d=2$"}

plt.rcParams.update({
    "font.family": "serif", "font.serif": ["STIXGeneral", "Times New Roman", "DejaVu Serif"],
    "mathtext.fontset": "stix", "font.size": 8, "axes.titlesize": 8, "axes.labelsize": 8,
    "xtick.labelsize": 7, "ytick.labelsize": 7, "legend.fontsize": 7,
    "axes.edgecolor": INK2, "axes.linewidth": 0.6, "axes.labelcolor": INK, "text.color": INK,
    "xtick.color": INK2, "ytick.color": INK2, "xtick.major.width": 0.6, "ytick.major.width": 0.6,
    "xtick.major.size": 2.5, "ytick.major.size": 2.5, "axes.spines.top": False, "axes.spines.right": False,
    "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.5, "grid.linestyle": "-",
    "axes.axisbelow": True, "savefig.dpi": 300, "pdf.fonttype": 42,
})  # fmt: skip

COL1, COL2 = 3.5, 7.16  # IEEE single and double column widths (inches)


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


def regimes_in(rows: list[dict]) -> list[str]:
    return [g for g in REGIMES if any(r["regime"] == g for r in rows)]


def save(fig, out: Path, name: str) -> None:
    fig.savefig(out / f"{name}.pdf", bbox_inches="tight", pad_inches=0.02)
    fig.savefig(out / f"{name}.png", dpi=220, bbox_inches="tight", pad_inches=0.02)
    plt.close(fig)


# ------------------------------------------------------------------ effects (primary endpoint)
EFFECT_ROWS = [  # (arm, par, label, colour, marker, filled)
    ("split", "a0.2", "Drift, split conformal", BLUE, "o", True),
    ("rate", "p0.2", "Drift, rate tracking", BLUE, "o", False),
    ("lsplit", "a0.2", "Learned, split conformal", ORANGE, "s", True),
    ("lrate", "p0.2", "Learned, rate tracking", ORANGE, "s", False),
    ("random", "p0.1", "Random trigger, $p=0.1$", MUTED, "D", False),
    ("oracle", "", "Label-based reference", INK, "*", True),
]


def effects(rows: list[dict], out: Path) -> None:
    regs = [g for g in ("d1", "burst") if g in regimes_in(rows)]
    if not regs:
        return
    fig, axes = plt.subplots(1, len(regs), figsize=(COL2, 1.75), sharey=True, sharex=True, squeeze=False)
    n = len(EFFECT_ROWS)
    span = [0.0, 0.0]
    for ax, g in zip(axes[0], regs, strict=True):
        for i, (arm, par, _lab, color, marker, filled) in enumerate(EFFECT_ROWS):
            hit = [r for r in rows if r["regime"] == g and r["arm"] == arm and str(r["par"]) == par and "diff" in r and r["diff"] != ""]
            if not hit:
                continue
            r = hit[0]
            y = n - 1 - i
            d, lo, hi = 100 * r["diff"], 100 * r["diff_lo"], 100 * r["diff_hi"]
            span = [min(span[0], lo), max(span[1], hi)]
            ax.plot([lo, hi], [y, y], color=color, lw=1.2, solid_capstyle="round", zorder=2)
            ax.plot(d, y, marker=marker, ms=7 if marker == "*" else 5, color=color, mfc=color if filled else SURFACE,
                    mec=color, mew=1.1, zorder=3)  # fmt: skip
        ax.axvline(0, color=INK2, lw=0.7, zorder=1)
        ax.set_title(REGIMES[g], pad=4, loc="left")
        ax.grid(axis="y", visible=False)
        ax.set_ylim(-0.6, n - 0.4)
    pad = 0.08 * (span[1] - span[0] or 1.0)
    axes[0][0].set_xlim(span[0] - pad, span[1] + pad)
    fig.supxlabel("Solve rate minus the matched fixed schedule (percentage points); bars are 95% intervals", fontsize=8, y=0.02)
    axes[0][0].set_yticks(range(n))
    axes[0][0].set_yticklabels([lab for *_x, lab, _c, _m, _f in [(a, p, l, c, m, f) for a, p, l, c, m, f in reversed(EFFECT_ROWS)]])
    axes[0][0].tick_params(axis="y", length=0)
    fig.tight_layout(w_pad=0.8)
    save(fig, out, "effects")


# ------------------------------------------------------------------ cost-success frontier
def frontier(rows: list[dict], out: Path) -> None:
    regs = regimes_in(rows)
    fig, axes = plt.subplots(1, len(regs), figsize=(COL2, 2.25), sharey=True, squeeze=False)
    for ax, g in zip(axes[0], regs, strict=True):
        sub = [r for r in rows if r["regime"] == g]

        def series(arm: str) -> list[dict]:
            return sorted((r for r in sub if r["arm"] == arm), key=lambda r: r["rate"])

        fx = series("fixed")
        ax.plot([r["rate"] for r in fx], [100 * r["solved"] for r in fx], "-", color=INK, lw=1.0, zorder=2)
        ax.plot([r["rate"] for r in fx], [100 * r["solved"] for r in fx], "o", color=INK, ms=3.2, mec=SURFACE, mew=0.6, zorder=3)
        rnd = series("random")
        ax.plot([r["rate"] for r in rnd], [100 * r["solved"] for r in rnd], "-", color=MUTED, lw=0.8, zorder=2)
        ax.plot([r["rate"] for r in rnd], [100 * r["solved"] for r in rnd], "D", color=MUTED, mfc=SURFACE, ms=3.6, mew=0.9, zorder=3)
        for arm, color, marker, filled in (("split", BLUE, "o", True), ("rate", BLUE, "o", False),
                                           ("lsplit", ORANGE, "s", True), ("lrate", ORANGE, "s", False)):  # fmt: skip
            pts = series(arm)
            ax.plot([r["rate"] for r in pts], [100 * r["solved"] for r in pts], marker, ls="none", color=color,
                    mfc=color if filled else SURFACE, mec=color, ms=4.2, mew=1.0, zorder=4)  # fmt: skip
            ax.plot([r["rate"] for r in pts], [100 * r["solved"] for r in pts], marker, ls="none", mfc="none",
                    mec=SURFACE, ms=6.0, mew=0.8, zorder=3.9)  # surface ring under the mark  # fmt: skip
        orc = series("oracle")
        ax.plot([r["rate"] for r in orc], [100 * r["solved"] for r in orc], "*", color=INK, ms=8, mec=SURFACE, mew=0.5, zorder=5)
        # direct labels for the two references, placed clear of the data
        if fx:
            ax.annotate("fixed schedules", (fx[-1]["rate"], 100 * fx[-1]["solved"]), xytext=(0, 5),
                        textcoords="offset points", ha="right", va="bottom", fontsize=6.5, color=INK2)  # fmt: skip
        if orc:
            ax.annotate("label-based", (orc[0]["rate"], 100 * orc[0]["solved"]), xytext=(16, -22), textcoords="offset points",
                        ha="left", va="top", fontsize=6.5, color=INK2,
                        arrowprops={"arrowstyle": "-", "color": MUTED, "lw": 0.5, "shrinkA": 0, "shrinkB": 4})  # fmt: skip
        ax.set_title(REGIMES[g], pad=6, loc="left")
        ax.set_xlabel("Inference cost (requests per control step)")
        lo_y = min((100 * r["solved"] for r in sub), default=0)
        ax.set_ylim(lo_y - 3, 101.5)
        # log scale: the triggers live between 0.15 and 0.5, the fixed schedules reach 1.0
        ax.set_xscale("log")
        rates = [r["rate"] for r in sub if r["rate"] > 0]
        ax.set_xlim(0.9 * min(rates, default=0.1), 1.1 * max(rates, default=1.0))
        ticks = [0.15, 0.2, 0.3, 0.5, 0.7, 1.0]
        ax.xaxis.set_major_locator(matplotlib.ticker.FixedLocator(ticks))
        ax.xaxis.set_minor_locator(matplotlib.ticker.NullLocator())
        ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:g}"))
    axes[0][0].set_ylabel("Solve rate (%)")
    axes[0][0].yaxis.set_major_formatter(matplotlib.ticker.FormatStrFormatter("%d"))
    handles = [
        Line2D([], [], color=INK, marker="o", ms=3.2, lw=1.0, label="Fixed schedule"),
        Line2D([], [], color=MUTED, marker="D", mfc=SURFACE, ms=3.6, lw=0.8, label="Random trigger (control)"),
        Line2D([], [], color=BLUE, marker="o", ls="none", ms=4.2, label="Drift, split conformal"),
        Line2D([], [], color=BLUE, marker="o", mfc=SURFACE, ls="none", ms=4.2, label="Drift, rate tracking"),
        Line2D([], [], color=ORANGE, marker="s", ls="none", ms=4.2, label="Learned, split conformal"),
        Line2D([], [], color=ORANGE, marker="s", mfc=SURFACE, ls="none", ms=4.2, label="Learned, rate tracking"),
        Line2D([], [], color=INK, marker="*", ls="none", ms=7, label="Label-based reference"),
    ]
    fig.legend(handles=handles, loc="lower center", ncol=4, frameon=False, bbox_to_anchor=(0.5, -0.17),
               handletextpad=0.4, columnspacing=1.2)  # fmt: skip
    fig.tight_layout(w_pad=1.2)
    save(fig, out, "frontier")


# ------------------------------------------------------------------ calibration under feedback
CAL_ROWS = [  # (arm, label, marker)
    ("split", "Split conformal, drift", "o"),
    ("lsplit", "Split conformal, learned", "s"),
    ("trackfull", "Tracking, every label", "^"),
    ("trackipw", "Tracking, audits + weights", "v"),
    ("tracknaive", "Tracking, request labels only", "D"),
]


def calibration(rows: list[dict], out: Path, predicted: dict | None) -> None:
    regs = [g for g in ("d1", "burst") if g in regimes_in(rows)]
    if not regs:
        return
    fig, axes = plt.subplots(1, len(regs), figsize=(COL2, 1.65), sharey=True, sharex=True, squeeze=False)
    n = len(CAL_ROWS)
    for ax, g in zip(axes[0], regs, strict=True):
        for i, (arm, _lab, marker) in enumerate(CAL_ROWS):
            hit = [r for r in rows if r["regime"] == g and r["arm"] == arm and str(r["par"]) == "a0.2"]
            if not hit or hit[0]["false_trigger_rate"] == "":
                continue
            r = hit[0]
            y = n - 1 - i
            v, lo, hi = 100 * r["false_trigger_rate"], 100 * r["ft_lo"], 100 * r["ft_hi"]
            ax.plot([lo, hi], [y, y], color=INK, lw=1.2, solid_capstyle="round", zorder=2)
            ax.plot(v, y, marker=marker, ms=4.8, color=INK, mec=SURFACE, mew=0.6, zorder=3)
            if predicted and arm == "tracknaive" and g in predicted:
                ax.plot(100 * predicted[g], y, marker="D", ms=5, mfc=SURFACE, mec=ORANGE, mew=1.1, ls="none", zorder=4)
                if g == regs[0]:  # direct label instead of a floating legend
                    ax.annotate("open: Proposition 1 prediction", (hi, y), xytext=(6, 0), textcoords="offset points",
                                fontsize=6.5, color=ORANGE, va="center", ha="left")  # fmt: skip
        ax.axvline(20, color=BLUE, lw=0.9, zorder=1)
        ax.annotate("nominal $\\alpha$ = 20%", (20, n - 0.55), xytext=(-3, 0), textcoords="offset points",
                    fontsize=6.5, color=BLUE, va="center", ha="right")  # fmt: skip
        ax.set_title(REGIMES[g], pad=4, loc="left")
        ax.set_xlim(0, 32)
        ax.grid(axis="y", visible=False)
        ax.set_ylim(-0.6, n - 0.4)
    axes[0][0].set_yticks(range(n))
    axes[0][0].set_yticklabels([lab for _a, lab, _m in reversed(CAL_ROWS)])
    axes[0][0].tick_params(axis="y", length=0)
    fig.supxlabel("Empirical false-trigger rate on eligible normal steps (%); bars are 95% episode-bootstrap intervals", fontsize=8, y=0.02)
    fig.tight_layout(w_pad=0.8)
    save(fig, out, "calibration")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", required=True)
    a = ap.parse_args()
    rep = Path(a.report)
    rows = read(rep / "pooled.csv")
    pred_path = rep / "naive_prediction.json"
    predicted = None
    if pred_path.exists():  # written by naive_q.py: pooled Proposition 1 prediction per regime
        pooled = json.loads(pred_path.read_text()).get("pooled", {})
        predicted = {g: v["r_predicted"] for g, v in pooled.items()} or None
    effects(rows, rep)
    frontier(rows, rep)
    calibration(rows, rep, predicted)
    prov = json.loads((rep / "provenance.json").read_text())
    prov["figures"] = ["effects.pdf", "frontier.pdf", "calibration.pdf"]
    (rep / "provenance.json").write_text(json.dumps(prov, indent=1))
    print("figures written to", rep)


if __name__ == "__main__":
    main()
