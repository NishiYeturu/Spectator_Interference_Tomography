import math

import numpy as np
import pytest

from sit.adapters.prometheus import HistogramWindower, histogram_quantile, parse_histogram

M = "vllm:time_to_first_token_seconds"


def _scrape(counts: list[float], total: float, model: str = "m") -> str:
    edges = ["0.1", "0.5", "1.0", "2.5", "+Inf"]
    lines = [f"# HELP {M} Time to first token.", f"# TYPE {M} histogram"]
    for e, c in zip(edges, counts, strict=True):
        lines.append(f'{M}_bucket{{le="{e}",model_name="{model}"}} {c}')
    lines.append(f'{M}_sum{{model_name="{model}"}} {total}')
    lines.append(f'{M}_count{{model_name="{model}"}} {counts[-1]}')
    lines.append('other_metric{a="b"} 1')
    return "\n".join(lines) + "\n"


def test_parse_and_quantile_match_promql_rules() -> None:
    h = parse_histogram(_scrape([10, 50, 90, 100, 100], 60.0), M)
    np.testing.assert_array_equal(h.upper[:-1], [0.1, 0.5, 1.0, 2.5])
    assert math.isinf(h.upper[-1]) and h.count == 100 and h.total == 60.0
    # rank 50 falls at the top of the (0.1, 0.5] bucket
    assert histogram_quantile(0.5, h.upper, h.cumulative) == pytest.approx(0.5)
    # rank 95 lies in (1.0, 2.5]: 1.0 + 1.5 * (95 - 90) / 10
    assert histogram_quantile(0.95, h.upper, h.cumulative) == pytest.approx(1.75)
    # rank 5 in the first bucket: 0 + 0.1 * 5/10
    assert histogram_quantile(0.05, h.upper, h.cumulative) == pytest.approx(0.05)


def test_quantile_in_inf_bucket_and_edge_cases() -> None:
    up = [1.0, math.inf]
    assert histogram_quantile(0.99, up, [50, 100]) == 1.0
    assert math.isnan(histogram_quantile(0.5, up, [0, 0]))
    assert histogram_quantile(0.5, [1.0, 2.0, math.inf], [0, 0, 10]) == 2.0
    assert math.isnan(histogram_quantile(0.5, [math.inf], [5]))
    with pytest.raises(ValueError):
        histogram_quantile(1.5, up, [1, 2])


def test_label_selection_and_aggregation() -> None:
    text = _scrape([1, 2, 3, 4, 5], 1.0, "a") + _scrape([1, 1, 1, 1, 1], 2.0, "b")
    both = parse_histogram(text, M)
    assert both.count == 6
    only_a = parse_histogram(text, M, select=lambda lab: lab.get("model_name") == "a")
    assert only_a.count == 5
    with pytest.raises(KeyError):
        parse_histogram(text, "missing_metric")
    with pytest.raises(ValueError):
        parse_histogram(f'{M}_bucket{{le="1"}} 3\n', M)


def test_windower_differences_scrapes_and_handles_reset() -> None:
    w = HistogramWindower(M)
    assert w.scrape(0.0, _scrape([10, 50, 90, 100, 100], 60.0)) is None
    s = w.scrape(10.0, _scrape([20, 100, 180, 200, 200], 130.0))
    assert s is not None and s.n == 100 and s.t_start == 0.0 and s.index == 0
    assert s.mean == pytest.approx(0.7)
    assert s.quantile(0.95) == pytest.approx(1.75)
    reset = w.scrape(20.0, _scrape([5, 10, 10, 10, 10], 3.0))
    assert reset is not None and reset.n == 10 and reset.index == 1
    empty = w.scrape(30.0, _scrape([5, 10, 10, 10, 10], 3.0))
    assert empty is not None and empty.n == 0 and math.isnan(empty.mean)
    bad = _scrape([10, 20, 30, 40, 50], 60.0).replace('le="2.5"', 'le="3.0"')
    with pytest.raises(ValueError, match="layout"):  # a layout change without a restart
        w.scrape(40.0, bad)
    # Review C11: a restart (here the counters fell) may bring a new layout; it is adopted.
    upgraded = w.scrape(50.0, _scrape([1, 2, 3, 4, 5], 1.0).replace('le="2.5"', 'le="3.0"'))
    assert upgraded is not None and upgraded.n == 5 and w.layout_changes == 1


# --- found by the remediation's reliability audit ---------------------------------------------


def _text(cum: list[float], total: float, start: float | None = None) -> str:
    edges = ["0.1", "0.5", "1.0", "2.5", "+Inf"]
    lines = [f'{M}_bucket{{le="{e}"}} {c}' for e, c in zip(edges, cum, strict=True)]
    lines += [f"{M}_sum {total}", f"{M}_count {cum[-1]}"]
    if start is not None:
        lines.append(f"process_start_time_seconds {start}")
    return "\n".join(lines) + "\n"


def test_a_restart_with_a_higher_count_is_detected_from_buckets_or_start_time() -> None:
    before, after = [900, 950, 980, 995, 1000], [0, 10, 300, 1100, 1200]
    hw = HistogramWindower(M)
    hw.scrape(0.0, _text(before, 150.0))
    w = hw.scrape(15.0, _text(after, 1500.0))  # _count rose, but buckets fell: a reset
    assert w is not None and w.n == 1200 and hw.resets == 1
    # Even with every counter higher, a changed process start time reveals the restart.
    hw = HistogramWindower(M)
    hw.scrape(0.0, _text([1, 2, 3, 4, 5], 1.0, start=100.0))
    w = hw.scrape(15.0, _text([10, 20, 30, 40, 50], 30.0, start=200.0))
    assert w is not None and w.n == 50 and hw.resets == 1


def test_a_missed_scrape_yields_empty_windows_and_consecutive_indices() -> None:
    hw = HistogramWindower(M, width=15.0)
    cum = np.zeros(5)
    out = []
    for t in (0.0, 15.0, 45.0, 60.0):
        cum = cum + np.array([10, 20, 30, 40, 50]) * (2 if t == 45.0 else 1)
        out += hw.scrape_windows(t, _text(cum.tolist(), 10.0 * cum[-1]))
    assert [w.index for w in out] == [0, 1, 2, 3]
    assert [w.n for w in out] == [50, 0, 100, 50] and hw.missed_intervals == 1
    assert [w.t_start for w in out] == [0.0, 15.0, 30.0, 45.0]
    with pytest.raises(ValueError, match="scrape_windows"):  # the one-window API refuses a gap
        h2 = HistogramWindower(M, width=15.0)
        h2.scrape(0.0, _text([1, 2, 3, 4, 5], 1.0))
        h2.scrape(45.0, _text([2, 4, 6, 8, 10], 2.0))


def test_a_backward_time_rebaselines_and_mixed_layouts_or_bad_counts_are_refused() -> None:
    hw = HistogramWindower(M)
    hw.scrape(100.0, _text([1, 2, 3, 4, 5], 1.0))
    # Review C9: a time that does not increase is adopted as the new baseline without a window
    # (refusing it made every scrape fail until the clock caught up, then one huge window).
    assert hw.scrape(50.0, _text([2, 4, 6, 8, 10], 2.0)) is None and hw.rebaselines == 1
    w = hw.scrape(65.0, _text([3, 6, 9, 12, 15], 3.0))
    assert w is not None and w.n == 5  # paired with the re-baselined scrape
    mixed = (f'{M}_bucket{{le="0.1",pod="a"}} 50\n{M}_bucket{{le="1.0",pod="a"}} 100\n'
             f'{M}_bucket{{le="+Inf",pod="a"}} 100\n{M}_sum{{pod="a"}} 20\n{M}_count{{pod="a"}} 100\n'
             f'{M}_bucket{{le="0.5",pod="b"}} 0\n{M}_bucket{{le="+Inf",pod="b"}} 100\n'
             f'{M}_sum{{pod="b"}} 300\n{M}_count{{pod="b"}} 100\n')  # fmt: skip
    with pytest.raises(ValueError, match="decrease"):
        parse_histogram(mixed, M)
    bad_count = _text([1, 2, 3, 4, 5], 1.0).replace(f"{M}_count 5", f"{M}_count 7")
    with pytest.raises(ValueError, match="_count"):
        parse_histogram(bad_count, M)


def test_one_damaged_scrape_costs_one_window_not_two() -> None:
    hw = HistogramWindower(M)
    hw.scrape(0.0, _text([1, 2, 3, 4, 5], 1.0))
    damaged = f'{M}_bucket{{le="0.1"}} 2\n{M}_bucket{{le="+Inf"}} 10\n{M}_sum 2\n{M}_count 10\n'
    with pytest.raises(ValueError):
        hw.scrape(15.0, damaged)
    w = hw.scrape(30.0, _text([3, 6, 9, 12, 15], 3.0))  # pairs with the last good scrape
    assert w is not None and w.n == 10


# --- review C (adversarial robustness of the library): findings C4-C6 and C8-C11 --------------


def _pods(a: list[float], sa: float, b: list[float], sb: float, starts: str = "") -> str:
    edges = ["0.1", "0.5", "1.0", "2.5", "+Inf"]
    lines = []
    for pod, cum, total in (("a", a, sa), ("b", b, sb)):
        lines += [
            f'{M}_bucket{{le="{e}",pod="{pod}"}} {c}' for e, c in zip(edges, cum, strict=True)
        ]
        lines += [f'{M}_sum{{pod="{pod}"}} {total}', f'{M}_count{{pod="{pod}"}} {cum[-1]}']
    return "\n".join(lines) + "\n" + starts


def test_a_restart_of_one_summed_series_does_not_dump_the_others_lifetime() -> None:
    # C4: the reset is detected per series, and each series' increase is summed.
    hw = HistogramWindower(M, width=15.0)
    a0, b0 = [600_000, 900_000, 980_000, 999_000, 1_000_000], [1000, 1800, 1950, 1990, 2000]
    hw.scrape_windows(0.0, _pods(a0, 300_000.0, b0, 700.0))
    a1 = [c + 100 for c in a0]  # pod a: 100 more requests, all under 0.1 s
    (w,) = hw.scrape_windows(15.0, _pods(a1, 300_010.0, [6, 9, 10, 10, 10], 2.0))  # b restarted
    assert w.n == 110 and hw.resets == 1
    assert w.mean == pytest.approx(12.0 / 110)
    assert w.quantile(0.5) < 0.1


def test_start_times_belong_to_the_series_whose_labels_they_carry() -> None:
    # C4: another process's restart in the same text is not a reset of the selected one ...
    per = np.array([150.0, 190, 198, 200, 200])
    hw = HistogramWindower(M, select=lambda lab: lab.get("pod") == "a")
    starts0 = 'process_start_time_seconds{pod="b"} 100\nprocess_start_time_seconds{pod="a"} 50\n'
    hw.scrape(0.0, _pods((per * 1000).tolist(), 4e4, (per * 50).tolist(), 10.0, starts0))
    starts1 = 'process_start_time_seconds{pod="b"} 900\nprocess_start_time_seconds{pod="a"} 50\n'
    w = hw.scrape(15.0, _pods((per * 1001).tolist(), 4e4 + 40, per.tolist(), 0.2, starts1))
    assert w is not None and w.n == 200 and hw.resets == 0
    # ... while an unlabelled start time (one server) belongs to every series, so a restart whose
    # counters all grew is still detected when the series are selected by another label.
    one = HistogramWindower(M, select=lambda lab: lab.get("model_name") == "m")
    one.scrape(0.0, _scrape([1, 2, 3, 4, 5], 1.0) + "process_start_time_seconds 100\n")
    w = one.scrape(15.0, _scrape([10, 20, 30, 40, 50], 30.0) + "process_start_time_seconds 200\n")
    assert w is not None and w.n == 50 and one.resets == 1


def test_a_series_seen_for_the_first_time_is_a_baseline() -> None:
    hw = HistogramWindower(M)
    hw.scrape(0.0, _scrape([10, 50, 90, 100, 100], 60.0, "a"))
    both = _scrape([20, 100, 180, 200, 200], 120.0, "a") + _scrape([5, 5, 5, 5, 5], 1.0, "b")
    w = hw.scrape(15.0, both)  # model b's 5 earlier requests cannot be placed in time
    assert w is not None and w.n == 100 and hw.new_series == 1


def test_a_missed_scrape_through_scrape_changes_nothing_and_the_detector_continues() -> None:
    # C5: scrape() refuses a multi-interval scrape before any change; scrape_windows takes it.
    from sit.calibrate import FixedThreshold
    from sit.detector import Detector
    from sit.features import FeatureConfig
    from sit.models import SpreadEWMA

    hw = HistogramWindower(M, width=15.0)
    det = Detector(SpreadEWMA(FeatureConfig(slo=1.0, n_min=5)), FixedThreshold(10.0), slo=1.0,
                   n_min=5, horizon=2)  # fmt: skip
    cum = np.array([10.0, 20, 30, 40, 50])
    hw.scrape(0.0, _text(cum.tolist(), 25.0))
    det.update(hw.scrape(15.0, _text((cum * 2).tolist(), 50.0)))  # window 0
    late = _text((cum * 4).tolist(), 100.0)
    with pytest.raises(ValueError, match="scrape_windows"):
        hw.scrape(45.0, late)
    assert (hw._index, hw.missed_intervals, hw._prev_t) == (1, 0, 15.0)
    ws = hw.scrape_windows(45.0, late)
    assert [(w.index, w.n) for w in ws] == [(1, 0), (2, 100)]
    for w in ws:
        det.update(w)
    nxt = hw.scrape(60.0, _text((cum * 5).tolist(), 125.0))
    assert nxt is not None and nxt.index == 3 and nxt.n == 50
    det.update(nxt)


def test_a_huge_forward_jump_is_refused_quickly_with_the_state_unchanged() -> None:
    # C6: a clock step forward (or milliseconds) no longer builds one window per interval.
    import time

    hw = HistogramWindower(M, width=15.0, max_missed=1000)
    hw.scrape_windows(0.0, _text([1, 2, 3, 4, 5], 1.0))
    hw.scrape_windows(15.0, _text([2, 4, 6, 8, 10], 2.0))
    t = time.perf_counter()
    with pytest.raises(ValueError, match="max_missed"):
        hw.scrape_windows(1.7e9, _text([3, 6, 9, 12, 15], 3.0))
    assert time.perf_counter() - t < 1.0
    assert (hw._index, hw.missed_intervals, hw._prev_t) == (1, 0, 15.0)
    h2 = HistogramWindower(M, width=15.0)  # the default bound applies too
    h2.scrape_windows(0.0, _text([1, 2, 3, 4, 5], 1.0))
    with pytest.raises(ValueError, match="max_missed"):
        h2.scrape_windows(1.7e12, _text([2, 4, 6, 8, 10], 2.0))
    hw.rebaseline(1.7e9, _text([3, 6, 9, 12, 15], 3.0))  # the caller's recovery
    (w,) = hw.scrape_windows(1.7e9 + 15.0, _text([4, 8, 12, 16, 20], 4.0))
    assert w.index == 1 and w.n == 5 and hw.rebaselines == 1
    with pytest.raises(ValueError, match="max_missed"):
        HistogramWindower(M, max_missed=-1)


@pytest.mark.parametrize("bad", ["NaN", "-3", "+Inf"])
@pytest.mark.parametrize("where", ["bucket", "sum", "count"])
def test_non_finite_or_negative_values_are_refused_and_cost_one_window(
    bad: str, where: str
) -> None:
    # C8: NaN passed the old validation, became the baseline and spoiled the next window too.
    base, good = [900, 980, 1000, 1000, 1000], [1080, 1176, 1200, 1200, 1200]
    text = _text([990, 1050, 1100, 1100, 1100], 110.0)
    target = {"bucket": f'{M}_bucket{{le="0.5"}} 1050', "sum": f"{M}_sum 110.0",
              "count": f"{M}_count 1100"}[where]  # fmt: skip
    damaged = text.replace(target, target.rsplit(" ", 1)[0] + " " + bad)
    assert damaged != text
    with pytest.raises(ValueError):
        parse_histogram(damaged, M)
    hw = HistogramWindower(M)
    hw.scrape(0.0, _text(base, 100.0))
    with pytest.raises(ValueError):
        hw.scrape(15.0, damaged)
    w = hw.scrape(30.0, _text(good, 120.0))
    assert w is not None and w.n == 200 and all(math.isfinite(x) for x in w.q)


def test_an_increase_that_is_not_a_histogram_is_refused() -> None:
    hw = HistogramWindower(M)
    hw.scrape(0.0, _text([10, 20, 30, 40, 50], 10.0))
    with pytest.raises(ValueError, match="not a valid histogram"):
        hw.scrape(15.0, _text([20, 21, 31, 41, 51], 12.0))  # 10 new below 0.1 s, 1 below 0.5 s
    w = hw.scrape(30.0, _text([20, 30, 40, 50, 60], 14.0))
    assert w is not None and w.n == 10


def test_a_backward_clock_step_costs_one_interval_not_a_huge_window() -> None:
    # C9: after a step back of an hour, no scrape is refused and no window holds the hour.
    per = np.array([150.0, 190, 198, 200, 200])
    hw = HistogramWindower(M, width=15.0)
    wall, out = 1_000_000.0, []
    for k in range(1, 301):
        if k == 21:
            wall -= 3600.0
        wall += 15.0
        out += hw.scrape_windows(wall, _text((per * k).tolist(), 0.2 * 200 * k))
    assert hw.rebaselines == 1 and max(w.n for w in out) == 200
    assert [w.index for w in out] == list(range(len(out))) and len(out) == 298


def test_scrape_jitter_does_not_move_the_index_ahead_of_time() -> None:
    # C10: slots are anchored to the first scrape; a late scrape is not followed by an extra one.
    per = np.array([150.0, 190, 198, 200, 200])
    hw = HistogramWindower(M, width=15.0)
    times = [15.0 * i + (8.0 if i % 10 == 5 else 0.0) for i in range(41)]
    out = []
    for j, t in enumerate(times):
        out += hw.scrape_windows(t, _text((per * (j + 1)).tolist(), 40.0 * (j + 1)))
    assert len(out) == 40 and out[-1].index == 39 and hw.skipped_scrapes == 4
    assert sum(w.n for w in out) == 200 * 40
    assert [w.t_start for w in out] == [15.0 * i for i in range(40)]


def test_a_restart_with_a_new_bucket_layout_is_adopted() -> None:
    # C11: an upgrade restart (new start time, new buckets) was refused for ever.
    old = ["0.1", "0.5", "1.0", "2.5", "+Inf"]
    new = ["0.05", "0.1", "0.25", "0.5", "1.0", "2.5", "5.0", "+Inf"]

    def text(edges: list[str], cum: list[float], total: float, start: float | None) -> str:
        lines = [f'{M}_bucket{{le="{e}"}} {c}' for e, c in zip(edges, cum, strict=True)]
        lines += [f"{M}_sum {total}", f"{M}_count {cum[-1]}"]
        if start is not None:
            lines.append(f"process_start_time_seconds {start}")
        return "\n".join(lines) + "\n"

    hw = HistogramWindower(M, width=15.0)
    hw.scrape_windows(0.0, text(old, [10, 50, 90, 100, 100], 60.0, 100.0))
    hw.scrape_windows(15.0, text(old, [20, 100, 180, 200, 200], 120.0, 100.0))
    out = []
    for i in range(1, 41):
        cum = (np.array([5, 10, 20, 30, 40, 48, 50, 50]) * i).tolist()
        out += hw.scrape_windows(15.0 + 15 * i, text(new, cum, 10.0 * i, 900.0))
    assert len(out) == 40 and hw.layout_changes == 1 and hw.resets == 1
    assert out[0].n == 50 and all(w.n == 50 for w in out)
    # Without a detectable restart a layout change is refused; rebaseline adopts it.
    hw2 = HistogramWindower(M)
    hw2.scrape(0.0, _text([1, 2, 3, 4, 5], 1.0))
    grown = text(new, [1, 2, 3, 4, 5, 6, 7, 8], 2.0, None)  # every counter grew, no start time
    with pytest.raises(ValueError, match="rebaseline"):
        hw2.scrape(15.0, grown)
    hw2.rebaseline(15.0, grown)
    w = hw2.scrape(30.0, text(new, [2, 4, 6, 8, 10, 12, 14, 16], 4.0, None))
    assert w is not None and w.n == 8 and hw2.rebaselines == 1
