"""Incident workflow: one incident per alert group, with a machine-generated timeline.

Notifications (from the engine's own alert policy, or from Alertmanager's webhook) open and
update incidents; operators acknowledge, annotate, classify and resolve them through the API; the
action controller records what it did. Every change is appended to the incident's timeline with
the time it happened, so a drill or a real incident leaves a complete, ordered record
(``sit incidents show INC-00007``).

States and transitions (``docs/platform/SEMANTICS.md`` section 9)::

    open --ack--> acknowledged --action started--> mitigating --action done--> monitoring
      \\______________________________________________________________________/
                         all alerts clear for resolve_after -> resolved
    resolved (by the policy) --alert fires again within reopen_window--> open (reopened)

An incident an operator resolved is never reopened: the operator has said the problem is over,
so a later alert opens a new incident (and the action controller, whose executions are keyed by
incident, may act again). Reopening is only for incidents the policy closed on its own, so that a
flapping alert does not produce a stream of incidents.

An incident is keyed by the notification group without its severity, so a ticket and a page for
the same stream are one incident whose severity is the highest seen. A page that is not
acknowledged within ``ack_timeout`` is marked escalated (once).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from sit.ops.alerting import Labels, Notification

__all__ = ["Incident", "IncidentError", "IncidentManager", "IncidentPolicy"]

STATES = ("open", "acknowledged", "mitigating", "monitoring", "resolved")
CLASSES = ("true_positive", "false_positive", "drill", "unclear")
_RANK = {"info": 0, "ticket": 1, "page": 2}


#: timeline entries kept per incident; later entries are counted, not kept, except these
MAX_TIMELINE = 2000
_ALWAYS_LOGGED = frozenset({"resolved", "reopened", "acknowledged", "escalated", "classified"})


class IncidentError(ValueError):
    pass


@dataclass(frozen=True)
class IncidentPolicy:
    resolve_after_s: float = 300.0
    reopen_window_s: float = 1800.0
    ack_timeout_s: float = 900.0


@dataclass
class Incident:
    id: str
    key: Labels
    severity: str
    state: str
    opened_at: float
    acknowledged_at: float | None = None
    mitigation_started_at: float | None = None
    resolved_at: float | None = None
    clear_since: float | None = None
    escalated: bool = False
    classification: str | None = None
    reopened: int = 0
    #: "policy" (closed after resolve_after) or the operator who resolved it
    resolved_by: str | None = None
    #: timeline entries not kept because the timeline reached MAX_TIMELINE
    timeline_dropped: int = 0
    active_groups: set[Labels] = field(default_factory=set)
    alerts: set[tuple[str, Labels]] = field(default_factory=set)
    timeline: list[dict[str, Any]] = field(default_factory=list)

    def log(self, t: float, kind: str, at: float | None = None, **detail: Any) -> None:
        """``t``: when it happened on the event-time clock (a window end, or the time of an
        operator command); ``at``: when the monitor decided it (its processing clock)."""
        if len(self.timeline) >= MAX_TIMELINE and kind not in _ALWAYS_LOGGED:
            self.timeline_dropped += 1  # a notification flood must not grow the state forever
            return
        entry = {"t": t, "type": kind, **detail}
        if at is not None:
            entry["at"] = at
        self.timeline.append(entry)

    def summary(self) -> dict[str, Any]:
        return {"id": self.id, "key": dict(self.key), "severity": self.severity,
                "state": self.state, "opened_at": self.opened_at,
                "acknowledged_at": self.acknowledged_at,
                "mitigation_started_at": self.mitigation_started_at,
                "resolved_at": self.resolved_at, "escalated": self.escalated,
                "classification": self.classification, "reopened": self.reopened,
                "resolved_by": self.resolved_by,
                "alerts": sorted(f"{n}{dict(lb)}" for n, lb in self.alerts),
                "timeline_entries": len(self.timeline),
                "timeline_dropped": self.timeline_dropped}  # fmt: skip

    def full(self) -> dict[str, Any]:
        return {**self.summary(), "timeline": list(self.timeline)}


class IncidentManager:
    #: at most this many incidents open at once; a notification that would open another is
    #: counted in ``counts["refused"]`` and dropped (review 10, R3). A class attribute, so that
    #: checkpoints written before the limit existed restore unchanged.
    max_open: int = 1000

    def __init__(self, policy: IncidentPolicy | None = None, max_closed: int = 1000) -> None:
        self.policy = policy or IncidentPolicy()
        self.incidents: dict[str, Incident] = {}
        self._by_key: dict[Labels, str] = {}  #: latest incident per key
        self._seq = 0
        self.max_closed = max_closed
        self.counts = {"opened": 0, "reopened": 0, "resolved": 0, "escalated": 0,
                       "acknowledged": 0}  # fmt: skip

    @staticmethod
    def _key(group: Labels) -> Labels:
        return tuple((k, v) for k, v in group if k != "severity")

    def _new(self, t: float, key: Labels, severity: str) -> Incident:
        self._seq += 1
        inc = Incident(id=f"INC-{self._seq:05d}", key=key, severity=severity, state="open",
                       opened_at=t)  # fmt: skip
        self.incidents[inc.id] = inc
        self._by_key[key] = inc.id
        self.counts["opened"] += 1
        self._trim()
        return inc

    def _trim(self) -> None:
        closed = [i for i in self.incidents.values() if i.state == "resolved"]
        excess = len(closed) - self.max_closed
        for inc in sorted(closed, key=lambda i: i.opened_at)[: max(0, excess)]:
            del self.incidents[inc.id]
            if self._by_key.get(inc.key) == inc.id:
                del self._by_key[inc.key]  # the index must not outgrow the incidents it indexes

    def current(self, key: Labels) -> Incident | None:
        iid = self._by_key.get(key)
        return self.incidents.get(iid) if iid else None

    # -- notifications ---------------------------------------------------------------------------

    def on_notification(self, n: Notification, at: float | None = None) -> Incident | None:
        key = self._key(n.group)
        inc = self.current(key)
        if n.kind == "resolved":
            if inc is None or inc.state == "resolved":
                return inc
            inc.active_groups.discard(n.group)
            inc.log(n.t, "alerts_resolved", at, severity=n.severity,
                    alerts=[a for a, _ in n.alerts])  # fmt: skip
            if not inc.active_groups:
                inc.clear_since = n.t
            return inc
        if inc is None or (
            inc.state == "resolved"
            and inc.resolved_at is not None
            and (n.t - inc.resolved_at > self.policy.reopen_window_s
                 or inc.resolved_by not in (None, "policy"))
        ):  # fmt: skip
            if len(self.open_incidents()) >= self.max_open:
                self.counts["refused"] = self.counts.get("refused", 0) + 1
                return None
            inc = self._new(n.t, key, n.severity)
            inc.log(n.t, "opened", at, severity=n.severity, notification=n.kind,
                    alerts=[a for a, _ in n.alerts])  # fmt: skip
        elif inc.state == "resolved":
            inc.state, inc.resolved_at, inc.resolved_by = "open", None, None
            inc.reopened += 1
            self.counts["reopened"] += 1
            inc.log(n.t, "reopened", at, severity=n.severity, alerts=[a for a, _ in n.alerts])
        else:
            inc.log(n.t, f"notification_{n.kind}", at, severity=n.severity,
                    alerts=[a for a, _ in n.alerts])  # fmt: skip
        if _RANK.get(n.severity, 0) > _RANK.get(inc.severity, 0):
            inc.log(n.t, "severity_raised", at, old=inc.severity, new=n.severity)
            inc.severity = n.severity
        inc.active_groups.add(n.group)
        inc.alerts.update(n.alerts)
        inc.clear_since = None
        return inc

    def tick(self, t: float, at: float | None = None) -> list[Incident]:
        """Time-driven transitions at ``t``: resolution after the hold, page escalation."""
        changed = []
        for inc in self.incidents.values():
            if inc.state == "resolved":
                continue
            if inc.clear_since is not None and t - inc.clear_since >= self.policy.resolve_after_s:
                inc.state, inc.resolved_at, inc.resolved_by = "resolved", t, "policy"
                self.counts["resolved"] += 1
                inc.log(t, "resolved", at, by="policy", clear_for_s=t - inc.clear_since)
                changed.append(inc)
            elif (inc.severity == "page" and inc.acknowledged_at is None and not inc.escalated
                  and t - inc.opened_at >= self.policy.ack_timeout_s):  # fmt: skip
                inc.escalated = True
                self.counts["escalated"] += 1
                inc.log(t, "escalated", at, reason="page not acknowledged",
                        after_s=t - inc.opened_at)  # fmt: skip
                changed.append(inc)
        return changed

    # -- operator and controller actions ---------------------------------------------------------

    def get(self, iid: str) -> Incident:
        inc = self.incidents.get(iid)
        if inc is None:
            raise IncidentError(f"no incident {iid!r}")
        return inc

    def acknowledge(self, iid: str, actor: str, t: float) -> Incident:
        inc = self.get(iid)
        if inc.state == "resolved":
            raise IncidentError(f"{iid} is resolved")
        if inc.acknowledged_at is None:
            inc.acknowledged_at = t
            self.counts["acknowledged"] += 1
        if inc.state == "open":
            inc.state = "acknowledged"
        inc.log(t, "acknowledged", actor=actor)
        return inc

    def note(self, iid: str, actor: str, text: str, t: float) -> Incident:
        inc = self.get(iid)
        if not text or len(text) > 4000:
            raise IncidentError("a note must have 1-4000 characters")
        inc.log(t, "note", actor=actor, text=text)
        return inc

    def resolve(self, iid: str, actor: str, t: float, reason: str = "") -> Incident:
        inc = self.get(iid)
        if inc.state != "resolved":
            inc.state, inc.resolved_at, inc.resolved_by = "resolved", t, actor
            self.counts["resolved"] += 1
            inc.log(t, "resolved", by=actor, reason=reason)
        return inc

    def classify(self, iid: str, actor: str, cls: str, t: float) -> Incident:
        if cls not in CLASSES:
            raise IncidentError(f"classification must be one of {CLASSES}")
        inc = self.get(iid)
        inc.classification = cls
        inc.log(t, "classified", actor=actor, classification=cls)
        return inc

    def action_event(self, iid: str, t: float, phase: str, detail: Mapping[str, Any]) -> None:
        """The action controller reports progress: ``phase`` is ``started``, ``succeeded``,
        ``failed``, ``rolled_back``, ``dry_run`` or ``blocked``."""
        inc = self.incidents.get(iid)
        if inc is None:
            return
        inc.log(t, f"action_{phase}", **dict(detail))
        if phase == "started" and inc.state in ("open", "acknowledged", "monitoring"):
            if inc.mitigation_started_at is None:
                inc.mitigation_started_at = t
            inc.state = "mitigating"
        elif phase in ("succeeded", "rolled_back", "failed") and inc.state == "mitigating":
            inc.state = "monitoring"

    def open_incidents(self) -> list[Incident]:
        return [i for i in self.incidents.values() if i.state != "resolved"]
