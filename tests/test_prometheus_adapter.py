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
    bad = _scrape([1, 2, 3, 4, 5], 1.0).replace('le="2.5"', 'le="3.0"')
    with pytest.raises(ValueError):
        w.scrape(40.0, bad)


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


def test_backward_times_mixed_layouts_and_inconsistent_counts_are_refused() -> None:
    hw = HistogramWindower(M)
    hw.scrape(100.0, _text([1, 2, 3, 4, 5], 1.0))
    with pytest.raises(ValueError, match="not after"):
        hw.scrape(50.0, _text([2, 4, 6, 8, 10], 2.0))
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
