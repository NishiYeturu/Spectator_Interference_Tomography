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
