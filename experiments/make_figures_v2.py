"""Figures of the v0.2 manuscript, drawn from committed results only.

    python -m experiments.make_figures_v2

``fig_v2_guarantee``: what the calibration guarantee says on the production streams, from the
exploratory study (``results/production/guarantee/``). Left: the chained tracker's running
false-alarm error against the number of normal windows, for the densest TTFT stream (blue) and
the other dense production streams (gray), with the bound of the manuscript's Theorem 1 (Theorem 1'
of ``docs/PROOFS_V2.md``) and the bound with the implemented start. Right: the same stream's error
on each TEST day against that day's normal windows, with the block bound (the manuscript's
Proposition 2; Corollary 4 of ``docs/PROOFS_V2.md``). Colors and styles follow
``experiments/make_figures.py``; series are told apart by line style and marker as well as
color, and the numbers are in the CSV files the figure reads.
"""

from __future__ import annotations

import pandas as pd

from experiments.data import REPO
from experiments.make_figures import AXIS, BLUE, FIGS, FULL_W, INK2, MUTED, plt, save, style
from experiments.production.guarantee import C_BLOCK, C_THM

GU = REPO / "results" / "production" / "guarantee"
DENSE = "fi-deepseek-v4-flash-A"
MIN_K = 1000  # a stream counts as dense with at least this many normal TEST windows


def fig_guarantee() -> bool:
    conv_p, blocks_p = GU / "convergence.csv", GU / "blocks.csv"
    if not (conv_p.exists() and blocks_p.exists()):
        return False
    conv = pd.read_csv(conv_p)
    blocks = pd.read_csv(blocks_p)
    style()
    fig, (a, b) = plt.subplots(1, 2, figsize=(FULL_W, 2.4), constrained_layout=True)

    k_total = conv.groupby("stratum")["K"].max()
    others = [t for t in k_total[k_total >= MIN_K].index if t != DENSE]
    for i, tag in enumerate(others):
        g = conv[(conv["stratum"] == tag) & (conv["abs_error"] > 0)]
        a.plot(g["K"], 100 * g["abs_error"], color=MUTED, lw=1.0, ls="-", alpha=0.9,
               label="other dense streams" if i == 0 else None)  # fmt: skip
    g = conv[(conv["stratum"] == DENSE) & (conv["abs_error"] > 0)]
    a.plot(g["K"], 100 * g["abs_error"], color=BLUE, lw=1.8, marker="o", ms=3.5,
           label="densest TTFT stream")  # fmt: skip
    ks = pd.Series(sorted(conv["K"].unique()))
    a.plot(ks, 100 * C_THM / ks, color=INK2, lw=1.2, ls="--", label="Theorem 1 bound")
    d = conv[conv["stratum"] == DENSE].iloc[-1]
    c_data = d["bound_data"] * d["K"]
    a.plot(ks, 100 * c_data / ks, color=INK2, lw=1.0, ls=":", label="bound, implemented start")
    a.axhline(95, color=AXIS, lw=0.8)
    a.text(ks.iloc[0], 97, "vacuous above", fontsize=6.5, color=INK2, va="bottom")
    a.set_xscale("log")
    a.set_yscale("log")
    a.set_ylim(0.01, 300)
    a.set_xlabel("normal windows whose labels were applied, $K$")
    a.set_ylabel("|false-alarm rate $-$ target| (points)")
    a.set_title("Long run: the error and its bound")
    a.legend(loc="lower left", fontsize=6.5)

    days = blocks[(blocks["stratum"] == DENSE) & (blocks["period"] == "day") & (blocks["K"] > 0)]
    b.scatter(days["K"], 100 * days["error"].abs(), s=14, color=BLUE, edgecolor="white",
              linewidth=0.5, zorder=3, label="one TEST day")  # fmt: skip
    kd = pd.Series(range(max(1, int(days["K"].min()) - 10), int(days["K"].max()) + 20))
    b.plot(kd, 100 * C_BLOCK / kd, color=INK2, lw=1.2, ls="--", label="block bound (Proposition 2)")
    b.set_yscale("log")
    b.set_ylim(0.05, 100)
    b.set_xlabel("normal windows in the day")
    b.set_ylabel("|daily rate $-$ target| (points)")
    b.set_title("Short run: each day of the densest stream")
    b.legend(loc="lower right", fontsize=6.5)
    save(fig, "fig_v2_guarantee", FIGS)
    return True


def main() -> None:
    made = [name for name, f in (("fig_v2_guarantee", fig_guarantee),) if f()]
    print(f"figures: {', '.join(made) or 'none (inputs missing)'}")


if __name__ == "__main__":
    main()
