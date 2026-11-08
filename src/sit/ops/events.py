"""Request-lifecycle events: the monitor's input, with strict validation.

A producer (an API gateway, an inference server's access log, a trace replayer) reports what
happened to each request as **lifecycle events**. Each event names its stream (one monitored
service or model), the request, a phase and the time the phase was reached on the producer's
clock (seconds; every producer of a stream must use the same clock)::

    {"stream": "chat/llama", "id": "r-17", "phase": "arrived",     "t": 1730000000.000}
    {"stream": "chat/llama", "id": "r-17", "phase": "first_token", "t": 1730000000.310}
    {"stream": "chat/llama", "id": "r-17", "phase": "completed",   "t": 1730000002.900,
     "output_tokens": 128}

The phases are the lifecycle the monitor distinguishes (``docs/platform/SEMANTICS.md``):

=================  ==========================================================================
``arrived``        the request reached the measurement point (gateway or server)
``admitted``       admission control let it in (it may still wait for a slot)
``started``        execution began (it left the queue)
``first_token``    the first output token was sent
``completed``      terminal: the response finished successfully
``failed``         terminal: an error; ``error_class`` is ``server`` (default) or ``client``
``timed_out``      terminal: a deadline expired before the response finished
``cancelled``      terminal: the client went away before the response finished
``rejected``       terminal: admission control refused the request (load shedding)
=================  ==========================================================================

Two further states are derived by the monitor, never sent: **telemetry missing** (no terminal
event within the request timeout) and **label available** (a window's delayed early-warning label
is known once its horizon has passed).

A producer that only logs finished requests may send one **request summary** instead, which is
expanded into the same events::

    {"stream": "chat/llama", "id": "r-17", "outcome": "ok", "t_arrival": 1730000000.0,
     "t_first_token": 1730000000.31, "t_end": 1730000002.9, "output_tokens": 128}

Every rule here is strict: an invalid record raises :class:`EventError` with a machine-readable
``code`` and nothing is applied. Times must be finite; tokens non-negative integers; a summary's
timestamps must not decrease along the lifecycle.
"""

from __future__ import annotations

import enum
import math
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from itertools import pairwise
from typing import Any

__all__ = [
    "MAX_ID_LEN",
    "MAX_STREAM_LEN",
    "NONTERMINAL",
    "TERMINAL",
    "Event",
    "EventError",
    "Outcome",
    "Phase",
    "parse_record",
    "parse_records",
]

MAX_STREAM_LEN = 128
MAX_ID_LEN = 128
_STREAM_RE = re.compile(rf"^[A-Za-z0-9][A-Za-z0-9_.:/\-]{{0,{MAX_STREAM_LEN - 1}}}$")
_ID_RE = re.compile(rf"^[\x21-\x7e]{{1,{MAX_ID_LEN}}}$")  # printable ASCII, no spaces
_MAX_TOKENS = 10_000_000


class Phase(enum.IntEnum):
    """Lifecycle phases in their natural order; the last five are terminal."""

    ARRIVED = 0
    ADMITTED = 1
    STARTED = 2
    FIRST_TOKEN = 3
    COMPLETED = 4
    FAILED = 5
    TIMED_OUT = 6
    CANCELLED = 7
    REJECTED = 8

    @property
    def terminal(self) -> bool:
        return self >= Phase.COMPLETED

    @property
    def wire(self) -> str:
        return self.name.lower()


TERMINAL = frozenset(p for p in Phase if p.terminal)
NONTERMINAL = tuple(p for p in Phase if not p.terminal)  # in lifecycle order
_PHASE_BY_NAME = {p.wire: p for p in Phase}


class Outcome(str, enum.Enum):
    """How a request ended, as the SLIs see it (``docs/platform/SEMANTICS.md`` section 2)."""

    OK = "ok"
    ERROR = "error"  #: a server-side failure: counts against availability
    CLIENT_ERROR = "client_error"  #: an invalid request: a documented non-service error
    TIMEOUT = "timeout"
    CANCELLED = "cancelled"
    REJECTED = "rejected"  #: shed by admission control: counts against availability
    MISSING = "missing"  #: derived: no terminal event before the request timeout


_OUTCOME_BY_NAME = {o.value: o for o in Outcome if o is not Outcome.MISSING}
_TERMINAL_FOR = {
    Outcome.OK: Phase.COMPLETED,
    Outcome.ERROR: Phase.FAILED,
    Outcome.CLIENT_ERROR: Phase.FAILED,
    Outcome.TIMEOUT: Phase.TIMED_OUT,
    Outcome.CANCELLED: Phase.CANCELLED,
    Outcome.REJECTED: Phase.REJECTED,
}


class EventError(ValueError):
    """An input record is invalid; ``code`` says why (used as a metric label)."""

    CODES = ("not_object", "missing_field", "bad_type", "bad_stream", "bad_id", "bad_time",
             "unknown_phase", "bad_value", "inconsistent", "unknown_field")  # fmt: skip

    def __init__(self, code: str, detail: str) -> None:
        assert code in self.CODES, code
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


@dataclass(frozen=True, slots=True)
class Event:
    """One lifecycle event. ``t`` is the producer's clock, in seconds."""

    stream: str
    request_id: str
    phase: Phase
    t: float
    output_tokens: int | None = None  #: on a terminal event
    input_tokens: int | None = None  #: on ``arrived`` or a terminal event
    error_class: str | None = None  #: on ``failed``: "server" or "client"
    streaming: bool | None = None  #: on ``arrived``: does the request stream tokens?

    @property
    def outcome(self) -> Outcome | None:
        """The outcome a terminal event implies (``None`` for a non-terminal one)."""
        if self.phase is Phase.COMPLETED:
            return Outcome.OK
        if self.phase is Phase.FAILED:
            return Outcome.CLIENT_ERROR if self.error_class == "client" else Outcome.ERROR
        if self.phase is Phase.TIMED_OUT:
            return Outcome.TIMEOUT
        if self.phase is Phase.CANCELLED:
            return Outcome.CANCELLED
        if self.phase is Phase.REJECTED:
            return Outcome.REJECTED
        return None

    def to_wire(self) -> dict[str, Any]:
        """The canonical JSON form (what the journal stores and :func:`parse_record` reads)."""
        d: dict[str, Any] = {"stream": self.stream, "id": self.request_id,
                             "phase": self.phase.wire, "t": self.t}  # fmt: skip
        if self.output_tokens is not None:
            d["output_tokens"] = self.output_tokens
        if self.input_tokens is not None:
            d["input_tokens"] = self.input_tokens
        if self.error_class is not None:
            d["error_class"] = self.error_class
        if self.streaming is not None:
            d["streaming"] = self.streaming
        return d


def _time(obj: Mapping[str, Any], key: str, required: bool) -> float | None:
    if key not in obj or obj[key] is None:
        if required:
            raise EventError("missing_field", f"{key!r} is required")
        return None
    v = obj[key]
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise EventError("bad_type", f"{key!r} must be a number, got {type(v).__name__}")
    v = float(v)
    if not math.isfinite(v):
        raise EventError("bad_time", f"{key!r} must be finite, got {v!r}")
    return v


def _tokens(obj: Mapping[str, Any], key: str) -> int | None:
    if key not in obj or obj[key] is None:
        return None
    v = obj[key]
    if isinstance(v, bool) or not isinstance(v, int):
        raise EventError("bad_type", f"{key!r} must be an integer, got {v!r}")
    if not 0 <= v <= _MAX_TOKENS:
        raise EventError("bad_value", f"{key!r} must be in [0, {_MAX_TOKENS}], got {v}")
    return v


def _ident(obj: Mapping[str, Any]) -> tuple[str, str]:
    stream, rid = obj.get("stream"), obj.get("id")
    if stream is None:
        raise EventError("missing_field", "'stream' is required")
    if rid is None:
        raise EventError("missing_field", "'id' is required")
    if not isinstance(stream, str) or not _STREAM_RE.match(stream):
        raise EventError(
            "bad_stream",
            f"'stream' must match {_STREAM_RE.pattern} (letters, digits, _ . : / -), got {stream!r}",
        )
    if not isinstance(rid, str) or not _ID_RE.match(rid):
        raise EventError("bad_id", f"'id' must be 1-{MAX_ID_LEN} printable ASCII characters")
    return stream, rid


def _flag(obj: Mapping[str, Any], key: str) -> bool | None:
    v = obj.get(key)
    if v is None:
        return None
    if not isinstance(v, bool):
        raise EventError("bad_type", f"{key!r} must be true or false, got {v!r}")
    return v


def _error_class(obj: Mapping[str, Any]) -> str | None:
    v = obj.get("error_class")
    if v is None:
        return None
    if v not in ("server", "client"):
        raise EventError("bad_value", f"'error_class' must be 'server' or 'client', got {v!r}")
    return str(v)


_EVENT_KEYS = frozenset({"stream", "id", "phase", "t", "output_tokens", "input_tokens",
                         "error_class", "streaming"})  # fmt: skip
_SUMMARY_KEYS = frozenset({"stream", "id", "outcome", "t_arrival", "t_admitted", "t_started",
                           "t_first_token", "t_end", "output_tokens", "input_tokens",
                           "error_class", "streaming"})  # fmt: skip


def _check_keys(obj: Mapping[str, Any], allowed: frozenset[str]) -> None:
    extra = [k for k in obj if k not in allowed]
    if extra:
        raise EventError("unknown_field", f"unknown field(s) {sorted(map(str, extra))}")


def _parse_event(obj: Mapping[str, Any]) -> Event:
    _check_keys(obj, _EVENT_KEYS)
    stream, rid = _ident(obj)
    name = obj.get("phase")
    phase = _PHASE_BY_NAME.get(name) if isinstance(name, str) else None
    if phase is None:
        raise EventError("unknown_phase", f"'phase' must be one of {sorted(_PHASE_BY_NAME)}")
    t = _time(obj, "t", required=True)
    assert t is not None
    err = _error_class(obj)
    if err is not None and phase is not Phase.FAILED:
        raise EventError("inconsistent", "'error_class' is only allowed on a 'failed' event")
    out_tok = _tokens(obj, "output_tokens")
    if out_tok is not None and not phase.terminal:
        raise EventError("inconsistent", "'output_tokens' is only allowed on a terminal event")
    return Event(stream, rid, phase, t, out_tok, _tokens(obj, "input_tokens"), err,
                 _flag(obj, "streaming"))  # fmt: skip


def _parse_summary(obj: Mapping[str, Any]) -> list[Event]:
    _check_keys(obj, _SUMMARY_KEYS)
    stream, rid = _ident(obj)
    name = obj.get("outcome")
    outcome = _OUTCOME_BY_NAME.get(name) if isinstance(name, str) else None
    if outcome is None:
        raise EventError("bad_value", f"'outcome' must be one of {sorted(_OUTCOME_BY_NAME)}")
    err = _error_class(obj)
    if outcome is Outcome.CLIENT_ERROR:
        err = "client"
    elif outcome is Outcome.ERROR:
        if err == "client":
            raise EventError("inconsistent", "outcome 'error' with error_class 'client'")
        err = "server"
    elif err is not None:
        raise EventError("inconsistent", "'error_class' is only allowed with an error outcome")
    times = [
        (Phase.ARRIVED, _time(obj, "t_arrival", required=False)),
        (Phase.ADMITTED, _time(obj, "t_admitted", required=False)),
        (Phase.STARTED, _time(obj, "t_started", required=False)),
        (Phase.FIRST_TOKEN, _time(obj, "t_first_token", required=False)),
    ]
    t_end = _time(obj, "t_end", required=True)
    assert t_end is not None
    known = [t for _, t in times if t is not None] + [t_end]
    if any(b < a for a, b in pairwise(known)):
        raise EventError("inconsistent", "summary timestamps decrease along the lifecycle")
    streaming = _flag(obj, "streaming")
    in_tok = _tokens(obj, "input_tokens")
    out: list[Event] = []
    for phase, t in times:
        if t is not None:
            out.append(Event(stream, rid, phase, t, None,
                             in_tok if phase is Phase.ARRIVED else None, None,
                             streaming if phase is Phase.ARRIVED else None))  # fmt: skip
    out.append(Event(stream, rid, _TERMINAL_FOR[outcome], t_end, _tokens(obj, "output_tokens"),
                     None, err if outcome in (Outcome.ERROR, Outcome.CLIENT_ERROR) else None,
                     None))  # fmt: skip
    return out


def parse_record(obj: Any) -> list[Event]:
    """Validate one wire record (a lifecycle event or a request summary) into events.

    Raises :class:`EventError`; nothing is returned for an invalid record."""
    if not isinstance(obj, Mapping):
        raise EventError("not_object", f"a record must be a JSON object, got {type(obj).__name__}")
    if "phase" in obj:
        return [_parse_event(obj)]
    if "outcome" in obj:
        return _parse_summary(obj)
    raise EventError("missing_field", "a record needs 'phase' (an event) or 'outcome' (a summary)")


def parse_records(objs: Iterable[Any]) -> tuple[list[Event], list[tuple[int, EventError]]]:
    """Validate a batch record by record: the valid events, and (position, error) per bad one."""
    events: list[Event] = []
    errors: list[tuple[int, EventError]] = []
    for i, obj in enumerate(objs):
        try:
            events.extend(parse_record(obj))
        except EventError as e:
            errors.append((i, e))
    return events, errors
