"""Report generators of the platform's experiments: their arithmetic on records with known
answers (E1's per-arm table; TailLatencyBreach's false-positive rates)."""

from __future__ import annotations

import importlib.util
import json
import math
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def _load(path: str, name: str):  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location(name, REPO / path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_e1_report_tables_every_episode_and_compares_within_blocks(tmp_path: Path) -> None:
    rep = _load("scripts/experiments/e1_report.py", "e1_report")
    rows, eps = [], []
    for b, shift in (("B1", 0), ("B2", 2)):
        for arm, bad, mit in (("A0", 9, None), ("A1", 7, 300.0), ("A2", 5, 200.0), ("A3", 4, None)):
            name = f"{b}-{arm}"
            rows.append({"episode": name, "arm": arm, "steady_before": True, "requests": 700,
                         "bad_ttft": bad + shift, "bad_availability": 0,
                         "seconds_to_mitigation": mit, "tail_latency_breach": True,
                         "sit_warning": arm in ("A2", "A3"), "sit_warnings_in_quiet": int(arm == "A2"),
                         "window_p95_ttft": []})  # fmt: skip
            eps.append({"name": name, "host_load": [[0, 1.0], [10, 2.5]]})
    (tmp_path / "summary.json").write_text(json.dumps(rows))
    (tmp_path / "episodes.jsonl").write_text("".join(json.dumps(e) + "\n" for e in eps))
    text, data = rep.build(tmp_path)
    a = data["arms"]
    assert a["A0"]["bad_ttft_mean"] == 10 and a["A0"]["bad_ttft_range"] == [9, 11]
    assert a["A0"]["mitigated"] == 0 and a["A0"]["seconds_to_mitigation_mean"] is None
    assert a["A1"]["mitigated"] == 2 and a["A1"]["seconds_to_mitigation_mean"] == 300
    assert a["A3"]["mitigated"] == 0  # never mitigated: no time is invented
    assert a["A2"]["sit_warnings_in_quiet"] == 2
    diffs = {(d["block"], d["comparison"]): d["bad_ttft"] for d in data["within_block"]}
    assert diffs == {("B1", "A2 - A1"): -2, ("B1", "A3 - A1"): -3,
                     ("B2", "A2 - A1"): -2, ("B2", "A3 - A1"): -3}  # fmt: skip
    assert text.count("| B") >= 8 and "2.5" in text  # every episode, with its host load


def test_tail_breach_false_positive_rates_are_exact_binomial_tails() -> None:
    fp = _load("experiments/tail_breach_false_positives.py", "tail_breach_fp")
    assert [fp.rank(n) for n in (20, 50, 100)] == [19, 47, 95]
    rows = {(r["n"], r["exceedance"]): r for r in fp.rows()}
    r = rows[(20, 0.05)]
    assert r["slow_needed"] == 2
    expect = 1 - 0.95**20 - 20 * 0.05 * 0.95**19  # P(at least 2 of 20 slow)
    assert math.isclose(r["p_window"], expect, rel_tol=1e-12)
    assert math.isclose(r["p_two_windows"], expect**2, rel_tol=1e-12)
    assert rows[(100, 0.01)]["p_window"] < 0.002 < rows[(100, 0.05)]["p_window"]
