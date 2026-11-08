"""The streaming monitoring engine: lifecycle events in; windows, SLIs, alerts and incidents out.

The engine is a deterministic state machine with two inputs::

    engine.ingest(events)   # validated lifecycle events, in arrival order
    engine.advance(now)     # the processing clock, on the same clock as event times

and one rule for time (``docs/platform/SEMANTICS.md`` section 4). Windows are tumbling,
``[t0 + k*width, t0 + (k+1)*width)``, shared by all streams. The **watermark** is
``now - allowed_lateness``; window ``k`` closes, for every stream at once and in order, when the
watermark passes its end. A request belongs to the window of its **terminal** event (what a
metrics pipeline sees when the request finishes). A terminal event for a closed window is
**late**: counted and dropped, never applied to history. Requests with no terminal event within
``request_timeout`` of their arrival are finalised as **missing** in the window where the timeout
expires. Nothing is aggregated until a window closes, so duplicates and reordering inside the
lateness bound cannot distort a window.

Because the output is a pure function of the input sequence (events and clock ticks), the
service journals both and a replay reproduces every decision exactly (``tests/test_ops_engine.py``
checks this property, prefix-closure and checkpoint equivalence with Hypothesis).

Per stream, at each window close: outcome counts; DDSketch quantiles of end-to-end latency, TTFT
and queueing time of successful requests; per-SLO good/bad/missing counts, burn rates and error
budget; concurrency and queue depth at the window end; telemetry integrity; an optional SIT
detector decision (the paper's detector, unchanged) and its delayed label; and the alert signals
listed in ``docs/platform/ALERTS.md``.
"""

from __future__ import annotations

import fnmatch
import math
from collections import deque
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from sit.detector import Detector
from sit.ops.alerting import AlertPolicy, AlertTracker, AlertTransition, Notification, Signal
from sit.ops.events import Event, Outcome
from sit.ops.incidents import IncidentManager, IncidentPolicy
from sit.ops.request import APPLIED, CONFLICT, DUPLICATE, ORDER, RequestRecord
from sit.ops.rolling import RollingCounts, SLOState
from sit.ops.slo import Classification, SLOConfig, SLOSpec
from sit.sketch import DDSketch
from sit.windows import DEFAULT_PROBS, WindowSummary

__all__ = [
    "AlertThresholds",
    "Engine",
    "EngineConfig",
    "EngineError",
    "LabelRecord",
    "WindowRecord",
]

#: ingest statuses (metric label values)
STATUSES = ("applied", "duplicate", "conflict", "order", "late", "late_after_expiry", "future",
            "unknown_stream", "stream_limit", "inflight_full")  # fmt: skip
_OUTCOMES = tuple(o for o in Outcome)


class EngineError(RuntimeError):
    pass


@dataclass(frozen=True)
class AlertThresholds:
    """Thresholds of the non-SLO alert conditions (``docs/platform/ALERTS.md``)."""

    latency_metric: str = "ttft"  #: the metric of windows, the detector and TailLatencyBreach
    window_slo_s: float | None = None  #: TailLatencyBreach threshold on the window quantile
    window_quantile: float = 0.95
    n_min: int = 20  #: a window with fewer requests is undetermined
    error_rate_window_s: float = 300.0
    error_rate_threshold: float = 0.05
    error_rate_min_events: int = 20
    unavailable_window_s: float = 180.0
    unavailable_min_events: int = 10
    unavailable_max_success: float = 0.0
    max_inflight: int | None = None
    max_queue: int | None = None
    max_missing_share: float = 0.05
    missing_min_events: int = 20
    silent_windows: int = 5
    sit_severity: str = "ticket"


def _default_policy() -> AlertPolicy:
    return AlertPolicy(
        for_s={"TailLatencyBreach": 60.0, "HighConcurrency": 120.0, "QueueBuildup": 120.0,
               "TelemetryLoss": 120.0, "HighErrorRate": 120.0},
        keep_firing_for_s={"SITEarlyWarning": 0.0},
    )  # fmt: skip


@dataclass(frozen=True)
class EngineConfig:
    width_s: float = 60.0
    allowed_lateness_s: float = 30.0
    request_timeout_s: float = 300.0
    dedup_retention_s: float = 600.0
    max_future_s: float = 120.0
    max_streams: int = 10_000
    max_inflight_per_stream: int = 100_000
    #: in-flight request records across all streams; a new request beyond it is refused as
    #: ``inflight_full`` (review 10, R3: the per-stream cap alone allowed 10,000 x 100,000)
    max_inflight_total: int = 500_000
    #: request ids kept for deduplication across all streams (about 200 B each); a new request
    #: beyond it is refused as ``inflight_full`` (review 02, R3: the map was unbounded and held
    #: lambda x 10-11 minutes of ids). Each finished request stays in the map for
    #: ``dedup_retention`` after its window closes, so the bound caps the sustained request rate
    #: near ``max_dedup_total / (duration + width + allowed_lateness + dedup_retention)``. A late
    #: terminal event of a request the engine never saw also holds an id for ``dedup_retention``
    #: (so that its duplicates are not counted twice): a flood of them fills the map and refuses
    #: new requests, as any flood of new ids would (final review 06, round 2).
    max_dedup_total: int = 1_000_000
    max_close_per_advance: int = 100_000
    stream_patterns: tuple[str, ...] = ("*",)
    stream_idle_ttl_s: float = 86_400.0
    sketch_eps: float = 0.01
    probs: tuple[float, ...] = DEFAULT_PROBS
    t0: float = 0.0
    budget_bucket_s: float = 3600.0
    alerts: AlertThresholds = field(default_factory=AlertThresholds)
    policy: AlertPolicy = field(default_factory=_default_policy)
    incidents: IncidentPolicy = field(default_factory=IncidentPolicy)
    #: False when Alertmanager routes every alert and its webhook opens incidents (so that
    #: engine and Prometheus alerts reach one incident flow through one router)
    incidents_from_notifications: bool = True
    revision: str = "default"

    def problems(self) -> list[str]:
        out = []
        for name in ("width_s", "allowed_lateness_s", "request_timeout_s", "dedup_retention_s",
                     "max_future_s", "stream_idle_ttl_s", "budget_bucket_s"):  # fmt: skip
            v = getattr(self, name)
            if not (isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
                    and v >= 0):  # fmt: skip
                out.append(f"{name} must be a non-negative finite number")
        if not self.width_s > 0:
            out.append("width_s must be positive")
        if self.dedup_retention_s < max(self.allowed_lateness_s, self.request_timeout_s):
            out.append(
                "dedup_retention_s must be at least allowed_lateness_s and "
                "request_timeout_s (otherwise a late duplicate can create a phantom request)"
            )
        for name in ("max_streams", "max_inflight_per_stream", "max_inflight_total",
                     "max_dedup_total", "max_close_per_advance"):  # fmt: skip
            v = getattr(self, name)
            if not isinstance(v, int) or isinstance(v, bool) or v < 1:
                out.append(f"{name} must be a positive integer")
        if not 0 < self.sketch_eps < 0.2:
            out.append("sketch_eps must be in (0, 0.2)")
        a = self.alerts
        if a.latency_metric not in ("e2e", "ttft", "queue"):
            out.append("alerts.latency_metric must be e2e, ttft or queue")
        if a.window_quantile not in self.probs:
            out.append(f"alerts.window_quantile {a.window_quantile} is not a tracked level")
        for name in ("error_rate_window_s", "unavailable_window_s"):
            if not self.width_s > 0:
                break
            n = getattr(a, name) / self.width_s
            if abs(n - round(n)) > 1e-9 or round(n) < 1:
                out.append(f"alerts.{name} must be a whole number of windows")
        if a.sit_severity not in ("info", "ticket", "page"):
            out.append("alerts.sit_severity must be info, ticket or page")
        return out

    def validate(self) -> EngineConfig:
        p = self.problems()
        if p:
            raise EngineError("; ".join(p))
        return self


@dataclass(frozen=True)
class LabelRecord:
    """A window's delayed early-warning label became available (the horizon has passed)."""

    stream: str
    index: int  #: the labelled window
    available_at: int  #: the window whose close made it known
    label: str  #: "normal" | "in_breach" | "breach_ahead" | "undetermined"


@dataclass(frozen=True)
class WindowRecord:
    stream: str
    index: int
    t_start: float
    t_end: float
    counts: Mapping[str, int]  #: per outcome
    latency: Mapping[str, tuple[int, tuple[float, ...]]]  #: metric -> (n, quantiles at probs)
    probs: tuple[float, ...]
    slo: Mapping[str, tuple[int, int, int, int]]  #: name -> (good, bad, missing, excluded)
    burn: Mapping[str, Mapping[str, float | None]]  #: slo -> lookback name -> burn rate
    budget_consumed: Mapping[str, float | None]
    output_tokens: int
    goodput_requests: int
    goodput_tokens: int
    ttft_missing: int
    arrival_missing: int
    inflight: int
    queued: int
    determined: bool
    breach: bool
    score: float | None = None
    threshold: float | None = None
    alarm: bool | None = None
    #: metric -> mean over the window's successful requests (NaN when there are none); with the
    #: counts and quantiles this is everything a window series holds, so the outputs file can be
    #: turned into training data for a detector (``sit export-windows``)
    latency_mean: Mapping[str, float] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        d = {k: getattr(self, k) for k in self.__dataclass_fields__}
        d["latency"] = {m: {"n": n, "q": dict(zip(self.probs, q, strict=True)),
                            "mean": self.latency_mean.get(m, math.nan)}
                        for m, (n, q) in self.latency.items()}  # fmt: skip
        d.pop("probs")
        d.pop("latency_mean")
        d["counts"] = dict(self.counts)
        d["slo"] = {k: dict(zip(("good", "bad", "missing", "excluded"), v, strict=True))
                    for k, v in self.slo.items()}  # fmt: skip
        d["burn"] = {k: dict(v) for k, v in self.burn.items()}
        d["budget_consumed"] = dict(self.budget_consumed)
        return d


def _expiry_of(st: _Stream) -> dict[str, int]:
    """The stream's expiry map (absent from streams restored from older checkpoints)."""
    exp: dict[str, int] | None = getattr(st, "expiry_of", None)
    if exp is None:
        exp = st.expiry_of = {}
    return exp


class _Stream:
    """All state of one monitored stream."""

    #: which configured detector bundle the stream's detector came from (``name@sha256``); a
    #: class attribute so that checkpoints written before it existed restore (None: unknown)
    detector_source: str | None = None

    def __init__(self, name: str, first_k: int, slos: Sequence[SLOSpec], cfg: EngineConfig,
                 detector: Detector | None) -> None:  # fmt: skip
        self.name = name
        self.first_k = first_k
        self.records: dict[str, RequestRecord] = {}
        self.term_index: dict[int, list[str]] = {}
        self.expiry_index: dict[int, list[str]] = {}
        #: id -> its current expiry window (entries left at other windows in expiry_index are
        #: stale: an earlier event of the request arrived later and moved its expiry earlier)
        self.expiry_of: dict[str, int] = {}
        self.retired: dict[str, tuple[int, bool]] = {}  #: id -> (forget at window, expired?)
        self.retire_index: dict[int, list[str]] = {}
        self.slo_states = [SLOState(s, cfg.width_s, cfg.budget_bucket_s) for s in slos]
        w = cfg.width_s
        a = cfg.alerts
        self.err_win = round(a.error_rate_window_s / w)
        self.una_win = round(a.unavailable_window_s / w)
        self.errors = RollingCounts([self.err_win, self.una_win])  #: (valid, failed)
        self.detector = detector
        self.pending_labels: deque[tuple[int, bool, bool]] = deque()
        self.last_event_t = -math.inf
        self.empty_run = 0  #: consecutive windows without a finished request
        self.had_traffic = False
        self.windows = 0
        self.totals = dict.fromkeys(STATUSES, 0)
        self.last_evals: list[list[Any]] = []
        self.detector_error: str | None = None


class Engine:
    """See the module documentation. Not thread-safe: the service calls it from one task."""

    #: running count of in-flight records over all streams; None until first needed, so that a
    #: checkpoint written before the global cap existed restores and recounts (a class attribute)
    _inflight_total: int | None = None
    #: detector pattern -> the bundle it was loaded from (``name@sha256``); class default for old
    #: checkpoints
    _detector_sources: dict[str, str] = {}  # noqa: RUF012 (replaced per instance, never mutated)

    #: running count of deduplication ids over all streams (None: recount; a class attribute so
    #: that older checkpoints restore)
    _dedup_total: int | None = None

    def _inflight(self) -> int:
        """Request records held in memory: open, and finished but waiting for their window to
        close (up to width + allowed_lateness after they finish). The in-flight caps count these,
        because they bound memory, not concurrency (review 02, defect 1)."""
        if self._inflight_total is None:
            self._inflight_total = sum(len(s.records) for s in self.streams.values())
        return self._inflight_total

    def _dedup(self) -> int:
        if self._dedup_total is None:
            self._dedup_total = sum(len(s.retired) for s in self.streams.values())
        return self._dedup_total

    def __init__(self, cfg: EngineConfig, slos: SLOConfig | None = None,
                 detectors: Mapping[str, Detector] | None = None) -> None:  # fmt: skip
        self.cfg = cfg.validate()
        self.slos = slos
        self._detector_templates: dict[str, Detector] = dict(detectors or {})
        self.streams: dict[str, _Stream] = {}
        self.next_k: int | None = None
        self.clock = -math.inf
        self.alerts = AlertTracker(cfg.policy)
        self.incidents = IncidentManager(cfg.incidents)
        self.counts = dict.fromkeys(STATUSES, 0)
        self.windows_closed = 0
        self.retired_streams = 0
        self.detector_failures = 0

    # -- helpers -----------------------------------------------------------------------------------

    def window_of(self, t: float) -> int:
        return math.floor((t - self.cfg.t0) / self.cfg.width_s)

    def window_start(self, k: int) -> float:
        return self.cfg.t0 + k * self.cfg.width_s

    @property
    def watermark(self) -> float:
        return self.clock - self.cfg.allowed_lateness_s

    def _admit_stream(self, name: str) -> _Stream | str:
        st = self.streams.get(name)
        if st is not None:
            return st
        if not any(fnmatch.fnmatchcase(name, p) for p in self.cfg.stream_patterns):
            return "unknown_stream"
        if len(self.streams) >= self.cfg.max_streams:
            return "stream_limit"
        assert self.next_k is not None
        det, source = None, None
        for pattern, tmpl in self._detector_templates.items():
            if fnmatch.fnmatchcase(name, pattern):
                det, source = _clone_detector(tmpl), self._detector_sources.get(pattern)
                break
        specs = self.slos.for_stream(name) if self.slos is not None else ()
        st = _Stream(name, self.next_k, specs, self.cfg, det)
        st.detector_source = source
        self.streams[name] = st
        return st

    def set_detectors(self, templates: Mapping[str, Detector],
                      sources: Mapping[str, str]) -> list[str]:  # fmt: skip
        """Install the configured detectors (pattern -> fitted detector, and the bundle each came
        from) on a running or restored engine, and return what changed (review 05, R7: a new
        detector used to reach only streams created after it, so a monitor had to start from
        an empty state to use one).

        Per existing stream: a detector from the same bundle keeps its state; a missing, failed
        or different one is replaced by a fresh copy of the configured detector (its threshold
        and pending labels start again, and ``DetectorFailed`` clears); a detector no pattern
        configures any more is removed. A detector restored from a checkpoint that predates the
        recorded source is kept and adopts the configured source."""
        changes = []
        self._detector_templates = dict(templates)
        self._detector_sources = dict(sources)
        for name, st in self.streams.items():
            pattern = next((p for p in templates if fnmatch.fnmatchcase(name, p)), None)
            if pattern is None:
                if st.detector is not None or st.detector_error is not None:
                    st.detector, st.detector_error, st.detector_source = None, None, None
                    st.pending_labels.clear()
                    changes.append(f"stream {name}: detector removed")
                continue
            source = sources.get(pattern)
            if st.detector is not None and st.detector_source in (source, None):
                st.detector_source = source  # unchanged (or of unknown origin): keeps its state
                continue
            why = ("replaced: bundle changed" if st.detector is not None
                   else "re-attached after a failure" if st.detector_error is not None
                   else "attached")  # fmt: skip
            st.detector = _clone_detector(templates[pattern])
            st.detector_error, st.detector_source = None, source
            st.pending_labels.clear()
            changes.append(f"stream {name}: detector {why} (fresh state)")
        return changes

    def _init_clock(self, t: float) -> None:
        if self.next_k is None:
            self.next_k = self.window_of(t - self.cfg.allowed_lateness_s)

    # -- input -------------------------------------------------------------------------------------

    def ingest(self, events: Iterable[Event]) -> dict[str, int]:
        """Apply events in order; return how many ended in each status (see ``STATUSES``)."""
        out = dict.fromkeys(STATUSES, 0)
        cfg = self.cfg
        timeout = cfg.request_timeout_s
        for ev in events:
            if self.next_k is None:
                self._init_clock(ev.t if math.isinf(self.clock) else min(ev.t, self.clock))
            assert self.next_k is not None
            if not math.isinf(self.clock) and ev.t > self.clock + cfg.max_future_s:
                status = "future"
            else:
                got = self._admit_stream(ev.stream)
                if isinstance(got, str):
                    status = got
                else:
                    status = self._apply(got, ev, timeout)
                    got.totals[status] += 1
            out[status] += 1
        for k, v in out.items():
            self.counts[k] += v
        return out

    def _apply(self, st: _Stream, ev: Event, timeout: float) -> str:
        assert self.next_k is not None
        rid = ev.request_id
        rec = st.records.get(rid)
        if rec is None:
            retired = st.retired.get(rid)
            if retired is not None:
                return "late_after_expiry" if retired[1] else "duplicate"
            if ev.phase.terminal and self.window_of(ev.t) < self.next_k:
                # late, and never seen: remember its id (within the deduplication bound), so an
                # earlier event of the same request delivered after it is not taken for a new
                # request that would later be reported missing (final review 06)
                if self._dedup() < self.cfg.max_dedup_total:
                    self._retire_late(st, rid)
                return "late"
            if self.window_of(ev.t + timeout) < self.next_k:
                # an unknown request whose timeout has already passed: tracking it could only
                # produce a phantom "missing" request (e.g. a duplicate delivered after its id was
                # forgotten), so it is late. With dedup_retention >= request_timeout this is the
                # only way such an event can arrive.
                return "late"
            if len(st.records) >= self.cfg.max_inflight_per_stream:
                return "inflight_full"
            total = self._inflight()
            if total >= self.cfg.max_inflight_total:
                return "inflight_full"
            if self._dedup() >= self.cfg.max_dedup_total:
                return "inflight_full"
            self._inflight_total = total + 1
            rec = st.records[rid] = RequestRecord(ev.t)
            k_exp = max(self.window_of(ev.t + timeout), self.next_k)
            st.expiry_index.setdefault(k_exp, []).append(rid)
            _expiry_of(st)[rid] = k_exp
        elif ev.phase.terminal and rec.terminal is None and self.window_of(ev.t) < self.next_k:
            # Its window has closed: count it late and retire the request now. Kept open, it
            # was reported a second time, as missing, when its timeout expired (final review 06):
            # it had a terminal event within the timeout, so by definition it is not missing.
            self._retire_late(st, rid)
            return "late"
        else:
            # The request expires at its *earliest* event plus the timeout, whatever order its
            # events arrive in: an earlier event delivered later moves the expiry earlier (keyed
            # on the first event received, the window of a missing request depended on the
            # delivery order: review 05, M8).
            k_new = max(self.window_of(ev.t + timeout), self.next_k)
            exp = _expiry_of(st)
            if k_new < exp.get(rid, k_new + 1) and rec.terminal is None:
                st.expiry_index.setdefault(k_new, []).append(rid)
                exp[rid] = k_new
        res = rec.apply(ev)
        if res == APPLIED:
            if ev.phase.terminal:
                st.term_index.setdefault(self.window_of(ev.t), []).append(rid)
            if ev.t > st.last_event_t:
                st.last_event_t = ev.t
            return "applied"
        if res == DUPLICATE:
            return "duplicate"
        if res == CONFLICT:
            return "conflict"
        assert res == ORDER
        return "order"

    def advance_limit(self, now: float) -> float:
        """The latest time not after ``now`` that :meth:`advance` accepts: one that closes at
        most ``max_close_per_advance`` windows. A service catching up after a long outage ticks
        to this time repeatedly instead of being refused (every tick it journals is valid)."""
        if self.next_k is None or not math.isfinite(now):
            return now
        target = self.window_of(now - self.cfg.allowed_lateness_s)
        if target - self.next_k <= self.cfg.max_close_per_advance:
            return now
        return max(self.clock, self.window_start(self.next_k + self.cfg.max_close_per_advance)
                   + self.cfg.allowed_lateness_s)  # fmt: skip

    def advance(self, now: float, close: bool = True) -> list[Any]:
        """Move the processing clock to ``now`` and close every window the watermark passed.

        With ``close=False`` only the clock moves (so events newer than it are not refused as
        future) and no window closes: a recovering service holds its windows open this way for
        a grace period, so telemetry the gateways buffered during the outage still counts.

        Returns the outputs in order: :class:`WindowRecord`, :class:`LabelRecord`,
        :class:`~sit.ops.alerting.AlertTransition`, :class:`~sit.ops.alerting.Notification`."""
        if not math.isfinite(now):
            raise EngineError(f"now must be finite, got {now!r}")
        if now < self.clock:
            return []  # the clock never moves back (a stepped-back clock waits for itself)
        if self.next_k is None:
            self._init_clock(now)
        assert self.next_k is not None
        if not close:
            self.clock = now
            return []
        target = self.window_of(now - self.cfg.allowed_lateness_s)  # windows < target close
        n = target - self.next_k
        if n > self.cfg.max_close_per_advance:
            # A clock that jumps this far is in the wrong unit. Windows that lag behind a clock a
            # start-up grace already moved (close=False) close in steps instead: refusing them
            # left every later tick refused and no window closing again (final review 06).
            lag = self.window_of(self.clock - self.cfg.allowed_lateness_s)
            if target - max(self.next_k, lag) > self.cfg.max_close_per_advance:
                raise EngineError(
                    f"advancing to {now} would close {n} windows (max_close_per_advance="
                    f"{self.cfg.max_close_per_advance}): is the clock in the right unit? "
                    "Nothing changed"
                )
            target = self.next_k + self.cfg.max_close_per_advance
        self.clock = now
        out: list[Any] = []
        while self.next_k < target:
            out.extend(self._close(self.next_k))
            self.next_k += 1
        return out

    # -- window close ------------------------------------------------------------------------------

    def _close(self, k: int) -> list[Any]:
        t_start = self.window_start(k)
        t_end = t_start + self.cfg.width_s
        out: list[Any] = []
        signals: list[Signal] = []
        for name in sorted(self.streams):
            st = self.streams[name]
            rec, labels = self._close_stream(st, k, t_start, t_end)
            out.append(rec)
            out.extend(labels)
            signals.extend(self._signals(st, rec))
        self.windows_closed += 1
        transitions: list[AlertTransition] = self.alerts.update(t_end, signals)
        notes: list[Notification] = self.alerts.notify(t_end)
        out.extend(transitions)
        out.extend(notes)
        if self.cfg.incidents_from_notifications:
            for n in notes:
                self.incidents.on_notification(n, at=self.clock)
        self.incidents.tick(t_end, at=self.clock)
        self._retire_idle(t_end)
        return out

    def _retire_late(self, st: _Stream, rid: str) -> None:
        """Retire a request whose terminal event arrived after its window closed (forgetting its
        open record, if it has one); its id is kept for deduplication like a finished request's."""
        assert self.next_k is not None
        if st.records.pop(rid, None) is not None and self._inflight_total is not None:
            self._inflight_total -= 1
        _expiry_of(st).pop(rid, None)
        retain = self.next_k + max(1, math.ceil(self.cfg.dedup_retention_s / self.cfg.width_s))
        st.retired[rid] = (retain, False)
        st.retire_index.setdefault(retain, []).append(rid)
        if self._dedup_total is not None:
            self._dedup_total += 1

    def _close_stream(self, st: _Stream, k: int, t_start: float,
                      t_end: float) -> tuple[WindowRecord, list[LabelRecord]]:  # fmt: skip
        cfg = self.cfg
        retain = k + max(1, math.ceil(cfg.dedup_retention_s / cfg.width_s))
        finished: list[RequestRecord] = []
        exp = _expiry_of(st)
        for rid in st.expiry_index.pop(k, ()):  # in-flight requests whose timeout expired
            r = st.records.get(rid)
            if r is None or r.terminal is not None or exp.get(rid, k) != k:
                continue  # finished, or its expiry moved to an earlier window
            exp.pop(rid, None)
            r.outcome = Outcome.MISSING
            finished.append(r)
            del st.records[rid]
            if self._inflight_total is not None:
                self._inflight_total -= 1
            st.retired[rid] = (retain, True)
            st.retire_index.setdefault(retain, []).append(rid)
            if self._dedup_total is not None:
                self._dedup_total += 1
        for rid in st.term_index.pop(k, ()):
            r = st.records.pop(rid, None)
            if r is None:
                continue
            if self._inflight_total is not None:
                self._inflight_total -= 1
            exp.pop(rid, None)
            finished.append(r)
            st.retired[rid] = (retain, False)
            st.retire_index.setdefault(retain, []).append(rid)
            if self._dedup_total is not None:
                self._dedup_total += 1
        for rid in st.retire_index.pop(k, ()):
            got = st.retired.get(rid)
            if got is not None and got[0] == k:
                del st.retired[rid]
                if self._dedup_total is not None:
                    self._dedup_total -= 1

        counts = dict.fromkeys((o.value for o in _OUTCOMES), 0)
        sk = {m: DDSketch(cfg.sketch_eps) for m in ("e2e", "ttft", "queue")}
        sums = dict.fromkeys(("e2e", "ttft", "queue"), 0.0)
        slo_counts = [[0, 0, 0, 0] for _ in st.slo_states]
        latency_slos = [i for i, s in enumerate(st.slo_states) if s.spec.sli_type == "latency"]
        out_tokens = good_req = good_tok = ttft_missing = arrival_missing = 0
        for r in finished:
            o = r.outcome
            assert o is not None
            counts[o.value] += 1
            e2e, ttft, queue = r.e2e(), r.ttft(), r.queue()
            applicable = r.ttft_applicable()
            if o is Outcome.OK:
                if r.t_arrival is None:
                    arrival_missing += 1
                if applicable and ttft is None:
                    ttft_missing += 1
                for m, v in (("e2e", e2e), ("ttft", ttft), ("queue", queue)):
                    if v is not None and v >= 0:
                        sk[m].add(v)
                        sums[m] += v
                out_tokens += r.output_tokens or 0
            cls = [s.spec.classify(o, e2e, ttft, queue, applicable) for s in st.slo_states]
            for i, ci in enumerate(cls):
                slo_counts[i][ci] += 1
            if o is Outcome.OK and all(cls[i] != Classification.BAD for i in latency_slos):
                good_req += 1
                good_tok += r.output_tokens or 0

        inflight = queued = 0
        for r in st.records.values():
            if r.open_at(t_end):
                inflight += 1
                if not r.started_by(t_end):
                    queued += 1

        probs = cfg.probs
        nan_q = tuple(math.nan for _ in probs)
        latency: dict[str, tuple[int, tuple[float, ...]]] = {}
        for m, sketch in sk.items():
            latency[m] = (sketch.count,
                          tuple(sketch.quantiles(probs)) if sketch.count else nan_q)  # fmt: skip
        a = cfg.alerts
        n_metric, q_metric = latency[a.latency_metric]
        q_level = q_metric[probs.index(a.window_quantile)]
        determined = n_metric >= a.n_min and math.isfinite(q_level)
        breach = bool(determined and a.window_slo_s is not None and q_level > a.window_slo_s)

        burn: dict[str, dict[str, float | None]] = {}
        consumed: dict[str, float | None] = {}
        slo_out: dict[str, tuple[int, int, int, int]] = {}
        st.last_evals = []
        for s, c in zip(st.slo_states, slo_counts, strict=True):
            good, bad, excluded, missing = c[0], c[1], c[2], c[3]
            s.push(good, bad, missing)
            slo_out[s.spec.name] = (good, bad, missing, excluded)
            evals = s.evaluate()
            st.last_evals.append(evals)
            st_burn: dict[str, float | None] = {}
            for ev in evals:
                st_burn[f"{ev.rule.name}:long"] = ev.burn_long
                st_burn[f"{ev.rule.name}:short"] = ev.burn_short
            burn[s.spec.name] = st_burn
            consumed[s.spec.name] = s.budget_consumed()

        failed = counts["error"] + counts["timeout"] + counts["rejected"]
        valid = failed + counts["ok"]
        st.errors.push(valid, failed)

        score = threshold = None
        alarm: bool | None = None
        labels: list[LabelRecord] = []
        d = None
        if st.detector is not None:
            mean = sums[a.latency_metric] / n_metric if n_metric else math.nan
            ws = WindowSummary(index=k - st.first_k, t_start=t_start, n=n_metric, probs=probs,
                               q=q_metric, mean=mean)  # fmt: skip
            det = st.detector
            try:
                d = det.update(ws)
            except Exception as e:
                # The detector refuses every later window once an update failed (its state is
                # undefined), so it is dropped; DetectorFailed stays firing until the operator
                # restores it from a checkpoint or restarts the stream's state.
                st.detector = None
                st.detector_error = f"{type(e).__name__}: {e}"
                self.detector_failures += 1
                d = None
        if st.detector is not None and d is not None:
            score, threshold, alarm = d.score, d.threshold, d.alarm
            # the label rule of the detector itself (its own SLO, n_min and p-level)
            p_det = q_metric[probs.index(det.p_level)] if det.p_level in probs else math.nan
            det_determined = n_metric >= det.n_min and math.isfinite(p_det)
            st.pending_labels.append((k, det_determined, bool(d.in_breach)))
            h = st.detector.horizon
            if len(st.pending_labels) > h:
                # window k0's label is known now that its horizon (the next h windows) closed:
                # the same rule the detector applies to its calibrator (sit.detector)
                k0, d0, b0 = st.pending_labels.popleft()
                if b0:
                    lab = "in_breach"
                elif any(bb for _, _, bb in st.pending_labels):
                    lab = "breach_ahead"
                elif d0 and all(dd for _, dd, _ in st.pending_labels):
                    lab = "normal"
                else:
                    lab = "undetermined"
                labels.append(LabelRecord(st.name, k0, k, lab))

        st.windows += 1
        n_finished = len(finished)
        if n_finished == 0:
            st.empty_run += 1
        else:
            st.empty_run = 0
            st.had_traffic = True
        rec = WindowRecord(
            stream=st.name, index=k, t_start=t_start, t_end=t_end, counts=counts,
            latency=latency, probs=probs, slo=slo_out, burn=burn, budget_consumed=consumed,
            output_tokens=out_tokens, goodput_requests=good_req, goodput_tokens=good_tok,
            ttft_missing=ttft_missing, arrival_missing=arrival_missing, inflight=inflight,
            queued=queued, determined=determined, breach=breach, score=score,
            threshold=threshold, alarm=alarm,
            latency_mean={m: (sums[m] / sk[m].count if sk[m].count else math.nan) for m in sk},
        )  # fmt: skip
        return rec, labels

    # -- alert conditions --------------------------------------------------------------------------

    def _signals(self, st: _Stream, rec: WindowRecord) -> list[Signal]:
        a = self.cfg.alerts
        out: list[Signal] = []
        base = (("stream", st.name),)
        for s, evals in zip(st.slo_states, st.last_evals, strict=True):
            spec = s.spec
            name = ("AvailabilityBurnRate" if spec.sli_type == "availability"
                    else "TTFTBurnRate" if spec.metric == "ttft" else "LatencyBurnRate")  # fmt: skip
            for ev in evals:
                lb = (*base, ("slo", spec.name), ("window", ev.rule.name))
                out.append(Signal(name, tuple(sorted(lb)), ev.rule.severity, ev.firing,
                                  ev.burn_long,
                                  f"{spec.name}: burn {ev.burn_long or 0:.1f}x over "
                                  f"{ev.rule.name.split('-')[0]} (threshold {ev.rule.burn_rate}x)"))  # fmt: skip
        v_err, f_err = st.errors.totals(st.err_win)
        ratio = f_err / v_err if v_err else 0.0
        out.append(Signal("HighErrorRate", base, "ticket",
                          v_err >= a.error_rate_min_events and ratio > a.error_rate_threshold,
                          ratio, f"error ratio {ratio:.1%} over {a.error_rate_window_s:g}s"))  # fmt: skip
        v_una, f_una = st.errors.totals(st.una_win)
        success = (v_una - f_una) / v_una if v_una else 1.0
        out.append(Signal("ServiceUnavailable", base, "page",
                          v_una >= a.unavailable_min_events
                          and success <= a.unavailable_max_success,
                          success, f"success ratio {success:.1%} over {a.unavailable_window_s:g}s"))  # fmt: skip
        if a.window_slo_s is not None:
            n, q = rec.latency[a.latency_metric]
            qv = q[rec.probs.index(a.window_quantile)]
            out.append(Signal("TailLatencyBreach", base, "ticket", rec.breach,
                              qv if math.isfinite(qv) else None,
                              f"window p{round(a.window_quantile * 100)} {a.latency_metric} "
                              f"{qv:.3g}s > {a.window_slo_s:g}s (n={n})"))  # fmt: skip
        if st.detector_error is not None:
            out.append(Signal("DetectorFailed", base, "ticket", True, None,
                              f"SIT detector disabled after an error: {st.detector_error}"[:300]))  # fmt: skip
        if rec.alarm is not None:
            out.append(Signal("SITEarlyWarning", base, a.sit_severity, bool(rec.alarm),
                              rec.score, f"SIT score {rec.score:.3g} > {rec.threshold:.3g}"))  # fmt: skip
        if a.max_inflight is not None:
            out.append(Signal("HighConcurrency", base, "ticket", rec.inflight > a.max_inflight,
                              float(rec.inflight), f"{rec.inflight} requests in flight"))  # fmt: skip
        if a.max_queue is not None:
            out.append(Signal("QueueBuildup", base, "ticket", rec.queued > a.max_queue,
                              float(rec.queued), f"{rec.queued} requests queued"))  # fmt: skip
        n_fin = sum(rec.counts.values())
        missing = rec.counts["missing"] + rec.ttft_missing
        share = missing / n_fin if n_fin else 0.0
        out.append(Signal("TelemetryLoss", base, "ticket",
                          n_fin >= a.missing_min_events and share > a.max_missing_share, share,
                          f"{share:.1%} of finished requests lack telemetry"))  # fmt: skip
        out.append(Signal("StreamSilent", base, "ticket",
                          st.had_traffic and st.empty_run >= a.silent_windows,
                          float(st.empty_run),
                          f"no finished requests for {st.empty_run} windows"))  # fmt: skip
        return out

    def _retire_idle(self, t_end: float) -> None:
        ttl = self.cfg.stream_idle_ttl_s
        for name in [n for n, s in self.streams.items()
                     if not s.records and s.last_event_t < t_end - ttl and s.windows > 0]:  # fmt: skip
            if self._dedup_total is not None:
                self._dedup_total -= len(self.streams[name].retired)
            del self.streams[name]
            self.retired_streams += 1

    # -- configuration changes ---------------------------------------------------------------------

    IMMUTABLE = ("width_s", "t0", "probs", "sketch_eps")

    def reconfigure(self, cfg: EngineConfig, slos: SLOConfig | None) -> list[str]:
        """Apply a validated new configuration between inputs; return what changed.

        The window grid and the sketch accuracy cannot change in place (windows would stop being
        comparable): those fields raise :class:`EngineError` and nothing changes. An SLO whose
        definition is unchanged keeps its rolling counts and budget; a new or changed SLO starts
        empty (its burn rates warm up again), which the returned summary says."""
        cfg.validate()
        bad = [f for f in self.IMMUTABLE if getattr(cfg, f) != getattr(self.cfg, f)]
        if bad:
            raise EngineError(f"cannot change {bad} on a running engine: start a new state")
        changes = [f"engine revision {self.cfg.revision} -> {cfg.revision}"]
        old_specs = {s.name: s for s in (self.slos.slos if self.slos else ())}
        new_specs = {s.name: s for s in (slos.slos if slos else ())}
        for name in sorted(set(old_specs) | set(new_specs)):
            o, n = old_specs.get(name), new_specs.get(name)
            if o != n:
                changes.append(f"slo {name}: " + ("added" if o is None else "removed" if n is None
                                                  else "changed, history reset"))  # fmt: skip
        new_windows = (cfg.alerts.error_rate_window_s, cfg.alerts.unavailable_window_s)
        old_windows = (self.cfg.alerts.error_rate_window_s, self.cfg.alerts.unavailable_window_s)
        for st in self.streams.values():
            if new_windows != old_windows:
                st.err_win = round(new_windows[0] / cfg.width_s)
                st.una_win = round(new_windows[1] / cfg.width_s)
                st.errors = RollingCounts([st.err_win, st.una_win])
            keep = {s.spec.name: s for s in st.slo_states}
            specs = slos.for_stream(st.name) if slos is not None else ()
            st.slo_states = [keep[s.name] if s.name in keep and keep[s.name].spec == s
                             else SLOState(s, cfg.width_s, cfg.budget_bucket_s) for s in specs]  # fmt: skip
            st.last_evals = []
        self.cfg = cfg
        self.slos = slos
        self.alerts.policy = cfg.policy
        self.incidents.policy = cfg.incidents
        return changes

    # -- introspection -----------------------------------------------------------------------------

    def stats(self) -> dict[str, Any]:
        return {
            "streams": len(self.streams),
            "windows_closed": self.windows_closed,
            "next_window": self.next_k,
            "clock": self.clock,
            "watermark": self.watermark,
            "records": sum(len(s.records) for s in self.streams.values()),
            "dedup_entries": sum(len(s.retired) for s in self.streams.values()),
            "counts": dict(self.counts),
            "alerts_firing": len(self.alerts.firing()),
            "incidents_open": len(self.incidents.open_incidents()),
            "retired_streams": self.retired_streams,
        }


def _clone_detector(tmpl: Detector) -> Detector:
    """A fresh detector with the template's fitted model and calibrator (state not shared)."""
    return Detector(tmpl.model, tmpl.calibrator, slo=tmpl.slo, n_min=tmpl.n_min,
                    horizon=tmpl.horizon, p_level=tmpl.p_level)  # fmt: skip
