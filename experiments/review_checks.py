"""Post-hoc checks prompted by the remediation's internal review passes (AI reviews A-E; none is
independent human review, and none of these checks was registered).

    python -m experiments.review_checks sensitivity     # do the forecasters beat chance? (E-W1)
    python -m experiments.review_checks production      # windows, breach shares, ties (D5, D6, D12)
    python -m experiments.review_checks matched-config  # Campaign B HB2 with one configuration (D4)
    python -m experiments.review_checks testbed         # onset shape, attribution, activity (D2, D3)
    python -m experiments.review_checks lead            # Campaign B HB2-lead in detail (B8)
    python -m experiments.review_checks day-concentration  # FreeInference forecast-only days (B2)
    python -m experiments.review_checks bb-episode      # the beta-binomial bound per episode (B7)
    python -m experiments.review_checks gh-stratified   # the coding agent's model-day design effect (B6)
    python -m experiments.review_checks cluster-tests   # significance claims at cluster level (B3)
    python -m experiments.review_checks spread-raw-holm # the twelve raw-spread pairings, Holm (B9)
    python -m experiments.review_checks lookahead       # FreeInference's completed-only release (D11)
    python -m experiments.review_checks split-order     # Campaign B's TRAIN run recorded after TEST (D8)
    python -m experiments.review_checks membw-timing    # the memory-bandwidth worker's unit of work (D10)

Each writes ``results/remediation/review_<name>.json``; ``docs/REMEDIATION.md`` maps each to its
finding. They describe and qualify registered results and replace none of them.
"""

from __future__ import annotations

import argparse
import ast
import json
import math
import subprocess
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from scipy import stats

from experiments.data import REPO, WIDTH_S, load_campaign
from experiments.dependence import bb_profile_upper
from experiments.evaluate import Splits, labels, slo_rule

RES = REPO / "results"
OUT = RES / "remediation"
CAMPAIGN_B = REPO / "data" / "testbed" / "campaign-2026-11b"
NAMES = {"train": "train", "cal_a": "cal_a", "cal_b": "cal_b", "test": "test"}
NORMAL, PRE, IN_BREACH = 0, 1, 2
H = 4
SOURCES = {
    "campaign_b": [RES / "testbed-b"],
    "freeinference": sorted((RES / "production" / "freeinference" / "test").glob("fi-*")),
    "burstgpt": sorted((RES / "production" / "burstgpt" / "test").glob("bg-*")),
    "ghcp": sorted((RES / "production" / "ghcp" / "test").glob("ghcp-*")),
    # added in the final pass for the one-year trace (Study P4); only the assay uses it
    "chutes": sorted((RES / "production" / "chutes" / "test").glob("cu-*")),
}


def _write(name: str, obj: Any) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    text = json.dumps(obj, indent=1, default=float) + "\n"
    (OUT / f"review_{name}.json").write_text(text)
    print(text[:3000])


def _windows(d: Path) -> pd.DataFrame:
    return pd.read_parquet(d / "windows.parquet")


# --- E-W1: assay sensitivity -------------------------------------------------------------------


def sensitivity() -> None:
    """Per stratum: alarm rate on pre-breach and on normal TEST windows under per-run tracking at
    alpha = 0.05, their ratio, the early recall a detector of pure noise would get at the realized
    normal-window rate (1 - (1 - f)^H), the measured early recall, and the AUROC."""
    out: dict[str, Any] = {"post_hoc": True, "rule": "track", "alpha": 0.05, "strata": {}}
    for source, dirs in SOURCES.items():
        for d in dirs:
            if not (d / "windows.parquet").exists():
                continue
            w = _windows(d)
            w = w[(w["rule"] == "track") & np.isclose(w["alpha"], 0.05) & (w["seed"] == 0)]
            ep = pd.read_csv(d / "episodes.csv")
            ep = ep[(ep["rule"] == "track") & np.isclose(ep["alpha"], 0.05) & (ep["seed"] == 0)
                    & ep["eligible"]]  # fmt: skip
            name = d.name if source != "campaign_b" else "testbed-b"
            # AUROC per stratum: the production traces keep one table for all their strata
            apath = d / "auroc.csv" if source == "campaign_b" else d.parent / "auroc.csv"
            au = None
            if apath.exists():
                a = pd.read_csv(apath)
                a = a if source == "campaign_b" else a[a["dataset"] == d.name]
                au = a.set_index("method")
            row: dict[str, Any] = {"source": source}
            for m in ("sit-forecast", "sit-level"):
                g = w[w["method"] == m]
                pre = g[g["class"] == PRE]["alarm"].astype(bool)
                nor = g[g["class"] == NORMAL]["alarm"].astype(bool)
                f = float(nor.mean()) if len(nor) else math.nan
                e = ep[ep["method"] == m]
                row[m] = {
                    "pre_breach_windows": len(pre), "normal_windows": len(nor),
                    "alarm_rate_pre_breach": float(pre.mean()) if len(pre) else math.nan,
                    "alarm_rate_normal": f,
                    "lift": float(pre.mean() / f) if len(pre) and f > 0 else math.nan,
                    "chance_early_recall": 1 - (1 - f) ** H if math.isfinite(f) else math.nan,
                    "early_recall": float(e["early"].mean()) if len(e) else math.nan,
                    "eligible": len(e),
                    "auroc": float(au.loc[m, "auroc"]) if au is not None and m in au.index else math.nan,
                }  # fmt: skip
            out["strata"][name] = row
    _write("sensitivity", out)


# --- D5, D6, D12: production design facts --------------------------------------------------------


def production() -> None:
    out: dict[str, Any] = {"post_hoc": True, "strata": {}}
    for source in ("freeinference", "burstgpt", "ghcp"):
        for d in SOURCES[source]:
            if not (d / "windows.parquet").exists():
                continue
            w = _windows(d)
            g = w[(w["method"] == "sit-forecast") & (w["rule"] == "track")
                  & np.isclose(w["alpha"], 0.05)].drop_duplicates(["run_id", "index"])  # fmt: skip
            det = g[g["n"] >= 20]
            meta = json.loads((d / "meta.json").read_text())
            sel = pd.read_csv(d / "selection.csv")
            ties = {}
            for m in ("sit-forecast", "sit-level", "sit-spread"):
                s = sel[sel["method"] == m]
                if s.empty:
                    continue
                best = s.sort_values(["recall", "lead_median", "fa"], ascending=[False, False, True],
                                     kind="stable").iloc[0]  # fmt: skip
                tied = s[(s["recall"] == best["recall"]) & (s["lead_median"] == best["lead_median"])
                         & (s["fa"] == best["fa"])]  # fmt: skip
                ties[m] = {"cal_a_eligible": int(best["eligible"]), "configurations": len(s),
                           "tied_at_the_top": len(tied), "chosen": best["config"],
                           "chosen_is_first_grid_entry": bool(best["config"] == s["config"].iloc[0])}  # fmt: skip
            cfg = {
                k: v
                for k, v in meta.get("chosen", {}).items()
                if k in ("sit-forecast", "sit-level")
            }
            out["strata"][d.name] = {
                "source": source,
                "determined_test_windows": len(det),
                "requests_per_window_median": float(det["n"].median()),
                "requests_per_window_p90": float(det["n"].quantile(0.9)),
                "requests_per_window_max": int(det["n"].max()),
                "share_windows_1000_or_more": float((det["n"] >= 1000).mean()),
                "test_breach_share": float((det["class"] == IN_BREACH).mean()),
                "slo_s": meta.get("slo_s"),
                "counts": meta.get("counts"),
                "selection": ties,
                "forecasters_same_configuration": bool(
                    len(cfg) == 2 and ast.literal_eval(str(cfg["sit-forecast"]))
                    == ast.literal_eval(str(cfg["sit-level"]))
                ),
            }  # fmt: skip
    _write("production", out)


# --- D4: Campaign B with one configuration for both forecasters ---------------------------------


def matched_config() -> None:
    from experiments.evaluate import Results, ScoreCache, fit, run_test
    from experiments.registry import BY_NAME

    runs = load_campaign(CAMPAIGN_B, on_excluded="skip")
    sp = Splits.from_runs(runs, NAMES)
    slo = slo_rule(sp.train)
    meta = json.loads((RES / "testbed-b" / "meta.json").read_text())
    chosen = meta["chosen"]["testbed-conv"] if "testbed-conv" in meta["chosen"] else meta["chosen"]
    cfg_f, cfg_l = chosen["sit-forecast"], chosen["sit-level"]

    def early(method: str, cfg: dict[str, Any], rule: str) -> pd.Series:
        m = BY_NAME[method]
        model = fit(m, cfg, sp.train, slo, seed=0)
        res = Results()
        run_test(m, model, rule, 0.05, sp, slo, res, 0, False, "testbed-conv",
                 cache=ScoreCache(model))  # fmt: skip
        e = pd.DataFrame(res.episodes)
        e = e[e["eligible"]]
        return e.set_index(["run_id", "onset"])["early"].astype(bool)

    def split(a: pd.Series, b: pd.Series) -> dict[str, Any]:
        a, b = a.align(b)
        return {"n": len(a), "both": int((a & b).sum()), "only_forecast": int((a & ~b).sum()),
                "only_level": int((~a & b).sum()), "recall_forecast": float(a.mean()),
                "recall_level": float(b.mean())}  # fmt: skip

    out: dict[str, Any] = {"post_hoc": True, "registered_configurations": {"sit-forecast": cfg_f,
                           "sit-level": cfg_l}, "alpha": 0.05}  # fmt: skip
    for rule in ("track", "track-chain"):
        f_reg, l_reg = early("sit-forecast", cfg_f, rule), early("sit-level", cfg_l, rule)
        f_l = early("sit-forecast", cfg_l, rule)
        l_f = early("sit-level", cfg_f, rule)
        out[rule] = {"registered": split(f_reg, l_reg),
                     "both_with_sit_level_configuration": split(f_l, l_reg),
                     "both_with_sit_forecast_configuration": split(f_reg, l_f)}  # fmt: skip
    _write("matched_config", out)


# --- D2, D3: what the testbed measured around breaches, and the activity on its host ------------


def testbed() -> None:
    runs = load_campaign(CAMPAIGN_B, on_excluded="skip")
    sp = Splits.from_runs(runs, NAMES)
    slo = slo_rule(sp.train)
    out: dict[str, Any] = {"post_hoc": True, "slo_s": slo}
    # (a) quantiles around eligible TEST onsets, relative to each run's normal-window medians
    rows = []
    shape = {"breach": {"p95_over_p50": [], "spread_over_p95": []},
             "injection_free": {"p95_over_p50": [], "spread_over_p95": []}}  # fmt: skip
    for r in sp.test:
        lab = labels(r.series, slo)
        s = r.series
        q = {p: s.quantile(p) for p in (0.5, 0.75, 0.9, 0.95)}
        normal = lab.classes == NORMAL
        base = {p: float(np.nanmedian(q[p][normal])) for p in q}
        req = pd.read_csv(CAMPAIGN_B / r.run_id / "requests.csv", float_precision="round_trip")
        t0 = float(r.extra["t_load_start"]) + 150.0
        k = np.floor((req["t_first"] - t0) / WIDTH_S)
        waited = ((req["t_first"] - req["t_send"])
                  - pd.to_numeric(req["prompt_ms"], errors="coerce") / 1000.0) > 1.0  # fmt: skip
        for ep in lab.episodes:
            if not ep.eligible:
                continue
            for off in (-2, -1, 0, 1):
                t = ep.onset + off
                if 0 <= t < len(s) and s.n[t] >= 20:
                    sel = (k == t).to_numpy()
                    rows.append({"offset": off, **{f"q{int(100 * p)}": float(q[p][t] / base[p])
                                                   for p in q},
                                 "waited_share": float(waited[sel].mean()) if sel.any() else math.nan})  # fmt: skip
        tw = np.arange(len(s)) * WIDTH_S
        inside = np.zeros(len(s), bool)
        for e in r.episodes:
            inside |= (tw + WIDTH_S > float(e["start"])) & (tw < float(e["end"]) + 120.0)
        det = s.n >= 20
        for key, mask in (("breach", lab.classes == IN_BREACH), ("injection_free", det & ~inside)):
            shape[key]["p95_over_p50"] += list((q[0.95] / q[0.5])[mask])
            shape[key]["spread_over_p95"] += list(((q[0.9] - q[0.75]) / q[0.95])[mask])
    d = pd.DataFrame(rows)
    out["onset_profile_median"] = {int(o): {c: float(v) for c, v in g.drop(columns="offset")
                                            .median().items()}
                                   for o, g in d.groupby("offset")}  # fmt: skip
    out["episodes_profiled"] = int((d["offset"] == 0).sum())
    out["shape_median"] = {
        k: {c: float(np.nanmedian(v)) for c, v in x.items()} for k, x in shape.items()
    }
    # (b) breach windows that no logged injection (or the 120 s after it) explains
    expl_tot = breach_tot = 0
    for r in runs:
        lab = labels(r.series, slo)
        b = lab.classes == IN_BREACH
        tw = np.arange(len(b)) * WIDTH_S
        expl = np.zeros(len(b), bool)
        for e in r.episodes:
            expl |= (tw + WIDTH_S > float(e["start"])) & (tw < float(e["end"]) + 120.0)
        breach_tot += int(b.sum())
        expl_tot += int((b & expl).sum())
    out["breach_windows"] = breach_tot
    out["breach_windows_within_an_injection_or_120s_after"] = expl_tot
    # (c) host activity the activity log does not record: commits during the runs
    intervals = []
    for r in sorted(p for p in CAMPAIGN_B.iterdir() if p.is_dir() and p.name.startswith("b-")):
        man = r / "manifest.json"
        if man.exists():
            m = json.loads(man.read_text())
            intervals.append((r.name, float(m["t_load_start"]), float(m["t_end"])))
    log = subprocess.run(["git", "log", "--format=%ct %h", "--since=2026-11-04 12:00",
                          "--until=2026-11-05 03:00"], cwd=REPO, capture_output=True, text=True,
                         check=True).stdout.split("\n")  # fmt: skip
    test_ids = {x.run_id for x in sp.test}
    during, analysed, test_analysed, in_test = 0, 0, set(), []
    for line in filter(None, log):
        t, commit = line.split()
        tt = float(t)
        hit = [(n, a, b) for n, a, b in intervals if a - 150 <= tt <= b]
        if not hit:
            continue
        during += 1
        inner = [n for n, a, b in hit if a + 150 <= tt <= b]
        if inner:
            analysed += 1
            tests = [n for n in inner if n in test_ids]
            test_analysed |= set(tests)
            if tests:
                in_test.append({"commit": commit, "run": tests[0],
                                "s_into_run": round(tt - dict((n, a) for n, a, _ in intervals)[tests[0]]),
                                "bytes_written": _commit_bytes(commit)})  # fmt: skip
    out["git_commits_during_runs"] = during
    out["git_commits_inside_analysed_windows"] = analysed
    out["test_runs_with_commits_inside_analysed_windows"] = sorted(test_analysed)
    out["commits_inside_analysed_test_windows"] = in_test
    out["note"] = (
        "The harness activity log records Python invocations only; git commits and shell "
        "commands are not in it. Counts are from the repository's own commit times."
    )
    _write("testbed", out)


def _commit_bytes(commit: str) -> int:
    """Bytes of the blobs a commit added or changed (what git had to hash and compress)."""
    tree = subprocess.run(["git", "diff-tree", "--no-commit-id", "-r", "--root", commit], cwd=REPO,
                          capture_output=True, text=True, check=True).stdout.splitlines()  # fmt: skip
    shas = [ln.split()[3] for ln in tree if ln and ln.split()[3] != "0" * 40]
    total = 0
    for sha in shas:
        r = subprocess.run(["git", "cat-file", "-s", sha], cwd=REPO, capture_output=True, text=True)
        total += int(r.stdout.strip() or 0)
    return total


# --- B8: HB2-lead in detail ---------------------------------------------------------------------


def lead() -> None:
    ep = pd.read_csv(RES / "testbed-b" / "episodes.csv")
    ep = ep[(ep["rule"] == "track") & np.isclose(ep["alpha"], 0.05) & (ep["seed"] == 0)
            & ep["eligible"] & ep["early"]]  # fmt: skip
    piv = ep.pivot_table(index=["run_id", "onset"], columns="method", values="lead_s",
                         aggfunc="first")[["sit-forecast", "sit-level"]].dropna()  # fmt: skip
    diff = (piv["sit-forecast"] - piv["sit-level"]).to_numpy()
    nz = diff[diff != 0]
    exact = stats.wilcoxon(nz, alternative="two-sided", method="exact") if len(nz) else None
    _write("lead", {"post_hoc": True, "pairs": len(diff), "tied_pairs": int((diff == 0).sum()),
                    "non_tied_differences_s": [float(x) for x in sorted(nz)],
                    "wilcoxon_exact_p_on_non_tied": float(exact.pvalue) if exact else None})  # fmt: skip


# --- B2: are FreeInference's forecast-only episodes concentrated on one day? ---------------------


def day_concentration(n_perm: int = 20_000, seed: int = 0) -> None:
    from experiments.production import analyze as an

    root = RES / "production" / "freeinference" / "test"
    eps = pd.concat([pd.read_csv(p / "episodes.csv") for p in sorted(root.glob("fi-*"))
                     if (p / "episodes.csv").exists()], ignore_index=True)  # fmt: skip
    prim = an._primary(eps)
    pair = prim[prim["method"].isin(["sit-forecast", "sit-level"]) & prim["eligible"]]
    piv = pair.pivot_table(index=["dataset", "run_id", "onset"], columns="method", values="early",
                           aggfunc="first").reset_index()  # fmt: skip
    piv["only_f"] = piv["sit-forecast"].astype(bool) & ~piv["sit-level"].astype(bool)
    piv["day"] = piv["run_id"].map(an.calendar_day)
    obs = int(piv.groupby("day")["only_f"].sum().max())
    rng = np.random.default_rng(seed)
    count = 0
    lab = piv["only_f"].to_numpy()
    strata = piv["dataset"].to_numpy()
    days = piv["day"].to_numpy()
    for _ in range(n_perm):
        perm = lab.copy()
        for st in np.unique(strata):  # permute within strata
            idx = np.flatnonzero(strata == st)
            perm[idx] = rng.permutation(perm[idx])
        mx = pd.Series(perm).groupby(days).sum().max()
        count += mx >= obs
    _write("day_concentration", {"post_hoc": True, "diagnostic": "statistic chosen after the "
                                 "concentration was seen", "episodes": len(piv),
                                 "forecast_only": int(lab.sum()), "max_on_one_day": obs,
                                 "permutations": n_perm,
                                 "p_value_within_strata": (count + 1) / (n_perm + 1)})  # fmt: skip


# --- B7: the beta-binomial bound with one episode per cluster -----------------------------------


def bb_episode() -> None:
    """Exact probability, under independent episodes with p = 0.10, that the beta-binomial
    profile bound computed on single-episode clusters falls below 0.10 (a wrong exclusion)."""
    out: dict[str, Any] = {"post_hoc": True, "p_true": 0.10, "n": {}}
    for n in (24, 45, 107, 294):
        m = np.ones(n)
        rate = 0.0
        for k in range(n + 1):
            s = np.zeros(n)
            s[:k] = 1.0
            if bb_profile_upper(s, m) < 0.10:
                rate += stats.binom.pmf(k, n, 0.10)
        out["n"][str(n)] = rate
    _write("bb_episode", out)


# --- B6: how much of the coding agent's model-day design effect is the between-model difference? --


def gh_stratified(n_boot: int = 20_000, seed: int = 0) -> None:
    """ANOVA ICC of the forecast-only indicator over the coding agent's model-days, pooled and with
    model as a fixed factor, and the 95th percentile of P(only SIT-forecast detects) from a day
    bootstrap stratified by model, beside the unstratified model-day bootstrap."""
    from experiments.dependence import kish, paired_episodes

    d = paired_episodes("results/production/ghcp/test/*/episodes.csv")
    d["model"] = d["run"].str.split("/").str[0]
    g = d.groupby(["model", "run"]).agg(s=("only_forecast", "sum"), m=("only_forecast", "size"))
    g = g.reset_index()
    s, m = g["s"].to_numpy(float), g["m"].to_numpy(float)
    n, k, n_models = m.sum(), len(m), g["model"].nunique()
    icc_pooled, deff_pooled = kish(s, m)
    rate = g.groupby("model").apply(lambda x: x["s"].sum() / x["m"].sum(), include_groups=False)
    msb = (m * (s / m - g["model"].map(rate).to_numpy()) ** 2).sum() / (k - n_models)
    msw = (s - s**2 / m).sum() / (n - k)
    m0 = (n - (m**2).sum() / n) / (k - 1)
    icc_fixed = float((msb - msw) / (msb + (m0 - 1) * msw))
    rng = np.random.default_rng(seed)
    groups = [x[["s", "m"]].to_numpy(float) for _, x in g.groupby("model")]
    strat = np.empty(n_boot)
    for b in range(n_boot):
        tot_s = tot_m = 0.0
        for arr in groups:
            idx = rng.integers(0, len(arr), size=len(arr))
            tot_s += arr[idx, 0].sum()
            tot_m += arr[idx, 1].sum()
        strat[b] = tot_s / tot_m
    idx = rng.integers(0, k, size=(n_boot, k))
    unstrat = s[idx].sum(1) / m[idx].sum(1)
    _write("gh_stratified", {
        "post_hoc": True, "episodes": int(n), "model_days": int(k),
        "forecast_only_by_model": {mdl: [int(x["s"].sum()), int(x["m"].sum())]
                                   for mdl, x in g.groupby("model")},
        "icc_pooled": icc_pooled, "design_effect_pooled": deff_pooled,
        "effective_n_pooled": float(n / deff_pooled),
        "icc_model_fixed_raw": icc_fixed,
        "bootstrap_upper95_stratified_by_model": float(np.quantile(strat, 0.95)),
        "bootstrap_upper95_model_day": float(np.quantile(unstrat, 0.95)),
        "days_per_model": {mdl: len(x) for mdl, x in g.groupby("model")},
    })  # fmt: skip


# --- B3: the significance claims that favour current-window thresholds, at cluster level ----------


def _signflip(d: np.ndarray, rng: np.random.Generator, n_max: int = 200_000) -> tuple[float, int]:
    """Two-sided sign-flip test of sum(d) = 0 over clusters: exact up to 20 nonzero clusters."""
    d = np.asarray(d, float)
    d = d[d != 0]
    k = len(d)
    if k == 0:
        return 1.0, 0
    obs = abs(d.sum())
    if k <= 20:
        signs = np.array(np.meshgrid(*[[-1.0, 1.0]] * k)).reshape(k, -1).T
        return float((np.abs(signs @ d) >= obs - 1e-12).mean()), k
    sg = rng.choice([-1.0, 1.0], size=(n_max, k))
    return float(((np.abs(sg @ d) >= obs - 1e-12).sum() + 1) / (n_max + 1)), k


def cluster_tests(seed: int = 0) -> None:
    """For each significant comparison the text relies on: the discordant counts, the episode-level
    exact McNemar p, and sign-flip p values with clusters of a UTC hour, a model and hour, a
    model-day (the production traces' run) and a calendar day."""
    rng = np.random.default_rng(seed)
    cases = [
        ("ghcp-15s-model-B static vs sit-forecast", "ghcp/test", "ghcp-Model-B", "static", "sit-forecast"),
        ("ghcp-15s-model-B sit-spread vs sit-forecast", "ghcp/test", "ghcp-Model-B", "sit-spread", "sit-forecast"),
        ("ghcp-15s-model-A sit-forecast vs sit-level", "ghcp/test", "ghcp-Model-A", "sit-forecast", "sit-level"),
        ("ghcp-60s static vs sit-forecast", "ghcp/test-w60", None, "static", "sit-forecast"),
        ("ghcp-60s sit-spread vs sit-forecast", "ghcp/test-w60", None, "sit-spread", "sit-forecast"),
        ("freeinference sit-forecast vs sit-spread", "freeinference/test", None, "sit-forecast", "sit-spread"),
    ]  # fmt: skip
    out: dict[str, Any] = {"post_hoc": True, "cases": {}}
    for label, sub, ds, a, b in cases:
        root = RES / "production" / sub
        files = sorted(root.glob("*/episodes.csv"))
        eps = pd.concat([pd.read_csv(f) for f in files], ignore_index=True)
        width = {f.parent.name: float(json.loads((f.parent / "meta.json").read_text()).get("width_s", 15.0))
                 for f in files if (f.parent / "meta.json").exists()}  # fmt: skip
        p = eps[(eps["rule"] == "track") & np.isclose(eps["alpha"], 0.05) & (eps["seed"] == 0)
                & eps["eligible"].astype(bool)]  # fmt: skip
        if ds:
            p = p[p["dataset"] == ds]
        piv = p.pivot_table(index=["dataset", "run_id", "onset"], columns="method",
                            values="early", aggfunc="first").reset_index()  # fmt: skip
        piv["day"] = piv["run_id"].astype(str).str.rsplit("/", n=1).str[-1]
        w = piv["dataset"].map(width).fillna(15.0)
        piv["hour"] = piv["day"] + "T" + (piv["onset"] * w // 3600).astype(int).astype(str)
        piv["model_hour"] = piv["dataset"] + "|" + piv["hour"]
        x, y = piv[a].astype(bool), piv[b].astype(bool)
        piv["oa"], piv["ob"] = (x & ~y).astype(int), (y & ~x).astype(int)
        oa, ob = int(piv["oa"].sum()), int(piv["ob"].sum())
        row: dict[str, Any] = {"only_" + a: oa, "only_" + b: ob,
                               "episode_mcnemar_p": float(min(1.0, 2 * stats.binom.cdf(min(oa, ob), oa + ob, 0.5)))}  # fmt: skip
        for cl in ("hour", "model_hour", "run_id", "day"):
            gg = piv.groupby(cl)[["oa", "ob"]].sum()
            pv, k = _signflip((gg["oa"] - gg["ob"]).to_numpy(), rng)
            row[f"signflip_p_{cl}"] = pv
            row[f"nonzero_clusters_{cl}"] = k
        out["cases"][label] = row
    _write("cluster_tests", out)


# --- B9: the twelve raw-spread pairings, Holm-corrected ---------------------------------------------


def spread_raw_holm() -> None:
    sr = pd.read_csv(RES / "production" / "spread_raw.csv")
    p = sr["mcnemar_p"].to_numpy(float)
    order = np.argsort(p)
    adj = np.empty_like(p)
    running = 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (len(p) - rank) * p[i]))
        adj[i] = running
    rows = []
    for (_, r), a in zip(sr.iterrows(), adj, strict=True):
        rows.append({"trace": r["trace"], "analysis": r["analysis"], "only_spread": int(r["only_spread"]),
                     "only_static": int(r["only_static"]), "p": float(r["mcnemar_p"]), "holm_p": float(a),
                     "spread_nominally_ahead": bool(r["only_spread"] > r["only_static"])})  # fmt: skip
    _write("spread_raw_holm", {"post_hoc": True, "analyses": len(rows),
                               "significant_after_holm": int((adj < 0.05).sum()),
                               "spread_nominally_ahead": int(sum(x["spread_nominally_ahead"] for x in rows)),
                               "rows": rows})  # fmt: skip


# --- D11: how far does FreeInference's completed-requests-only release look ahead? ---------------


def lookahead() -> None:
    """In the busiest FreeInference stratum's TEST weeks: the share of streaming requests with a
    first token whose completion falls in a later 300 s window than the one that counts their
    TTFT (the window holds them only because they later completed), and the median time from
    first token to completion. Windows are UTC-day aligned, as in the analysis."""
    from experiments.production import freeinference as fi

    rows = []
    for week in fi.TEST_WEEKS:
        raw = fi.read_week(week)
        raw = raw[(raw["model"] == "deepseek-v4-flash") & (raw["provider"] == "A")]
        if "stream" in raw:
            raw = raw[raw["stream"].fillna(False).astype(bool)]
        start = pd.to_numeric(raw["start_ms"], errors="coerce").to_numpy(float) / 1000.0
        ttft = pd.to_numeric(raw["ttft_ms"], errors="coerce").to_numpy(float) / 1000.0
        end = pd.to_numeric(raw["end_ms"], errors="coerce").to_numpy(float) / 1000.0
        ok = np.isfinite(start) & np.isfinite(ttft) & (ttft >= 0) & np.isfinite(end)
        rows.append(pd.DataFrame({"t_obs": (start + ttft)[ok], "t_end": end[ok]}))
    d = pd.concat(rows, ignore_index=True)
    w_obs = np.floor(d["t_obs"] / fi.WIDTH_S)
    w_end = np.floor(d["t_end"] / fi.WIDTH_S)
    _write("lookahead", {"post_hoc": True, "stratum": "fi-deepseek-v4-flash-A", "requests": len(d),
                         "share_completed_in_a_later_window": float((w_end > w_obs).mean()),
                         "median_first_token_to_end_s": float((d["t_end"] - d["t_obs"]).median())})  # fmt: skip


# --- D8: Campaign B's splits in recording order -----------------------------------------------------


def split_order() -> None:
    """When each Campaign B run was recorded, which TEST runs came before the repeated TRAIN run
    b-04, and the SLO with and without b-04 (the rule is the registered one: the 90th percentile of
    TRAIN-window p95)."""
    runs = load_campaign(CAMPAIGN_B, on_excluded="skip")
    sp = Splits.from_runs(runs, NAMES)
    start = {r.run_id: float(r.extra["t_load_start"]) for r in runs}
    split = {r.run_id: name for name in ("train", "cal_a", "cal_b", "test")
             for r in getattr(sp, name)}  # fmt: skip
    b04 = start["b-04"]
    before = sorted(rid for rid, t in start.items() if split.get(rid) == "test" and t < b04)
    without = [r for r in sp.train if r.run_id != "b-04"]
    _write("split_order", {
        "post_hoc": True,
        "recording_order": [rid for rid, _ in sorted(start.items(), key=lambda x: x[1])],
        "test_runs_recorded_before_b04": before,
        "slo_s_registered": slo_rule(sp.train),
        "slo_s_without_b04": slo_rule(without),
    })  # fmt: skip


# --- D10: the memory-bandwidth interferer's unit of work ------------------------------------------


def membw_timing(reps: int = 200) -> None:
    """Wall time of one busy iteration of each interferer kind on this host, with the operations
    of ``scripts/cpu_testbed/interferer.py`` (two copies of 64 MiB for memory bandwidth, a 96x96
    matrix product for CPU). The worker checks the clock only between iterations, so per 50 ms
    period it is busy for a whole number of iterations: the duty cycle moves in steps of one
    iteration and is rounded up. Host-dependent: the record names the CPU and the load."""
    import os
    import platform
    import time

    rng = np.random.default_rng(0)
    src = np.ones(8 * 1024 * 1024)
    dst = np.empty_like(src)
    t_mem = []
    for _ in range(reps):
        t = time.perf_counter()
        np.copyto(dst, src)
        np.copyto(src, dst)
        t_mem.append(time.perf_counter() - t)
    a, b = rng.standard_normal((96, 96)), rng.standard_normal((96, 96))
    t_cpu = []
    for _ in range(reps):
        t = time.perf_counter()
        a = a @ b
        a /= float(np.abs(a).max()) + 1e-12
        t_cpu.append(time.perf_counter() - t)
    cpu = next((ln.split(":", 1)[1].strip() for ln in Path("/proc/cpuinfo").read_text().splitlines()
                if ln.startswith("model name")), platform.processor())  # fmt: skip
    mem_ms = float(np.median(t_mem) * 1000)
    period_ms = 50.0
    commanded = 0.604  # the lowest intensity Campaign B commanded
    delivered = math.ceil(commanded * period_ms / mem_ms) * mem_ms / period_ms
    _write("membw_timing", {
        "post_hoc": True, "host_cpu": cpu, "nproc": os.cpu_count(), "load_avg": os.getloadavg()[0],
        "membw_iteration_ms_median": mem_ms,
        "membw_iteration_ms_range": [float(min(t_mem) * 1000), float(max(t_mem) * 1000)],
        "membw_duty_step_points": 100 * mem_ms / period_ms,
        "membw_commanded_0604_delivers": min(1.0, delivered),
        "cpu_iteration_ms_median": float(np.median(t_cpu) * 1000),
    })  # fmt: skip


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    fns = {"sensitivity": sensitivity, "production": production, "matched-config": matched_config,
           "testbed": testbed, "lead": lead, "day-concentration": day_concentration,
           "bb-episode": bb_episode, "gh-stratified": gh_stratified,
           "cluster-tests": cluster_tests, "spread-raw-holm": spread_raw_holm,
           "lookahead": lookahead, "split-order": split_order, "membw-timing": membw_timing}  # fmt: skip
    ap.add_argument("check", choices=sorted(fns))
    fns[ap.parse_args().check]()


if __name__ == "__main__":
    main()
