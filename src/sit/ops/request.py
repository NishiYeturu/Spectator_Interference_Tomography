"""Per-request lifecycle state: applies events idempotently and checks their order.

A :class:`RequestRecord` collects the phases one request reached. The rules
(``docs/platform/SEMANTICS.md`` section 1):

* The first event for a phase sets that phase's time. The same event again (same phase, same
  time) is a **duplicate** and changes nothing. The same phase with a different time is a
  **conflict**: the first one stays (first arrival wins) and the conflict is counted.
* Times must not decrease along the lifecycle (arrived <= admitted <= started <= first token <=
  terminal) among the phases known so far; an event that would break this is refused as
  **out of order** and counted, so one bad producer clock cannot produce negative latencies.
* The first terminal event decides the outcome. A different terminal event later (a client
  timeout reported after a completion, say) is a conflict and is counted, never applied.

Records are small (``__slots__``) because the engine keeps one per request until the window of
its terminal event closes.
"""

from __future__ import annotations

from sit.ops.events import Event, Outcome, Phase

__all__ = ["APPLIED", "CONFLICT", "DUPLICATE", "ORDER", "RequestRecord"]

APPLIED, DUPLICATE, CONFLICT, ORDER = "applied", "duplicate", "conflict", "order"
_ARR, _ADM, _STA, _FT = (int(Phase.ARRIVED), int(Phase.ADMITTED), int(Phase.STARTED),
                         int(Phase.FIRST_TOKEN))  # fmt: skip


class RequestRecord:
    __slots__ = ("first_seen", "input_tokens", "outcome", "output_tokens", "streaming",
                 "t_end", "terminal", "times")  # fmt: skip

    def __init__(self, first_seen: float) -> None:
        self.times: list[float | None] = [None, None, None, None]
        self.terminal: Phase | None = None
        self.t_end: float | None = None
        self.outcome: Outcome | None = None
        self.output_tokens: int | None = None
        self.input_tokens: int | None = None
        self.streaming: bool | None = None
        self.first_seen = first_seen

    # -- applying events -------------------------------------------------------------------------

    def _in_order(self, idx: int, t: float) -> bool:
        times = self.times
        for j in range(idx):
            tj = times[j]
            if tj is not None and tj > t:
                return False
        for j in range(idx + 1, 4):
            tj = times[j]
            if tj is not None and tj < t:
                return False
        return self.t_end is None or t <= self.t_end

    def apply(self, ev: Event) -> str:
        if ev.phase.terminal:
            if self.terminal is None:
                if not self._in_order(4, ev.t):
                    return ORDER
                self.terminal, self.t_end, self.outcome = ev.phase, ev.t, ev.outcome
                self.output_tokens = ev.output_tokens
                if ev.input_tokens is not None and self.input_tokens is None:
                    self.input_tokens = ev.input_tokens
                return APPLIED
            if self.terminal is ev.phase and self.t_end == ev.t and self.outcome is ev.outcome:
                return DUPLICATE
            return CONFLICT
        idx = int(ev.phase)
        cur = self.times[idx]
        if cur is None:
            if not self._in_order(idx, ev.t):
                return ORDER
            self.times[idx] = ev.t
            if idx == _ARR:
                if ev.streaming is not None:
                    self.streaming = ev.streaming
                if ev.input_tokens is not None:
                    self.input_tokens = ev.input_tokens
            if ev.t < self.first_seen:
                self.first_seen = ev.t
            return APPLIED
        return DUPLICATE if cur == ev.t else CONFLICT

    # -- derived quantities ----------------------------------------------------------------------

    @property
    def t_arrival(self) -> float | None:
        return self.times[_ARR]

    def e2e(self) -> float | None:
        a = self.times[_ARR]
        return None if a is None or self.t_end is None else self.t_end - a

    def ttft(self) -> float | None:
        a, f = self.times[_ARR], self.times[_FT]
        return None if a is None or f is None else f - a

    def queue(self) -> float | None:
        a, s = self.times[_ARR], self.times[_STA]
        return None if a is None or s is None else s - a

    def ttft_applicable(self) -> bool:
        """TTFT applies to streaming requests that produced output. A request the producer marked
        as not streaming, or one that completed with zero output tokens (the model stopped at
        once), has no first token to time. Otherwise a missing first-token event is missing
        telemetry, never a fast request. (Found in the first live run: 19 of 80 completions of a
        degenerate prompt returned no token and were wrongly reported as telemetry loss.)"""
        if self.streaming is False:
            return False
        return not (self.outcome is Outcome.OK and self.output_tokens == 0)

    def started_by(self, t: float) -> bool:
        s = self.times[_STA]
        f = self.times[_FT]
        return (s is not None and s <= t) or (f is not None and f <= t)

    def open_at(self, t: float) -> bool:
        """In flight at time ``t``: arrived at or before ``t`` and not finished by then."""
        a = self.times[_ARR]
        start = a if a is not None else self.first_seen
        return start <= t and (self.t_end is None or self.t_end > t)
