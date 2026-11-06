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

``fig_v2_gain``: the primary comparison on every source as one picture: the difference in early
recall between SIT-forecast and SIT-level with its cluster-bootstrap interval, the one-sided 95%
bound on the gain if episodes are independent, and, for the one-year trace, the registered
day-level bound; from each source's ``paired.csv``, ``equivalence.json`` and ``day_level.json``.

``fig_v2_episode``: one breach episode of the one-year trace, chosen by the fixed rule of
``experiments/production/chutes_episode.py`` (the first eligible TEST episode of the densest
stratum), from ``results/production/chutes/test/figure_episode.csv``.
"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd

from experiments.data import REPO
from experiments.make_figures import (
    AQUA,
    AXIS,
    BAND,
    BLUE,
    FIGS,
    FULL_W,
    INK2,
    MUTED,
    ORANGE,
    plt,
    save,
    style,
)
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
    fig, (a, b) = plt.subplots(1, 2, figsize=(FULL_W, 2.9), constrained_layout=True)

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
    a.text(ks.iloc[-1], 120, "vacuous above", fontsize=6.5, color=INK2, va="bottom", ha="right")
    a.set_xscale("log")
    a.set_yscale("log")
    a.set_ylim(0.01, 300)
    a.set_xlabel("normal windows whose labels were applied, $K$")
    a.set_ylabel("|false-alarm rate $-$ target| (points)")
    a.set_title("Long run: the error and its bound")
    a.legend(loc="upper center", bbox_to_anchor=(0.5, -0.24), ncol=2, fontsize=6.5)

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
    b.legend(loc="upper center", bbox_to_anchor=(0.5, -0.24), ncol=2, fontsize=6.5)
    save(fig, "fig_v2_guarantee", FIGS)
    return True


SOURCES = (
    ("Testbed, Campaign B\n(TTFT, 15 s)", REPO / "results" / "testbed-b"),
    ("FreeInference\n(TTFT, 300 s)", REPO / "results" / "production" / "freeinference" / "test"),
    ("BurstGPT\n(end to end, 300 s)", REPO / "results" / "production" / "burstgpt" / "test"),
    ("Coding agent\n(end to end, 15 s)", REPO / "results" / "production" / "ghcp" / "test"),
    ("One-year trace\n(TTFT, 300 s)", REPO / "results" / "production" / "chutes" / "test"),
)


def _load(p):  # type: ignore[no-untyped-def]
    return json.loads(p.read_text()) if p.exists() else None


def fig_gain() -> bool:
    rows = []
    for label, root in SOURCES:
        eq, pr = _load(root / "equivalence.json"), root / "paired.csv"
        if not eq or not pr.exists():
            continue
        paired = pd.read_csv(pr)
        if "scope" in paired:
            paired = paired[paired["scope"] == "pooled"]
        r = paired[paired["other"] == "sit-level"].iloc[0]
        dl = _load(root / "day_level.json")
        pooled = eq.get("pooled", eq)
        rows.append({"label": label, "diff": 100 * r["recall_diff"], "lo": 100 * r["diff_lo"],
                     "hi": 100 * r["diff_hi"], "n": int(pooled["n"]),
                     "bound": 100 * pooled["upper95_p_only_forecast"],
                     "day": 100 * dl["primary"]["theta_upper95"] if dl else np.nan})  # fmt: skip
    if len(rows) < 2:
        return False
    d = pd.DataFrame(rows)
    style()
    fig, ax = plt.subplots(figsize=(FULL_W, 0.42 * len(d) + 0.9), constrained_layout=True)
    y = np.arange(len(d))[::-1]
    ax.axvspan(10, 50, color=BAND, lw=0, zorder=0)
    ax.axvline(0, color=AXIS, lw=0.9, zorder=1)
    ax.axvline(10, color=INK2, lw=0.9, ls="--", zorder=1)
    ax.text(
        10.6, y.max() + 0.55, "gain of 10 points or more", fontsize=6.5, color=INK2, va="center"
    )
    ax.hlines(y, d["lo"], d["hi"], color=BLUE, lw=2.0, zorder=2,
              label="early recall, SIT-forecast minus SIT-level, 95% cluster-bootstrap interval")  # fmt: skip
    ax.scatter(d["diff"], y, s=26, color=BLUE, edgecolor="white", linewidth=0.8, zorder=3)
    ax.scatter(d["bound"], y, marker="<", s=34, color=ORANGE, edgecolor="white", linewidth=0.6,
               zorder=4, label="one-sided 95% bound on the gain if episodes are independent")  # fmt: skip
    if d["day"].notna().any():
        dd = d[d["day"].notna()]
        ax.scatter(dd["day"], y[dd.index], marker="D", s=26, color=AQUA, edgecolor="white",
                   linewidth=0.6, zorder=4,
                   label="registered day-level bound (days as units)")  # fmt: skip
    ax.set_yticks(y)
    ax.set_yticklabels([f"{a}, n = {n}" for a, n in zip(d["label"], d["n"], strict=True)])
    ax.set_xlim(min(-25.0, 5 * np.floor(d["lo"].min() / 5) - 2), 45)
    ax.set_ylim(-0.7, y.max() + 0.9)
    ax.set_xlabel("percentage points of eligible breach episodes")
    ax.grid(axis="y", visible=False)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.2), ncol=1, fontsize=6.5)
    save(fig, "fig_v2_gain", FIGS)
    return True


def fig_episode() -> bool:
    p = REPO / "results" / "production" / "chutes" / "test" / "figure_episode.csv"
    if not p.exists():
        return False
    e = pd.read_csv(p)
    style()
    fig, (a, b, c) = plt.subplots(3, 1, figsize=(FULL_W, 3.4), sharex=True, constrained_layout=True,
                                  gridspec_kw={"height_ratios": [2.2, 1.6, 0.8]})  # fmt: skip
    x = e["minutes_from_onset"]
    for ax in (a, b, c):
        ax.axvspan(-20, 0, color=BAND, lw=0, zorder=0)
        ax.axvline(0, color=INK2, lw=0.8, zorder=1)
    a.plot(x, e["p95"], color=BLUE, marker="o", ms=2.5, lw=1.4, label="window p95")
    a.axhline(e["slo_s"].iloc[0], color=INK2, lw=0.9, ls="--", label="SLO")
    a.set_ylabel("TTFT p95 (s)")
    a.legend(loc="upper left", fontsize=6.5, ncol=2)
    a.text(-10, a.get_ylim()[1], "20-minute warning horizon", fontsize=6.5, color=INK2,
           ha="center", va="top")  # fmt: skip
    b.plot(x, e["p90"] - e["p75"], color=BLUE, marker="o", ms=2.5, lw=1.4)
    b.set_ylabel("p90 $-$ p75 (s)")
    for row, (col, mk) in enumerate((("f_alarm", "|"),
                                           ("l_alarm", "|"))):  # fmt: skip
        on = e[e[col].fillna(False).astype(bool)]
        c.scatter(on["minutes_from_onset"], np.full(len(on), 1 - row), marker=mk, s=40,
                  color=ORANGE if row == 0 else AQUA, linewidth=1.6)  # fmt: skip
    c.set_yticks([1, 0])
    c.set_yticklabels(["SIT-forecast", "SIT-level"])
    c.set_ylim(-0.6, 1.6)
    c.grid(axis="y", visible=False)
    c.set_xlabel("minutes from the episode's first breached window")
    c.set_title("alarms (per-run tracking, 5% target)", fontsize=7, loc="left", color=INK2)
    save(fig, "fig_v2_episode", FIGS)
    return True


def main() -> None:
    made = [name for name, f in (("fig_v2_guarantee", fig_guarantee), ("fig_v2_gain", fig_gain),
                                 ("fig_v2_episode", fig_episode)) if f()]  # fmt: skip
    print(f"figures: {', '.join(made) or 'none (inputs missing)'}")


if __name__ == "__main__":
    main()
