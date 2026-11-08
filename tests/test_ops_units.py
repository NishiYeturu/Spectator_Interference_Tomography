"""Unit and property tests: events, request records, SLOs, rolling counts, alert policy, sharding."""

from __future__ import annotations

import itertools
import math
import random

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from sit.ops.alerting import AlertPolicy, AlertTracker, Signal
from sit.ops.events import Event, EventError, Outcome, Phase, parse_record, parse_records
from sit.ops.incidents import IncidentManager, IncidentPolicy
from sit.ops.request import APPLIED, CONFLICT, DUPLICATE, ORDER, RequestRecord
from sit.ops.rolling import RollingCounts, SLOState
from sit.ops.sharding import jump_hash, shard_of
from sit.ops.slo import (
    Classification,
    SLOConfigError,
    parse_duration,
    parse_slo_config,
    window_breach_is_burn_above_one,
)

# ------------------------------------------------------------------------------------------ events


def test_event_and_summary_parse() -> None:
    [e] = parse_record({"stream": "chat/a", "id": "r1", "phase": "first_token", "t": 5})
    assert e.phase is Phase.FIRST_TOKEN and e.t == 5.0 and e.outcome is None
    evs = parse_record({"stream": "chat/a", "id": "r1", "outcome": "client_error",
                        "t_arrival": 1, "t_end": 2, "input_tokens": 9})  # fmt: skip
    assert [x.phase for x in evs] == [Phase.ARRIVED, Phase.FAILED]
    assert evs[-1].outcome is Outcome.CLIENT_ERROR and evs[0].input_tokens == 9


@pytest.mark.parametrize(
    ("rec", "code"),
    [
        ([1], "not_object"),
        ({"id": "x", "phase": "arrived", "t": 1}, "missing_field"),
        ({"stream": "a b", "id": "x", "phase": "arrived", "t": 1}, "bad_stream"),
        ({"stream": "s", "id": "x y", "phase": "arrived", "t": 1}, "bad_id"),
        ({"stream": "s", "id": "x", "phase": "boom", "t": 1}, "unknown_phase"),
        ({"stream": "s", "id": "x", "phase": "arrived", "t": float("nan")}, "bad_time"),
        ({"stream": "s", "id": "x", "phase": "arrived", "t": "1"}, "bad_type"),
        ({"stream": "s", "id": "x", "phase": "arrived", "t": 1, "extra": 1}, "unknown_field"),
        ({"stream": "s", "id": "x", "phase": "completed", "t": 1, "output_tokens": -1},
         "bad_value"),
        ({"stream": "s", "id": "x", "phase": "arrived", "t": 1, "error_class": "server"},
         "inconsistent"),
        ({"stream": "s", "id": "x", "outcome": "ok", "t_arrival": 5, "t_end": 4}, "inconsistent"),
        ({"stream": "s", "id": "x", "outcome": "missing", "t_end": 4}, "bad_value"),
        ({"stream": "s", "id": "x", "outcome": "error", "error_class": "client", "t_end": 4},
         "inconsistent"),
    ],
)  # fmt: skip
def test_invalid_records_are_refused_with_a_code(rec: object, code: str) -> None:
    with pytest.raises(EventError) as ei:
        parse_record(rec)
    assert ei.value.code == code


@settings(max_examples=300, deadline=None)
@given(st.recursive(st.none() | st.booleans() | st.integers() | st.floats() | st.text(max_size=5),
                    lambda c: st.lists(c, max_size=3) | st.dictionaries(
                        st.sampled_from(["stream", "id", "phase", "t", "outcome", "t_end",
                                         "t_arrival", "output_tokens", "streaming", "x"]),
                        c, max_size=6), max_leaves=12))  # fmt: skip
def test_garbage_never_crashes_the_parser(obj: object) -> None:
    events, errors = parse_records([obj])
    assert len(errors) + (1 if events else 0) >= 1 or events == []
    for e in events:
        assert math.isfinite(e.t)


@settings(max_examples=200, deadline=None)
@given(st.sampled_from(list(Phase)), st.floats(-1e12, 1e12, allow_nan=False),
       st.booleans(), st.integers(0, 10_000))  # fmt: skip
def test_wire_round_trip(phase: Phase, t: float, streaming: bool, tok: int) -> None:
    e = Event("chat/x", "id-1", phase, t,
              output_tokens=tok if phase.terminal else None,
              error_class="client" if phase is Phase.FAILED else None,
              streaming=streaming if phase is Phase.ARRIVED else None)  # fmt: skip
    assert parse_record(e.to_wire()) == [e]


# ---------------------------------------------------------------------------------------- requests


def test_record_rules() -> None:
    r = RequestRecord(0.0)
    assert r.apply(Event("s", "x", Phase.ARRIVED, 1.0, streaming=True)) == APPLIED
    assert r.apply(Event("s", "x", Phase.ARRIVED, 1.0)) == DUPLICATE
    assert r.apply(Event("s", "x", Phase.ARRIVED, 2.0)) == CONFLICT
    assert r.apply(Event("s", "x", Phase.FIRST_TOKEN, 0.5)) == ORDER  # before arrival
    assert r.apply(Event("s", "x", Phase.FIRST_TOKEN, 1.4)) == APPLIED
    assert r.apply(Event("s", "x", Phase.COMPLETED, 1.2)) == ORDER  # before the first token
    assert r.apply(Event("s", "x", Phase.COMPLETED, 3.0, output_tokens=7)) == APPLIED
    assert r.apply(Event("s", "x", Phase.TIMED_OUT, 3.5)) == CONFLICT  # first terminal wins
    assert r.outcome is Outcome.OK and r.ttft() == pytest.approx(0.4) and r.e2e() == 2.0


@settings(max_examples=200, deadline=None)
@given(st.permutations(range(5)), st.lists(st.floats(0, 5), min_size=4, max_size=4))
def test_consistent_events_in_any_order_give_the_same_record(order: list[int],
                                                             gaps: list[float]) -> None:  # fmt: skip
    times = list(itertools.accumulate([100.0, *gaps]))
    phases = [Phase.ARRIVED, Phase.ADMITTED, Phase.STARTED, Phase.FIRST_TOKEN, Phase.COMPLETED]
    evs = [Event("s", "x", p, t) for p, t in zip(phases, times, strict=True)]
    r = RequestRecord(evs[order[0]].t)
    for i in order:
        assert r.apply(evs[i]) == APPLIED
    assert r.times == times[:4] and r.t_end == times[4] and r.outcome is Outcome.OK


# -------------------------------------------------------------------------------------------- SLOs


def _slo_doc(**over: object) -> dict:
    s = {"name": "a", "sli": {"type": "availability"}, "objective": 0.99}
    s.update(over)  # type: ignore[arg-type]
    return {"apiVersion": "sit/v1", "kind": "SLOConfig", "revision": "1", "slos": [s]}


def test_slo_config_lists_every_problem() -> None:
    doc = {"apiVersion": "v0", "kind": "X", "slos": [
        {"name": "Bad Name", "sli": {"type": "latency", "metric": "p99"}, "objective": 1.5,
         "alerting": {"rules": [{"long": "5m", "short": "1h", "burn_rate": 0, "severity": "x"}]}},
        {"name": "b", "sli": {"type": "availability", "exclude_outcomes": ["error"]},
         "objective": 0.9}]}  # fmt: skip
    with pytest.raises(SLOConfigError) as ei:
        parse_slo_config(doc)
    text = " | ".join(ei.value.problems)
    for needle in ("apiVersion", "kind", "revision", "name must match", "metric must be one",
                   "threshold", "objective", "burn_rate", "hides failures"):  # fmt: skip
        assert needle in text, needle


def test_burn_rule_windows_must_be_ordered_and_within_period() -> None:
    with pytest.raises(SLOConfigError, match="shorter than the long"):
        parse_slo_config(_slo_doc(alerting={"rules": [
            {"long": "5m", "short": "1h", "burn_rate": 2, "severity": "page"}]}))  # fmt: skip
    with pytest.raises(SLOConfigError, match="exceeds the SLO period"):
        parse_slo_config(_slo_doc(period="1h", alerting={"rules": [
            {"long": "2h", "short": "5m", "burn_rate": 2, "severity": "page"}]}))  # fmt: skip


def test_durations() -> None:
    assert parse_duration("90s") == 90 and parse_duration("1.5h") == 5400
    assert parse_duration("28d") == 28 * 86400 and parse_duration(7) == 7.0
    for bad in ("", "5x", "-1s", "0s", True, float("inf")):
        with pytest.raises(ValueError):
            parse_duration(bad)


def test_classification_table() -> None:
    cfg = parse_slo_config({"apiVersion": "sit/v1", "kind": "SLOConfig", "revision": "1", "slos": [
        {"name": "av", "sli": {"type": "availability"}, "objective": 0.99},
        {"name": "tt", "sli": {"type": "latency", "metric": "ttft", "threshold": "1s"},
         "objective": 0.9}]})  # fmt: skip
    av, tt = cfg.slos
    G, B, X, M = (Classification.GOOD, Classification.BAD, Classification.EXCLUDED,
                  Classification.MISSING)  # fmt: skip
    assert av.classify(Outcome.OK, 1, 1, 0) == G
    assert av.classify(Outcome.ERROR, None, None, None) == B
    assert av.classify(Outcome.REJECTED, None, None, None) == B
    assert av.classify(Outcome.TIMEOUT, None, None, None) == B
    assert av.classify(Outcome.CLIENT_ERROR, None, None, None) == X
    assert av.classify(Outcome.MISSING, None, None, None) == M
    assert tt.classify(Outcome.OK, 3, 0.5, 0) == G
    assert tt.classify(Outcome.OK, 3, 1.5, 0) == B
    assert tt.classify(Outcome.OK, 3, None, 0) == M  # missing TTFT is never good
    assert tt.classify(Outcome.OK, 3, None, 0, ttft_applicable=False) == X
    assert tt.classify(Outcome.TIMEOUT, None, None, None) == B
    assert tt.classify(Outcome.ERROR, None, None, None) == X


@settings(max_examples=500, deadline=None)
@given(st.lists(st.floats(0, 10, allow_nan=False), min_size=1, max_size=200),
       st.floats(0, 10, allow_nan=False), st.sampled_from([0.9, 0.95, 0.99, 0.5]))  # fmt: skip
def test_window_p95_breach_is_exactly_a_window_burn_rate_above_one(xs: list[float], thr: float,
                                                                   obj: float) -> None:  # fmt: skip
    left, right = window_breach_is_burn_above_one(xs, thr, obj)
    assert left == right


# ----------------------------------------------------------------------------------- rolling counts


@settings(max_examples=200, deadline=None)
@given(st.lists(st.tuples(st.integers(0, 50), st.integers(0, 50)), max_size=120),
       st.sets(st.integers(1, 40), min_size=1, max_size=4))  # fmt: skip
def test_rolling_counts_equal_brute_force(pushes: list[tuple[int, int]], lbs: set[int]) -> None:
    rc = RollingCounts(sorted(lbs))
    hist: list[tuple[int, int]] = []
    for a, b in pushes:
        v, bad = a + b, b
        rc.push(v, bad)
        hist.append((v, bad))
        for lb in lbs:
            tail = hist[-lb:]
            assert rc.totals(lb) == (sum(x for x, _ in tail), sum(y for _, y in tail))


def test_rolling_counts_widen_their_storage_without_losing_a_count() -> None:
    """Entries start as uint16 (the memory budget, BENCHMARKS.md) and widen exactly when a
    window's count would not fit; every sum stays exact across the change."""
    rc = RollingCounts([2, 3])
    pushes = [(10, 1), (70_000, 5), (3, 3), (5_000_000_000, 7), (1, 0)]
    hist: list[tuple[int, int]] = []
    dtypes = []
    for v, b in pushes:
        rc.push(v, b)
        hist.append((v, b))
        dtypes.append(rc._valid.dtype.name)
        for lb in (2, 3):
            tail = hist[-lb:]
            assert rc.totals(lb) == (sum(x for x, _ in tail), sum(y for _, y in tail))
    assert dtypes == ["uint16", "uint32", "uint32", "int64", "int64"]
    assert RollingCounts([4320]).nbytes() == 2 * 4320 * 2


def test_burn_rates_need_both_windows_and_enough_events() -> None:
    spec = parse_slo_config(_slo_doc(alerting={"min_events": 50, "rules": [
        {"long": "1h", "short": "5m", "burn_rate": 10, "severity": "page"}]})).slos[0]  # fmt: skip
    s = SLOState(spec, 60.0)
    for _ in range(55):
        s.push(10, 0, 0)  # 55 good minutes
    for _ in range(5):
        s.push(5, 5, 0)  # 5 minutes at 50% errors: short burn 50x, long burn 25/600/0.01=4.2x
    ev = s.evaluate()[0]
    assert ev.burn_short == pytest.approx(50.0) and ev.burn_long == pytest.approx(25 / 600 / 0.01)
    assert not ev.firing
    for _ in range(10):
        s.push(5, 5, 0)
    assert s.evaluate()[0].firing
    s2 = SLOState(spec, 60.0)
    for _ in range(4):
        s2.push(5, 5, 0)  # 40 events < min_events
    assert not s2.evaluate()[0].firing


def test_missing_policy_bad_counts_missing_against_the_budget() -> None:
    spec = parse_slo_config(_slo_doc(sli={"type": "availability", "missing": "bad"})).slos[0]
    s = SLOState(spec, 60.0)
    s.push(9, 0, 1)
    assert s.last == (10, 1, 1)


def test_burn_windows_must_align_with_the_monitoring_window() -> None:
    spec = parse_slo_config(_slo_doc()).slos[0]
    with pytest.raises(ValueError, match="whole number"):
        SLOState(spec, 7.0)


# ---------------------------------------------------------------------------------------- alerting


def _sig(name: str, active: bool, stream: str = "a", sev: str = "page", **lb: str) -> Signal:
    return Signal(name, tuple(sorted({"stream": stream, **lb}.items())), sev, active)


def test_alert_lifecycle_for_and_keep_firing() -> None:
    tr = AlertTracker(AlertPolicy(for_s={"X": 120}, keep_firing_for_s={"X": 60},
                                  group_wait_s=0))  # fmt: skip
    seq = [(0, True), (60, True), (120, True), (180, False), (240, False), (300, False)]
    states = []
    for t, active in seq:
        tr.update(t, [_sig("X", active)])
        a = tr.alerts.get(_sig("X", True).key)
        states.append(a.state if a else "inactive")
    assert states == ["pending", "pending", "firing", "firing", "inactive", "inactive"]
    assert tr.counts["firing"] == 1 and tr.counts["resolved"] == 1


def test_pending_alert_that_clears_is_cancelled_not_fired() -> None:
    tr = AlertTracker(AlertPolicy(for_s={"X": 120}))
    tr.update(0, [_sig("X", True)])
    out = tr.update(60, [_sig("X", False)])
    assert [o.to for o in out] == ["cancelled"] and tr.counts["firing"] == 0


def test_inhibition_suppresses_and_releases() -> None:
    tr = AlertTracker(AlertPolicy())
    tr.update(0, [_sig("ServiceUnavailable", True), _sig("LatencyBurnRate", True, slo="l")])
    lat = next(a for a in tr.alerts.values() if a.name == "LatencyBurnRate")
    assert lat.suppressed
    tr.update(60, [_sig("ServiceUnavailable", False), _sig("LatencyBurnRate", True, slo="l")])
    assert not lat.suppressed and tr.counts["suppressed"] == 1


def test_grouping_wait_interval_repeat_and_resolved() -> None:
    tr = AlertTracker(AlertPolicy(group_wait_s=30, group_interval_s=300, repeat_interval_s=3600))
    kinds = []
    plan = {0: ["A"], 60: ["A"], 120: ["A", "B"], 400: ["A", "B"], 4000: ["A", "B"], 4100: []}
    for t in range(0, 4200, 60):
        names = plan.get(t, plan[max(k for k in plan if k <= t)])
        tr.update(t, [_sig(n, n in names) for n in ("A", "B")])
        kinds += [(t, n.kind) for n in tr.notify(t)]
    assert kinds == [(60, "firing"), (360, "update"), (3960, "repeat"), (4140, "resolved")]
    assert tr.counts["pages"] == 3


def test_incident_opens_reopens_escalates_and_resolves() -> None:
    from sit.ops.alerting import Notification

    im = IncidentManager(IncidentPolicy(resolve_after_s=100, reopen_window_s=500,
                                        ack_timeout_s=50))  # fmt: skip
    g = (("severity", "page"), ("stream", "a"))
    alerts = (("X", (("stream", "a"),)),)
    inc = im.on_notification(Notification(0, g, "page", "firing", alerts))
    assert inc is not None and inc.state == "open"
    im.tick(60)
    assert inc.escalated
    im.acknowledge(inc.id, "op", 70)
    im.on_notification(Notification(100, g, "page", "resolved", alerts))
    im.tick(150)
    assert inc.state == "acknowledged"
    im.tick(200)
    assert inc.state == "resolved"
    again = im.on_notification(Notification(300, g, "page", "firing", alerts))
    assert again is inc and inc.reopened == 1 and inc.state == "open"
    types = [e["type"] for e in inc.timeline]
    assert types == ["opened", "escalated", "acknowledged", "alerts_resolved", "resolved",
                     "reopened"]  # fmt: skip
    # an incident an operator resolved is not reopened: the next alert is a new incident
    im.resolve(inc.id, "op", 310, "fixed")
    assert inc.resolved_by == "op"
    fresh = im.on_notification(Notification(320, g, "page", "firing", alerts))
    assert fresh is not None and fresh is not inc and fresh.state == "open"
    assert inc.state == "resolved" and inc.reopened == 1


# ---------------------------------------------------------------------------------------- sharding


def test_jump_hash_is_balanced_and_moves_little() -> None:
    rng = random.Random(0)
    keys = [rng.getrandbits(64) for _ in range(20000)]
    counts = [0] * 8
    for k in keys:
        counts[jump_hash(k, 8)] += 1
    assert max(counts) / min(counts) < 1.15
    moved = sum(jump_hash(k, 8) != jump_hash(k, 9) for k in keys) / len(keys)
    assert 0.08 < moved < 0.15  # about 1/9
    assert shard_of("chat/a", 1) == 0 and shard_of("chat/a", 5) == shard_of("chat/a", 5)


def test_noise_ramp_levels_and_a_short_run() -> None:
    from sit.ops.noise import level_at, run

    assert level_at(-1.0, 240.0, 1.0) == 0.0
    assert level_at(60.0, 240.0, 0.8) == pytest.approx(0.2)
    assert level_at(500.0, 240.0, 0.8) == 0.8
    assert level_at(5.0, 0.0, 0.5) == 0.5
    assert run("cpu", ramp_s=0.1, intensity=0.5, duration_s=0.3) == 0
    assert run("membw", ramp_s=0.1, intensity=0.5, size_mib=1, duration_s=0.3) == 0
    with pytest.raises(ValueError):
        run("disk")


def test_outbound_urls_must_be_http() -> None:
    from sit.ops.urls import http_url

    assert http_url("http://monitor:8080/v1/status") == "http://monitor:8080/v1/status"
    assert http_url("https://example.org") == "https://example.org"
    for bad in ("file:///etc/passwd", "ftp://x/y", "monitor:8080", "http:///nohost", ""):
        with pytest.raises(ValueError):
            http_url(bad)


def test_incident_table_is_bounded() -> None:
    """Review 10, R3: a flood of distinct alert groups cannot grow the incident state without
    bound. Beyond ``max_open`` open incidents, new ones are refused and counted; trimmed
    incidents leave the index; one incident's timeline keeps at most MAX_TIMELINE entries."""
    from sit.ops import incidents as im_mod
    from sit.ops.alerting import Notification

    im = IncidentManager(IncidentPolicy(resolve_after_s=10, reopen_window_s=0, ack_timeout_s=1e9),
                         max_closed=3)  # fmt: skip
    im.max_open = 5
    alerts = (("X", (("stream", "s"),)),)
    opened = [im.on_notification(Notification(0, (("stream", f"s{i}"),), "page", "firing",
                                               alerts)) for i in range(8)]  # fmt: skip
    assert sum(i is not None for i in opened) == 5 and im.counts["refused"] == 3
    assert len(im.open_incidents()) == 5
    for i in range(5):  # all clear, all resolve by policy, then three more cycles of new keys
        im.on_notification(Notification(1, (("stream", f"s{i}"),), "page", "resolved", alerts))
    im.tick(20)
    assert im.open_incidents() == []
    for c in range(3):
        for i in range(5):
            g = (("stream", f"c{c}-{i}"),)
            im.on_notification(Notification(30 + c * 30, g, "page", "firing", alerts))
            im.on_notification(Notification(31 + c * 30, g, "page", "resolved", alerts))
        im.tick(45 + c * 30)
    g = (("stream", "noisy"),)
    inc = im.on_notification(Notification(200, g, "page", "firing", alerts))
    assert inc is not None  # opening trims the resolved incidents to max_closed, index included
    assert len([i for i in im.incidents.values() if i.state == "resolved"]) <= 3
    assert len(im._by_key) == len(im.incidents) == 4
    for k in range(im_mod.MAX_TIMELINE + 50):
        im.on_notification(Notification(201 + k, g, "page", "firing", alerts))
    assert len(inc.timeline) == im_mod.MAX_TIMELINE and inc.timeline_dropped > 0
    im.resolve(inc.id, "ayaan", 9_999)  # transitions are always recorded
    assert inc.timeline[-1]["type"] == "resolved" and inc.summary()["timeline_dropped"] > 0


def test_scheduled_jobs_retry_a_refused_connection_not_an_http_error(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """A new job pod's first connection can be refused while its network policy is programmed
    (OPERATING_RECORD Run 2): the probe and the backup retry a failed connection, never an HTTP
    error answer, and the probe reports every check even when reading the status fails."""
    import io
    import time as time_mod
    from urllib import error as urlerror

    from sit.ops import cli

    calls: list[str] = []

    def flaky(req, timeout):  # type: ignore[no-untyped-def]
        calls.append("x")
        if len(calls) < 3:
            raise urlerror.URLError(ConnectionRefusedError(111, "Connection refused"))
        return io.BytesIO(b'{"ok": true}')

    monkeypatch.setattr(cli.urlrequest, "urlopen", flaky)
    monkeypatch.setattr(time_mod, "sleep", lambda s: None)
    assert cli._http("GET", "http://monitor:8080/v1/status", attempts=3) == {"ok": True}
    assert len(calls) == 3
    calls.clear()
    with pytest.raises(SystemExit, match="cannot reach"):
        cli._http("GET", "http://monitor:8080/v1/status", attempts=2)

    def http_error(req, timeout):  # type: ignore[no-untyped-def]
        calls.append("h")
        raise urlerror.HTTPError("http://m", 503, "not ready", {}, io.BytesIO(b"no"))  # type: ignore[arg-type]

    calls.clear()
    monkeypatch.setattr(cli.urlrequest, "urlopen", http_error)
    with pytest.raises(SystemExit, match="HTTP 503"):
        cli._http("GET", "http://monitor:8080/v1/status", attempts=3)
    assert calls == ["h"]


def test_emitter_never_mistakes_newer_records_for_the_batch_in_flight() -> None:
    """Review 06: with the buffer full while a batch was being sent, eviction removed part of the
    batch and the later popleft(n) discarded unsent newer records. Now the batch leaves the
    buffer while in flight; a failed batch goes back to the front, and if the buffer filled
    meanwhile, the batch's oldest records are dropped and counted."""
    import asyncio

    from sit.ops.emitter import Emitter

    async def go() -> None:
        em = Emitter(["http://monitor:8080"], batch_size=3, max_buffer=5)
        delivered: list[int] = []
        verdicts = iter(["retry", "ok", "ok", "ok", "ok"])

        first = [True]

        async def send(s, url, batch):  # type: ignore[no-untyped-def]
            if first[0]:  # the gateway keeps emitting while the first batch is in flight
                first[0] = False
                for k in range(10, 13):
                    em.emit({"stream": "chat/a", "id": k})
            v = next(verdicts)
            if v == "ok":
                delivered.extend(r["id"] for r in batch)
            return v, 0.0

        em._send = send  # type: ignore[method-assign]
        for k in range(5):
            em.emit({"stream": "chat/a", "id": k})
        buf = em.buffers[0]
        batch = [buf.popleft() for _ in range(3)]  # what _run does before sending
        verdict, _ = await em._send(None, em.urls[0], batch)
        assert verdict == "retry" and len(buf) == 5  # filled while the batch was out
        em._put_back(buf, batch)
        assert em.dropped == 3 and [r["id"] for r in buf] == [3, 4, 10, 11, 12]
        while buf:  # the rest is sent in order, nothing newer lost
            n = min(len(buf), em.batch_size)
            b = [buf.popleft() for _ in range(n)]
            assert (await em._send(None, em.urls[0], b))[0] == "ok"
        assert delivered == [3, 4, 10, 11, 12]
        room = Emitter(["http://m"], batch_size=3, max_buffer=5)
        room.emit({"stream": "chat/a", "id": 1})
        room._put_back(room.buffers[0], [{"stream": "chat/a", "id": 0}])
        assert [r["id"] for r in room.buffers[0]] == [0, 1] and room.dropped == 0

    asyncio.run(go())
