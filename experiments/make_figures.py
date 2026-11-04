"""Figures for the paper, drawn from saved results (the timeline also reads one raw testbed run).

    python -m experiments.make_figures [--results results] [--out paper/figures]

Colors follow a fixed categorical order validated for color-vision deficiency on a white surface
(blue, orange, aqua; context series in gray). Every figure has a table or CSV with the same
numbers, and series are also distinguished by marker shape or line style, never by color alone.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.ticker import MaxNLocator

from experiments.data import HORIZON, REPO, TESTBED_DIR, WIDTH_S, load_testbed_run
from experiments.evaluate import labels
from experiments.make_tables import LABEL, ORDER, RULE_LABEL, pooled
from experiments.registry import PRIMARY_ALPHA
from sit.labels import WindowClass

RESULTS = REPO / "results"
FIGS = REPO / "paper" / "figures"

BLUE, ORANGE, AQUA = "#2a78d6", "#eb6834", "#1baf7a"
INK, INK2, MUTED, GRID, AXIS, BAND = (
    "#0b0b0b",
    "#52514e",
    "#898781",
    "#e1e0d9",
    "#c3c2b7",
    "#ebeae6",
)
FULL_W = 6.5  # inches: text width of the single-column TMLR layout


def style() -> None:
    plt.rcParams.update(
        {
            "font.family": "DejaVu Sans",
            "font.size": 8,
            "axes.titlesize": 8,
            "axes.labelsize": 8,
            "xtick.labelsize": 7,
            "ytick.labelsize": 7,
            "legend.fontsize": 7,
            "axes.edgecolor": AXIS,
            "axes.linewidth": 0.8,
            "axes.labelcolor": INK2,
            "axes.titlecolor": INK,
            "xtick.color": MUTED,
            "ytick.color": MUTED,
            "xtick.labelcolor": INK2,
            "ytick.labelcolor": INK2,
            "text.color": INK,
            "axes.grid": True,
            "grid.color": GRID,
            "grid.linewidth": 0.5,
            "axes.spines.top": False,
            "axes.spines.right": False,
            "lines.linewidth": 1.5,
            "legend.frameon": False,
            "pdf.fonttype": 42,
            "svg.hashsalt": "sit",
        }
    )


def save(fig: Any, name: str, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    fig.savefig(
        out / f"{name}.pdf", bbox_inches="tight", metadata={"CreationDate": None, "ModDate": None}
    )
    fig.savefig(out / f"{name}.png", bbox_inches="tight", dpi=200)
    plt.close(fig)


def _pool(results: Path) -> pd.DataFrame:
    path = results / "summary" / "pooled.csv"
    if path.exists():
        return pd.read_csv(path)
    frames = []
    for d in ("testbed", "rcaeval"):
        if (results / d / "runs.csv").exists():
            frames.append(
                pooled(
                    pd.read_csv(results / d / "runs.csv"), pd.read_csv(results / d / "episodes.csv")
                )
            )
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


# --------------------------------------------------------------------------- figures


def fig_timeline(results: Path, out: Path, testbed_dir: Path = TESTBED_DIR) -> bool:
    """One TEST run (the first in campaign order): quantile fan, SLO, interference, alarms."""
    meta_path = results / "testbed" / "meta.json"
    win_path = results / "testbed" / "windows.parquet"
    if not (meta_path.exists() and win_path.exists()):
        return False
    meta = json.loads(meta_path.read_text())
    test_ids = meta.get("splits", {}).get("test", [])
    if not test_ids:
        return False
    rid = test_ids[0]
    if not (testbed_dir / rid / "manifest.json").exists():
        return False
    run = load_testbed_run(testbed_dir / rid, "test")
    slo = float(meta["slo_conv_s"])
    s = run.series
    t = np.arange(len(s) + 1) * WIDTH_S / 60.0
    q = {p: s.quantile(p) for p in (0.5, 0.75, 0.9, 0.95)}
    lab = labels(s, slo)
    win = pd.read_parquet(win_path)
    w = win[
        (win["run_id"] == rid)
        & (win["dataset"] == "testbed-conv")
        & (win["rule"] == "track")
        & np.isclose(win["alpha"], PRIMARY_ALPHA)
    ]

    def ext(a: np.ndarray) -> np.ndarray:
        return np.append(a, a[-1])

    fig, (a, b) = plt.subplots(
        2,
        1,
        figsize=(FULL_W, 3.5),
        sharex=True,
        gridspec_kw={"height_ratios": [3.0, 1.2], "hspace": 0.3},
    )
    for e in run.episodes:
        for ax in (a, b):
            ax.axvspan(
                e["start"] / 60.0, min(e["end"], t[-1] * 60) / 60.0, color=BAND, lw=0, zorder=0
            )
    a.fill_between(
        t,
        ext(q[0.75]),
        ext(q[0.9]),
        step="post",
        color=BLUE,
        alpha=0.22,
        lw=0,
        label="p75 to p90 (pre-tail spread)",
    )
    a.step(t, ext(q[0.95]), where="post", color=BLUE, lw=1.4, label="p95")
    a.step(t, ext(q[0.5]), where="post", color=MUTED, lw=0.8, label="median")
    a.axhline(slo, color=INK2, ls="--", lw=0.8)
    a.annotate(
        f"SLO T = {slo:.2f} s",
        xy=(t[-1], slo),
        xytext=(2, 2),
        textcoords="offset points",
        ha="right",
        va="bottom",
        fontsize=7,
        color=INK2,
    )
    pre = lab.classes == WindowClass.PRE_BREACH
    for i in np.flatnonzero(pre):
        a.axvspan(t[i], t[i + 1], ymin=0, ymax=0.03, color=ORANGE, lw=0)
    a.set_yscale("log")
    # Headroom above the highest window so the legend never sits on the data.
    top = float(np.nanmax(q[0.95])) if np.isfinite(q[0.95]).any() else slo
    a.set_ylim(top=max(top, slo) * 12.0)
    a.set_ylabel("TTFT in window, s")
    handles, names = a.get_legend_handles_labels()
    handles += [
        plt.Rectangle((0, 0), 1, 1, color=BAND, lw=0),
        plt.Rectangle((0, 0), 1, 1, color=ORANGE, lw=0),
    ]
    names += ["injected noisy-neighbor episode", "pre-breach window (bottom ticks)"]
    a.legend(
        handles,
        names,
        loc="upper left",
        ncol=2,
        handlelength=1.6,
        columnspacing=1.6,
        handletextpad=0.5,
    )
    a.set_title(f"Testbed run {rid}, the first TEST run", loc="left")
    rows = [
        ("sit-forecast", BLUE, "SIT-forecast"),
        ("sit-level", ORANGE, "SIT-level"),
        ("static", AQUA, "Static p95"),
    ]
    for i, (m, c, _) in enumerate(rows):
        ww = w[w["method"] == m]
        if ww.empty:
            continue
        idx = ww["index"].to_numpy()
        al = ww["alarm"].to_numpy(dtype=bool)
        b.scatter(
            (idx[al] + 0.5) * WIDTH_S / 60.0,
            np.full(int(al.sum()), i),
            marker="|",
            s=36,
            color=c,
            linewidths=1.4,
        )
    b.set_yticks(range(len(rows)))
    b.set_yticklabels([r[2] for r in rows])
    b.set_ylim(len(rows) - 0.4, -0.6)
    b.grid(False)
    b.set_xlabel("minutes after warm-up")
    b.set_title(r"Alarms (G3 tracking, $\alpha$ = 0.05)", loc="left", fontsize=7, color=INK2)
    save(fig, "fig_timeline", out)
    return True


def fig_calibration(pool: pd.DataFrame, ds: str, name: str, out: Path) -> bool:
    """Realized false-alarm rate vs nominal alpha, one panel per calibration rule."""
    sub = pool[pool["dataset"] == ds]
    if sub.empty:
        return False
    rules = ["split", "pac", "track", "track-chain"]
    ymax = max(0.25, float(sub[sub["rule"].isin(rules)]["fa_rate"].max()) * 1.05)
    fig, axes = plt.subplots(1, 4, figsize=(FULL_W, 1.95), sharey=True)
    for ax, r in zip(axes, rules, strict=True):
        for m in ORDER:
            g = sub[(sub["method"] == m) & (sub["rule"] == r)].sort_values("alpha")
            if g.empty:
                continue
            hi = m == "sit-forecast"
            ax.plot(
                g["alpha"],
                g["fa_rate"],
                color=BLUE if hi else AXIS,
                lw=1.5 if hi else 0.8,
                marker="o" if hi else None,
                ms=3,
                zorder=3 if hi else 2,
            )
        ax.plot([0, 0.22], [0, 0.22], color=INK2, ls="--", lw=0.8, zorder=1)
        ax.set_xlim(0, 0.215)
        ax.set_ylim(0, ymax)
        ax.set_xticks([0, 0.05, 0.1, 0.15, 0.2])
        ax.set_xticklabels(["0", ".05", ".10", ".15", ".20"])
        ax.set_title(RULE_LABEL[r], loc="left")
        ax.set_xlabel(r"nominal $\alpha$")
    axes[0].set_ylabel("realized FA rate")
    handles = [
        plt.Line2D([], [], color=BLUE, marker="o", ms=3, lw=1.5, label="SIT-forecast"),
        plt.Line2D([], [], color=AXIS, lw=0.8, label="each other detector"),
        plt.Line2D([], [], color=INK2, ls="--", lw=0.8, label="realized = nominal"),
    ]
    fig.legend(handles=handles, loc="lower center", ncol=3, bbox_to_anchor=(0.5, -0.1))
    fig.subplots_adjust(bottom=0.3, wspace=0.12)
    save(fig, name, out)
    return True


def fig_tradeoff(pool: pd.DataFrame, rule: str, name: str, out: Path) -> bool:
    """Early recall vs realized false-alarm rate across alpha, one panel per dataset.

    A dataset without eligible episodes (recall undefined) gets no panel.
    """

    def has_episodes(d: str) -> bool:
        sub = pool[(pool["dataset"] == d) & (pool["rule"] == rule)]
        return bool(len(sub)) and bool((sub["eligible"] > 0).any())

    datasets = [
        d for d in ("testbed-conv", "testbed-shift", "rcaeval-ob", "rcaeval-tt") if has_episodes(d)
    ]
    if not datasets:
        return False
    titles = {
        "testbed-conv": "Testbed TEST",
        "testbed-shift": "Testbed SHIFT-TEST",
        "rcaeval-ob": "RCAEval OB",
        "rcaeval-tt": "RCAEval TT",
    }
    fig, axes = plt.subplots(1, len(datasets), figsize=(FULL_W, 2.15), sharey=True, squeeze=False)
    baselines = [m for m in ORDER if not m.startswith("sit-")]
    for ax, ds in zip(axes[0], datasets, strict=True):
        sub = pool[(pool["dataset"] == ds) & (pool["rule"] == rule)]
        p05 = sub[np.isclose(sub["alpha"], PRIMARY_ALPHA) & sub["method"].isin(baselines)]
        best = (
            p05.sort_values(["recall", "fa_rate"], ascending=[False, True])["method"].iloc[0]
            if len(p05)
            else None
        )
        style_of = {"sit-forecast": (BLUE, "o", "-"), "sit-level": (ORANGE, "s", "--")}
        if best:
            style_of[best] = (AQUA, "^", "-.")
        for m in ORDER:
            g = sub[sub["method"] == m].sort_values("alpha")
            if g.empty:
                continue
            if m in style_of:
                c, mk, ls = style_of[m]
                ax.plot(
                    g["fa_rate"], g["recall"], color=c, marker=mk, ms=3.5, ls=ls, lw=1.4, zorder=3
                )
            else:
                ax.plot(g["fa_rate"], g["recall"], color=AXIS, lw=0.8, zorder=1)
        ax.set_title(titles[ds], loc="left")
        ax.set_xlabel("realized FA rate")
        ax.set_ylim(-0.02, 1.02)
        if best:
            ax.text(
                0.97,
                0.04,
                f"best baseline:\n{LABEL[best]}",
                transform=ax.transAxes,
                ha="right",
                va="bottom",
                fontsize=6,
                color=INK2,
                linespacing=1.1,
            )
    axes[0][0].set_ylabel("early recall")
    handles = [
        plt.Line2D([], [], color=BLUE, marker="o", ms=3.5, lw=1.4, label="SIT-forecast"),
        plt.Line2D(
            [], [], color=ORANGE, marker="s", ms=3.5, ls="--", lw=1.4, label="SIT-level (no spread)"
        ),
        plt.Line2D(
            [],
            [],
            color=AQUA,
            marker="^",
            ms=3.5,
            ls="-.",
            lw=1.4,
            label=r"best baseline at $\alpha$ = 0.05",
        ),
        plt.Line2D([], [], color=AXIS, lw=0.8, label="other detectors"),
    ]
    fig.legend(handles=handles, loc="lower center", ncol=4, bbox_to_anchor=(0.5, -0.06))
    fig.subplots_adjust(bottom=0.28)
    save(fig, name, out)
    return True


def fig_rolling(results: Path, out: Path, ds: str = "testbed-conv") -> bool:
    """Cumulative false-alarm rate of the chained tracker over normal windows, with the G3 bound."""
    win_path = results / "testbed" / "windows.parquet"
    meta_path = results / "testbed" / "meta.json"
    if not (win_path.exists() and meta_path.exists()):
        return False
    meta = json.loads(meta_path.read_text())
    order = {r: i for i, r in enumerate(meta.get("splits", {}).get("test", []))}
    runs = pd.read_csv(results / "testbed" / "runs.csv")
    win = pd.read_parquet(win_path)
    w = win[
        (win["dataset"] == ds)
        & (win["method"] == "sit-forecast")
        & np.isclose(win["alpha"], PRIMARY_ALPHA)
    ]
    if w.empty:
        return False
    fig, ax = plt.subplots(figsize=(FULL_W, 2.2))
    k_max = 0
    styles = {
        "track-chain": (BLUE, "-", "Track, chained (G3)"),
        "split": (ORANGE, "--", "Split, fixed (G1)"),
    }
    for rule, (c, ls, lab) in styles.items():
        g = w[w["rule"] == rule].copy()
        if g.empty:
            continue
        g["order"] = g["run_id"].map(order).fillna(len(order))
        g = g.sort_values(["order", "index"])
        g = g[g["class"] == int(WindowClass.NORMAL)]
        alarms = g["alarm"].to_numpy(dtype=bool)
        k = np.arange(1, len(alarms) + 1)
        ax.plot(k, np.cumsum(alarms) / k, color=c, ls=ls, lw=1.4, label=lab)
        k_max = max(k_max, len(alarms))
        if rule == "track-chain":
            boundaries = np.flatnonzero(np.diff(g["order"].to_numpy()) != 0) + 1
            for x in boundaries:
                ax.axvline(x, color=GRID, lw=0.8, zorder=0)
    rr = runs[
        (runs["dataset"] == ds)
        & (runs["method"] == "sit-forecast")
        & (runs["rule"] == "track-chain")
        & np.isclose(runs["alpha"], PRIMARY_ALPHA)
    ]
    if len(rr) and k_max:
        b_eta = float((rr["score_range"] / rr["eta"]).iloc[0])
        k = np.arange(1, k_max + 1)
        bound = (b_eta + HORIZON + 1) / k
        ax.plot(
            k,
            PRIMARY_ALPHA + bound,
            color=INK2,
            ls="-.",
            lw=0.8,
            label=r"$\alpha$ + G3 bound (tracker)",
        )
        lower = PRIMARY_ALPHA - bound
        if (lower > 0).any():
            ax.plot(k[lower > 0], lower[lower > 0], color=INK2, ls="-.", lw=0.8)
    ax.axhline(PRIMARY_ALPHA, color=INK2, ls=":", lw=0.8, label=r"nominal $\alpha$")
    ax.set_ylim(0, 0.4)
    ax.set_xlim(1, max(k_max, 2))
    ax.grid(axis="x", visible=False)
    ax.set_xlabel("normal windows so far (TEST runs in time order; thin lines: run boundaries)")
    ax.set_ylabel("cumulative FA rate")
    ax.legend(loc="upper right")
    save(fig, "fig_rolling_fa", out)
    return True


def fig_efficiency(results: Path, out: Path) -> bool:
    path = results / "theory" / "efficiency.csv"
    if not path.exists():
        return False
    e = pd.read_csv(path)
    fig, ax = plt.subplots(figsize=(3.2, 1.7))
    y = np.arange(len(e))
    ax.barh(y, e["sample_ratio"], height=0.55, color=BLUE)
    for i, v in enumerate(e["sample_ratio"]):
        ax.text(v + 0.08, i, f"{v:.1f}x", va="center", fontsize=7, color=INK2)
    ax.axvline(1.0, color=INK2, ls="--", lw=0.8)
    ax.set_yticks(y)
    ax.set_yticklabels(e["model"])
    ax.invert_yaxis()
    ax.set_xlabel("requests needed by the spread / by the p95 level")
    ax.grid(axis="y", visible=False)
    ax.set_xlim(0, float(e["sample_ratio"].max()) * 1.2)
    save(fig, "fig_efficiency", out)
    return True


def fig_synthetic_drift(results: Path, out: Path) -> bool:
    path = results / "synthetic" / "s2_drift_hourly.csv"
    if not path.exists():
        return False
    d = pd.read_csv(path)
    fig, ax = plt.subplots(figsize=(3.2, 1.9))
    styles = {"track": (BLUE, "-", "o", "Track (G3)"), "split": (ORANGE, "--", "s", "Split (G1)")}
    for rule, (c, ls, mk, lab) in styles.items():
        g = d[d["rule"] == rule].groupby("hour")["fa_rate"]
        mean, lo, hi = g.mean(), g.min(), g.max()
        ax.fill_between(mean.index + 1, lo, hi, color=c, alpha=0.15, lw=0)
        ax.plot(mean.index + 1, mean, color=c, ls=ls, marker=mk, ms=3, lw=1.4, label=lab)
    ax.axhline(0.05, color=INK2, ls=":", lw=0.8)
    hours = sorted(int(h) + 1 for h in d["hour"].unique())
    ax.set_xticks(hours)
    ax.set_xlabel("hour of a drifting synthetic stream")
    ax.set_ylabel("FA rate in that hour")
    ax.legend(loc="upper left")
    n_streams = int(d["rep"].nunique())
    ax.set_title(
        f"SYNTHETIC (mean and range of {n_streams} streams)", loc="left", fontsize=7, color=INK2
    )
    save(fig, "fig_synthetic_drift", out)
    return True


EVENT_PANELS = (
    ("testbed", "testbed/{kind}.csv", "Testbed"),
    ("ob", "rcaeval/{kind}.csv", "RCAEval OB"),
    ("tt", "rcaeval/{kind}.csv", "RCAEval TT"),
)


def _testbed_set(results: Path, run_ids: set[str]) -> str:
    """Name the testbed runs a panel pools: TEST alone, or TEST + REPLICATION once they exist."""
    meta_path = results / "testbed" / "meta.json"
    if not meta_path.exists():
        return ""
    meta = json.loads(meta_path.read_text())
    rep = set(meta.get("replication_splits", []))
    return " TEST + REP." if run_ids & rep else " TEST"


def _event_panels(results: Path, kind: str = "event_study") -> list[tuple[str, pd.DataFrame]]:
    """Per-episode (or per-injection) profiles from ``experiments.event_study``, one per panel."""
    out = []
    for key, rel, title in EVENT_PANELS:
        path = results / rel.format(kind=kind)
        if not path.exists():
            continue
        df = pd.read_csv(path)
        if key != "testbed":
            if "system" not in df.columns:
                continue
            df = df[df["system"] == key]
        else:
            title += _testbed_set(results, set(df["run_id"].astype(str)))
        if len(df):
            out.append((title, df))
    return out


def fig_event_study(results: Path, out: Path) -> bool:
    """Median curves around breach onsets and, when available, around injected disturbances."""
    rows = [
        (kind, panels)
        for kind in ("event_study", "injection_study")
        if (panels := _event_panels(results, kind))
    ]
    if not rows:
        return False
    ncol = max(len(p) for _, p in rows)
    fig, axes = plt.subplots(
        len(rows), ncol, figsize=(FULL_W, 1.8 * len(rows)), sharey="row", squeeze=False
    )
    styles = [
        ("q50", MUTED, ":", "median"),
        ("q75", AXIS, "--", "p75"),
        ("q95", BLUE, "-", "p95 (level)"),
        ("spread", ORANGE, "-", "p90 - p75 (spread)"),
    ]
    for r, (kind, panels) in enumerate(rows):
        onset = kind == "event_study"
        for c in range(ncol):
            ax = axes[r][c]
            if c >= len(panels):
                ax.axis("off")
                continue
            title, df = panels[c]
            if onset:
                ax.axvspan(-HORIZON - 0.5, -0.5, color=BAND, lw=0, zorder=0)
            g = df.groupby("k")
            for col, color, ls, lab in styles:
                med = g[col].median()
                ax.plot(
                    med.index,
                    med.to_numpy(),
                    color=color,
                    ls=ls,
                    lw=1.5 if color != AXIS else 1.0,
                    marker="o" if col in ("q95", "spread") else None,
                    ms=2.5,
                    label=lab,
                )
            ax.axhline(0, color=AXIS, lw=0.8)
            ax.axvline(0, color=INK2, lw=0.8, ls="--")
            ax.xaxis.set_major_locator(MaxNLocator(integer=True))  # windows are whole numbers
            n = df.groupby(["run_id", "onset"]).ngroups
            unit = "episodes" if onset else "injections"
            ax.set_title(f"{title} ({n} {unit})", loc="left", fontsize=7, color=INK2)
            ax.set_xlabel("windows from breach onset" if onset else "windows from injection start")
        axes[r][0].set_ylabel("log ratio to normal level")
        if onset:
            axes[r][0].text(
                -HORIZON / 2 - 0.5,
                0.98,
                "warning\nwindows",
                transform=axes[r][0].get_xaxis_transform(),
                ha="center",
                va="top",
                fontsize=6.5,
                color=INK2,
            )
    axes[0][len(rows[0][1]) - 1].legend(loc="upper left", fontsize=6.5, frameon=False)
    fig.tight_layout()
    save(fig, "fig_event_study", out)
    return True


def build(results: Path = RESULTS, out: Path = FIGS) -> list[str]:
    style()
    made = []
    pool = _pool(results)
    if fig_timeline(results, out):
        made.append("fig_timeline")
    if fig_event_study(results, out):
        made.append("fig_event_study")
    if len(pool):
        if fig_tradeoff(pool, "track", "fig_tradeoff", out):
            made.append("fig_tradeoff")
        if fig_tradeoff(pool, "track-chain", "fig_tradeoff_chain", out):
            made.append("fig_tradeoff_chain")
        if fig_calibration(pool, "testbed-conv", "fig_calibration", out):
            made.append("fig_calibration")
        if fig_calibration(pool, "testbed-shift", "fig_calibration_shift", out):
            made.append("fig_calibration_shift")
        for ds in ("rcaeval-ob", "rcaeval-tt"):
            if fig_calibration(pool, ds, f"fig_calibration_{ds.split('-')[1]}", out):
                made.append(f"fig_calibration_{ds.split('-')[1]}")
    if fig_rolling(results, out):
        made.append("fig_rolling_fa")
    if fig_efficiency(results, out):
        made.append("fig_efficiency")
    if fig_synthetic_drift(results, out):
        made.append("fig_synthetic_drift")
    return made


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--results", type=Path, default=RESULTS)
    ap.add_argument("--out", type=Path, default=FIGS)
    a = ap.parse_args()
    made = build(a.results, a.out)
    print("figures:", ", ".join(made) if made else "(none: no results yet)")
    if not made:
        raise SystemExit(0)


if __name__ == "__main__":
    main()
