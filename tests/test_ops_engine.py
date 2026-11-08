"""Streaming-engine invariants, checked with Hypothesis-drawn workloads (directive Part 4).

* replayed inputs give the same decisions (determinism);
* per-window counts equal a simple reference model of the counting rules;
* duplicates never change a window; late events never change a closed window;
* reordering inside a window does not change it;
* no future observation influences an earlier output (prefix closure);
* a checkpoint taken anywhere and restored continues exactly (with the SIT detector too);
* every delayed label refers to the window ``horizon`` windows back and agrees with the detector;
* a failing detector degrades visibly (DetectorFailed) and the stream keeps being monitored.
"""

from __future__ import annotations

import math
import pickle
import random

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from ops_helpers import T0, fitted_detector, reference_counts, run, windows, workload

from sit.ops.engine import Engine, EngineConfig, EngineError, LabelRecord, WindowRecord
from sit.ops.events import Event, Phase
from sit.ops.replay import output_digest
from sit.ops.slo import parse_slo_config

CFG = EngineConfig(width_s=10.0, allowed_lateness_s=5.0, request_timeout_s=120.0,
                   dedup_retention_s=150.0, t0=0.0)  # fmt: skip
SLOS = parse_slo_config({"apiVersion": "sit/v1", "kind": "SLOConfig", "revision": "t", "slos": [
    {"name": "avail", "sli": {"type": "availability"}, "objective": 0.99,
     "alerting": {"min_events": 3, "rules": [{"long": "1m", "short": "10s", "burn_rate": 2,
                                              "severity": "page"}]}},
    {"name": "ttft", "sli": {"type": "latency", "metric": "ttft", "threshold": "1s"},
     "objective": 0.9, "alerting": {"min_events": 3, "rules": [
         {"long": "2m", "short": "20s", "burn_rate": 2, "severity": "page"}]}}]})  # fmt: skip
SETTINGS = settings(max_examples=40, deadline=None, suppress_health_check=[HealthCheck.too_slow])
seeds = st.integers(min_value=0, max_value=10_000)


def _engine(det: bool = False) -> Engine:
    return Engine(CFG, SLOS, {"chat/*": _DET} if det else None)


_DET = fitted_detector()


def _window_key(w: WindowRecord) -> tuple:  # everything a window says, as comparable values
    return (w.stream, w.index, tuple(sorted(w.counts.items())),
            tuple((m, n, tuple(round(x, 12) if math.isfinite(x) else -1 for x in q))
                  for m, (n, q) in sorted(w.latency.items())),
            tuple(sorted(w.slo.items())), w.inflight, w.queued, w.ttft_missing,
            w.arrival_missing, w.output_tokens)  # fmt: skip


@SETTINGS
@given(seeds)
def test_replay_is_deterministic(seed: int) -> None:
    inputs = workload(seed)
    a = run(_engine(det=True), inputs)
    b = run(_engine(det=True), inputs)
    assert output_digest(a) == output_digest(b)
    assert any(isinstance(o, WindowRecord) for o in a)


@SETTINGS
@given(seeds)
def test_window_counts_match_the_reference_model(seed: int) -> None:
    inputs = workload(seed, p_dup=0.2, p_drop_terminal=0.1, max_delay_s=15.0)
    got: dict[tuple[str, int], dict[str, int]] = {}
    for w in windows(run(_engine(), inputs)):
        nz = {k: v for k, v in w.counts.items() if v}
        if nz:
            got[(w.stream, w.index)] = nz
    assert got == reference_counts(inputs, CFG)


@SETTINGS
@given(seeds)
def test_each_request_is_counted_at_most_once(seed: int) -> None:
    inputs = workload(seed, p_dup=0.3)
    ids = {(e.stream, e.request_id) for kind, data in inputs if kind == "events" for e in data}
    total = sum(sum(w.counts.values()) for w in windows(run(_engine(), inputs)))
    assert total <= len(ids)


@SETTINGS
@given(seeds)
def test_exact_duplicates_change_no_window(seed: int) -> None:
    base = workload(seed, p_dup=0.0)
    rng = random.Random(seed)
    dup: list = []
    for kind, data in base:
        dup.append((kind, data))
        if kind == "events" and rng.random() < 0.5:
            dup.append(("events", [e for e in data if rng.random() < 0.7]))  # resend some
    a = [_window_key(w) for w in windows(run(_engine(), base))]
    b = [_window_key(w) for w in windows(run(_engine(), dup))]
    assert a == b


@SETTINGS
@given(seeds)
def test_order_within_a_delivery_batch_does_not_matter(seed: int) -> None:
    base = workload(seed, max_delay_s=0.0, p_dup=0.0)
    rng = random.Random(seed)
    shuffled = [(k, rng.sample(d, len(d)) if k == "events" else d) for k, d in base]
    a = [_window_key(w) for w in windows(run(_engine(), base))]
    b = [_window_key(w) for w in windows(run(_engine(), shuffled))]
    assert a == b


@SETTINGS
@given(seeds, st.floats(min_value=0.1, max_value=0.9))
def test_no_future_input_changes_an_earlier_output(seed: int, frac: float) -> None:
    inputs = workload(seed)
    cut = int(len(inputs) * frac)
    full = run(_engine(det=True), inputs)
    prefix = run(_engine(det=True), inputs[:cut])
    assert output_digest(full[: len(prefix)]) == output_digest(prefix)


@SETTINGS
@given(seeds)
def test_late_events_never_touch_closed_windows(seed: int) -> None:
    inputs = workload(seed, n=40)
    eng = _engine()
    first = run(eng, inputs)
    closed = {(w.stream, w.index) for w in windows(first)}
    late = [Event("chat/a", f"late{i}", Phase.COMPLETED, T0 + 5.0 * i) for i in range(20)]
    res = eng.ingest(late)
    assert res["late"] == 20 and res["applied"] == 0
    after = windows(eng.advance(eng.clock + 100))
    assert not {(w.stream, w.index) for w in after} & closed


@settings(max_examples=25, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(seeds, st.floats(min_value=0.05, max_value=0.95))
def test_checkpoint_anywhere_then_continue_is_exact(seed: int, frac: float) -> None:
    inputs = workload(seed, slow_from=150.0)
    cut = int(len(inputs) * frac)
    straight = run(_engine(det=True), inputs)
    e1 = _engine(det=True)
    out = run(e1, inputs[:cut])
    e2 = pickle.loads(pickle.dumps(e1, protocol=5))  # what save_state writes
    out += run(e2, inputs[cut:])
    assert output_digest(out) == output_digest(straight)


def test_checkpoint_through_the_state_file_and_allowlist(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from sit.ops.state import load_state, save_state

    inputs = workload(3, slow_from=150.0)
    straight = run(_engine(det=True), inputs)
    e1 = _engine(det=True)
    out = run(e1, inputs[:200])
    path = save_state(e1, tmp_path, seq=200, key=b"k" * 32)
    e2, header = load_state(path, key=b"k" * 32)
    assert header["seq"] == 200 and header["schema"] == 1
    out += run(e2, inputs[200:])
    assert output_digest(out) == output_digest(straight)


@SETTINGS
@given(seeds)
def test_labels_refer_to_the_right_window_and_match_the_detector(seed: int) -> None:
    eng = _engine(det=True)
    outs = run(eng, workload(seed, n=200, slow_from=200.0))
    labels = [o for o in outs if isinstance(o, LabelRecord)]
    byw = {(w.stream, w.index): w for w in windows(outs)}
    h = _DET.horizon
    for lab in labels:
        assert lab.available_at - lab.index == h
        assert (lab.stream, lab.index) in byw and (lab.stream, lab.available_at) in byw
    for s in eng.streams.values():
        if s.detector is not None:
            normal = sum(1 for lab in labels if lab.stream == s.name and lab.label == "normal")
            assert normal == s.detector.stats.feedback_normal


def test_a_failing_detector_degrades_visibly() -> None:
    eng = _engine(det=True)
    inputs = workload(5, n=60)
    run(eng, inputs[:100])
    st0 = eng.streams["chat/a"]
    assert st0.detector is not None
    st0.detector._last_index = -10  # the next window will be refused as out of order
    outs = run(eng, inputs[100:])
    assert st0.detector is None and st0.detector_error and eng.detector_failures == 1
    fired = [o for o in outs if getattr(o, "name", "") == "DetectorFailed" and o.to == "firing"]
    assert fired and windows(outs)  # alerted, and windows kept closing


def test_watermark_and_window_rules() -> None:
    eng = _engine()
    eng.ingest([Event("chat/a", "x", Phase.ARRIVED, T0), Event("chat/a", "x", Phase.COMPLETED,
                                                               T0 + 3)])  # fmt: skip
    k = math.floor(T0 / 10)
    # the window holding the first event's time minus the lateness is the first open one
    early = windows(eng.advance(T0 + 14.9))
    assert [w.index for w in early] == [k - 1]  # [T0, T0+10) closes at its end + 5 s lateness
    w = windows(eng.advance(T0 + 15.0))
    assert [x.index for x in w] == [k] and w[0].counts["ok"] == 1 and w[0].latency["e2e"][0] == 1
    assert eng.advance(T0 + 1.0) == []  # the clock never moves back
    assert eng.ingest([Event("chat/a", "y", Phase.COMPLETED, T0 + 9)])["late"] == 1


def test_clock_in_the_wrong_unit_is_refused_without_changes() -> None:
    eng = _engine()
    eng.advance(T0)
    before = (eng.next_k, eng.clock)
    with pytest.raises(EngineError, match="right unit"):
        eng.advance(T0 * 1000)
    assert (eng.next_k, eng.clock) == before


def test_future_events_and_stream_limits() -> None:
    eng = Engine(EngineConfig(width_s=10.0, request_timeout_s=60, dedup_retention_s=60,
                              max_future_s=30.0, max_streams=1, stream_patterns=("chat/*",)))  # fmt: skip
    eng.advance(T0)
    r = eng.ingest([Event("chat/a", "1", Phase.ARRIVED, T0 + 100),
                    Event("other/x", "2", Phase.ARRIVED, T0),
                    Event("chat/a", "3", Phase.ARRIVED, T0),
                    Event("chat/b", "4", Phase.ARRIVED, T0)])  # fmt: skip
    assert (r["future"], r["unknown_stream"], r["applied"], r["stream_limit"]) == (1, 1, 1, 1)


def _at(outs: list, t: float) -> WindowRecord:
    k = math.floor(t / 10)
    return next(w for w in windows(outs) if w.index == k)


def test_missing_terminal_becomes_missing_not_good() -> None:
    eng = _engine()
    eng.ingest([Event("chat/a", "x", Phase.ARRIVED, T0, streaming=True)])
    outs = windows(eng.advance(T0 + 200))
    miss = [w for w in outs if w.counts["missing"]]
    assert len(miss) == 1 and miss[0].index == math.floor((T0 + 120) / 10)
    assert miss[0].slo["avail"] == (0, 0, 1, 0)  # good, bad, missing, excluded


def test_completed_without_first_token_is_missing_for_ttft() -> None:
    eng = _engine()
    eng.ingest([Event("chat/a", "x", Phase.ARRIVED, T0, streaming=True),
                Event("chat/a", "x", Phase.COMPLETED, T0 + 1)])  # fmt: skip
    w = _at(eng.advance(T0 + 30), T0 + 1)
    assert w.ttft_missing == 1 and w.slo["ttft"] == (0, 0, 1, 0) and w.slo["avail"][0] == 1


def test_inflight_and_queue_depth_at_window_end() -> None:
    eng = _engine()
    eng.ingest([Event("chat/a", "a", Phase.ARRIVED, T0 + 1),
                Event("chat/a", "b", Phase.ARRIVED, T0 + 2),
                Event("chat/a", "b", Phase.STARTED, T0 + 3)])  # fmt: skip
    w = _at(eng.advance(T0 + 16), T0 + 1)
    assert (w.inflight, w.queued) == (2, 1)


def test_reconfigure_keeps_unchanged_slos_and_refuses_grid_changes() -> None:
    eng = _engine()
    run(eng, workload(1, n=30))
    st0 = eng.streams["chat/a"].slo_states[0]
    changes = eng.reconfigure(CFG, SLOS)
    assert eng.streams["chat/a"].slo_states[0] is st0 and len(changes) == 1
    with pytest.raises(EngineError, match="width_s"):
        eng.reconfigure(EngineConfig(width_s=20.0, request_timeout_s=120, dedup_retention_s=150),
                        SLOS)  # fmt: skip


def test_config_problems_are_listed() -> None:
    bad = EngineConfig(width_s=0.0, request_timeout_s=300, dedup_retention_s=10,
                       sketch_eps=0.5)  # fmt: skip
    probs = bad.problems()
    assert any("width_s" in p for p in probs) and any("dedup_retention" in p for p in probs)
    assert any("sketch_eps" in p for p in probs)


def test_a_completion_without_output_tokens_has_no_ttft_to_miss() -> None:
    eng = _engine()
    eng.ingest([Event("chat/a", "x", Phase.ARRIVED, T0, streaming=True),
                Event("chat/a", "x", Phase.COMPLETED, T0 + 1, output_tokens=0),
                Event("chat/a", "y", Phase.ARRIVED, T0, streaming=True),
                Event("chat/a", "y", Phase.COMPLETED, T0 + 1, output_tokens=3)])  # fmt: skip
    w = _at(eng.advance(T0 + 30), T0 + 1)
    assert w.ttft_missing == 1  # only "y", which produced tokens without a first-token event
    assert w.slo["ttft"] == (0, 0, 1, 1)  # good, bad, missing, excluded


@pytest.mark.parametrize("reverse", [False, True])
def test_a_missing_request_expires_in_the_same_window_whatever_the_delivery_order(
    reverse: bool,
) -> None:
    """The expiry follows the request's earliest event, not the first one delivered: arrival
    0.2 s before a window boundary and first token 0.3 s after it put the timeout on either side
    of a later boundary (review 05, M8, the counterexample)."""
    eng = Engine(EngineConfig(width_s=10.0, allowed_lateness_s=5.0, request_timeout_s=20.0,
                              dedup_retention_s=60.0))  # fmt: skip
    eng.advance(T0)
    evs = [Event("chat/a", "r", Phase.ARRIVED, T0 + 9.8, streaming=True),
           Event("chat/a", "r", Phase.FIRST_TOKEN, T0 + 10.3)]  # fmt: skip
    if reverse:
        evs.reverse()
    eng.ingest(evs[:1])
    eng.ingest(evs[1:])
    out = windows(eng.advance(T0 + 60.0))
    missing = {w.index - eng.window_of(T0): w.counts["missing"] for w in out if w.counts["missing"]}
    assert missing == {2: 1}  # T0 + 9.8 + 20 s falls in [T0 + 20, T0 + 30)


def test_burn_rate_rules_compare_exactly() -> None:
    """10% bad against a 90% objective is a burn of exactly 1: a rule with burn_rate 1 must not
    fire (in floating point it was 1.0000000000000002 and did: review 05)."""
    from sit.ops.rolling import SLOState
    from sit.ops.slo import BurnRule, SLOSpec

    rule = BurnRule(600.0, 60.0, 1.0, "ticket")
    spec = SLOSpec(name="a", streams=("*",), sli_type="availability", objective=0.9,
                   rules=(rule,), min_events=1)  # fmt: skip
    st = SLOState(spec, 60.0)
    for _ in range(10):
        st.push(90, 10, 0)
    assert st.evaluate()[0].firing is False
    st.push(89, 11, 0)
    st2 = SLOState(spec, 60.0)
    for _ in range(10):
        st2.push(89, 11, 0)
    assert st2.evaluate()[0].firing is True


def test_a_global_cap_bounds_in_flight_records_across_streams() -> None:
    """Review 10, R3: the per-stream cap alone allowed max_streams x max_inflight_per_stream
    records. The global cap refuses new requests beyond it, frees as requests finish, and is
    recounted after a restore from a checkpoint that predates it."""
    from dataclasses import replace

    eng = Engine(replace(CFG, max_inflight_total=5), SLOS)
    got = eng.ingest([Event(s, f"{s}{i}", Phase.ARRIVED, T0 + i)
                      for s in ("chat/a", "chat/b") for i in range(4)])  # fmt: skip
    assert got["applied"] == 5 and got["inflight_full"] == 3
    assert eng._inflight() == 5 == sum(len(s.records) for s in eng.streams.values())
    eng.ingest([Event("chat/a", f"chat/a{i}", Phase.COMPLETED, T0 + 5) for i in range(4)])
    eng.advance(T0 + 30)  # their windows close: the records leave memory
    assert eng._inflight() == sum(len(s.records) for s in eng.streams.values()) == 1
    assert eng.ingest([Event("chat/b", "new", Phase.ARRIVED, T0 + 31)])["applied"] == 1
    old = pickle.loads(pickle.dumps(eng))
    del old.__dict__["_inflight_total"]  # as a checkpoint written before the cap existed
    assert old._inflight() == eng._inflight() == 2


def test_detectors_are_installed_on_a_running_engine() -> None:
    """Review 05, R7: a detector configured after a stream existed used to reach only new
    streams, and a failed one stayed off until the state was reset. set_detectors attaches,
    keeps (same bundle), replaces (changed bundle), re-attaches after a failure and removes."""
    eng = Engine(CFG, SLOS)
    eng.ingest([Event(s, "r", Phase.ARRIVED, T0) for s in ("chat/a", "chat/b")])
    assert all(st.detector is None for st in eng.streams.values())
    ch = eng.set_detectors({"chat/a": _DET}, {"chat/a": "one.bundle@aaa"})
    assert ch == ["stream chat/a: detector attached (fresh state)"]
    a, b = eng.streams["chat/a"], eng.streams["chat/b"]
    assert a.detector is not None and a.detector is not _DET and b.detector is None
    kept = a.detector
    assert eng.set_detectors({"chat/a": _DET}, {"chat/a": "one.bundle@aaa"}) == []
    assert a.detector is kept  # same bundle: the detector keeps its state
    ch = eng.set_detectors({"chat/*": _DET}, {"chat/*": "two.bundle@bbb"})
    assert sorted(ch) == ["stream chat/a: detector replaced: bundle changed (fresh state)",
                          "stream chat/b: detector attached (fresh state)"]  # fmt: skip
    b.detector, b.detector_error = None, "ValueError: boom"  # as after a failed update
    ch = eng.set_detectors({"chat/*": _DET}, {"chat/*": "two.bundle@bbb"})
    assert ch == ["stream chat/b: detector re-attached after a failure (fresh state)"]
    assert b.detector_error is None and b.detector is not None
    assert eng.ingest([Event("chat/c", "r", Phase.ARRIVED, T0)])["applied"] == 1
    assert eng.streams["chat/c"].detector_source == "two.bundle@bbb"
    ch = eng.set_detectors({}, {})
    assert len(ch) == 3 and all(st.detector is None for st in eng.streams.values())
    restored = pickle.loads(pickle.dumps(eng))
    assert restored.streams["chat/a"].detector_source is None


def test_a_late_terminal_event_is_late_and_not_also_missing() -> None:
    """Final review 06: a request whose terminal event arrives after its window closed was
    counted late and then, when its timeout expired, reported again as missing."""
    eng = _engine()
    eng.ingest([Event("chat/a", "x", Phase.ARRIVED, T0)])
    eng.advance(T0 + 30.0)  # the window of T0 + 5 has closed
    assert eng.ingest([Event("chat/a", "x", Phase.COMPLETED, T0 + 5.0)])["late"] == 1
    # its id is kept for deduplication: a repeat is a duplicate, not a new request
    assert eng.ingest([Event("chat/a", "x", Phase.COMPLETED, T0 + 5.0)])["duplicate"] == 1
    outs = windows(eng.advance(T0 + 400.0))  # well past the request timeout
    assert sum(w.counts.get("missing", 0) for w in outs) == 0


def test_windows_behind_a_grace_moved_clock_close_in_steps() -> None:
    """Final review 06: after a start-up grace moved the clock (close=False) past more windows
    than one advance may close, every later tick was refused and no window closed again."""
    import dataclasses

    cfg = dataclasses.replace(CFG, max_close_per_advance=10)
    eng = Engine(cfg, SLOS)
    eng.ingest([Event("chat/a", "x", Phase.ARRIVED, T0), Event("chat/a", "x", Phase.COMPLETED,
                                                               T0 + 1)])  # fmt: skip
    eng.advance(T0 + 20.0)
    k0 = eng.next_k
    later = T0 + 20.0 + 25 * cfg.width_s  # a 25-window outage
    assert eng.advance(later, close=False) == []  # the grace holds the windows open
    closed = 0
    for _ in range(5):  # the service's catch-up ticks
        closed += len({w.index for w in windows(eng.advance(eng.advance_limit(later)))})
    assert eng.next_k == eng.window_of(later - cfg.allowed_lateness_s)
    assert closed == eng.next_k - k0 and closed > cfg.max_close_per_advance
    with pytest.raises(EngineError):  # a clock jump in the wrong unit is still refused
        eng.advance(later * 1000.0)
