"""Alert lifecycle, inhibition and notification grouping (the monitor's alert policy engine).

The engine evaluates *signals* (one alert condition, true or false, at one window end) and this
module turns them into alerts and notifications with the semantics operators know from
Prometheus and Alertmanager, so offline replays and the live service count pages the same way:

* **Lifecycle** (Prometheus): a true signal makes its alert *pending*; after ``for`` seconds of
  consecutive true evaluations it *fires*; once false for ``keep_firing_for`` seconds it
  *resolves*. An alert is identified by its name and labels (its fingerprint); a signal that
  stays true never creates a second alert (deduplication).
* **Inhibition** (Alertmanager ``inhibit_rules``): a firing source alert suppresses firing target
  alerts that share the ``equal`` labels. Suppressed alerts stay visible (``suppressed``) and are
  counted, but do not notify.
* **Grouping** (Alertmanager routes): unsuppressed firing alerts are grouped by severity and the
  ``group_by`` labels. A new group notifies after ``group_wait``; a group whose alert set changed
  notifies again after ``group_interval``; an unchanged group repeats after ``repeat_interval``;
  a group that empties sends one resolved notification.

All times are the engine's event-time clock (window ends), so a replay is deterministic.
``AlertPolicy.to_alertmanager()`` renders the same inhibition and grouping as an Alertmanager
configuration fragment, so the deployed router and the offline model use one definition.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

__all__ = [
    "SEVERITIES",
    "Alert",
    "AlertPolicy",
    "AlertTracker",
    "AlertTransition",
    "InhibitRule",
    "Notification",
    "Signal",
]

SEVERITIES = ("info", "ticket", "page")
_RANK = {s: i for i, s in enumerate(SEVERITIES)}
Labels = tuple[tuple[str, str], ...]


def labels_of(d: Mapping[str, str]) -> Labels:
    return tuple(sorted((str(k), str(v)) for k, v in d.items()))


@dataclass(frozen=True)
class Signal:
    """One alert condition evaluated at one window end."""

    name: str
    labels: Labels  #: sorted; must include "stream" for per-stream conditions
    severity: str
    active: bool
    value: float | None = None
    summary: str = ""

    @property
    def key(self) -> tuple[str, Labels]:
        return (self.name, self.labels)

    def label(self, k: str) -> str | None:
        for kk, v in self.labels:
            if kk == k:
                return v
        return None


@dataclass
class Alert:
    name: str
    labels: Labels
    severity: str
    state: str = "inactive"  #: inactive | pending | firing
    pending_since: float | None = None
    firing_since: float | None = None
    last_active: float | None = None
    value: float | None = None
    summary: str = ""
    suppressed: bool = False
    fired: int = 0  #: how many times this alert has fired
    clear_since: float | None = None  #: first false evaluation while firing

    @property
    def key(self) -> tuple[str, Labels]:
        return (self.name, self.labels)

    def as_dict(self) -> dict[str, Any]:
        return {"name": self.name, "labels": dict(self.labels), "severity": self.severity,
                "state": self.state, "firing_since": self.firing_since,
                "pending_since": self.pending_since, "value": self.value,
                "summary": self.summary, "suppressed": self.suppressed}  # fmt: skip


@dataclass(frozen=True)
class AlertTransition:
    t: float
    name: str
    labels: Labels
    severity: str
    to: str  #: "pending" | "firing" | "resolved" | "suppressed" | "unsuppressed" | "cancelled"
    value: float | None = None
    summary: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {"t": self.t, "name": self.name, "labels": dict(self.labels),
                "severity": self.severity, "to": self.to, "value": self.value,
                "summary": self.summary}  # fmt: skip


@dataclass(frozen=True)
class Notification:
    t: float
    group: Labels  #: the group_by labels' values plus severity
    severity: str
    kind: str  #: "firing" | "update" | "repeat" | "resolved"
    alerts: tuple[tuple[str, Labels], ...]

    @property
    def is_page(self) -> bool:
        return self.severity == "page" and self.kind != "resolved"

    def as_dict(self) -> dict[str, Any]:
        return {"t": self.t, "group": dict(self.group), "severity": self.severity,
                "kind": self.kind,
                "alerts": [{"name": n, "labels": dict(lb)} for n, lb in self.alerts]}  # fmt: skip


@dataclass(frozen=True)
class InhibitRule:
    """Source alerts matching ``source`` suppress target alerts matching ``target`` when they
    agree on every label in ``equal``. Matchers map a label (``alertname``, ``severity`` or any
    alert label) to a full-match regular expression."""

    source: tuple[tuple[str, str], ...]
    target: tuple[tuple[str, str], ...]
    equal: tuple[str, ...]

    @staticmethod
    def _match(matchers: tuple[tuple[str, str], ...], a: Alert) -> bool:
        for k, pattern in matchers:
            if k == "alertname":
                v: str | None = a.name
            elif k == "severity":
                v = a.severity
            else:
                v = dict(a.labels).get(k)
            if v is None or not re.fullmatch(pattern, v):
                return False
        return True

    def suppresses(self, src: Alert, dst: Alert) -> bool:
        if src.key == dst.key or not self._match(self.source, src):
            return False
        if not self._match(self.target, dst):
            return False
        ls, ld = dict(src.labels), dict(dst.labels)
        return all(ls.get(k) == ld.get(k) for k in self.equal)


#: Defaults: an unavailable service makes its latency alerts noise; a page-level burn of one SLO
#: makes the ticket-level burn of the same SLO redundant. ``equal`` names both ``stream`` (the
#: engine's label) and ``backend`` (the gateway's): Alertmanager treats a label missing on both
#: alerts as equal, so naming both keeps one backend's alert from inhibiting another's.
DEFAULT_INHIBIT = (
    InhibitRule(
        source=(("alertname", "ServiceUnavailable"),),
        target=(("alertname", "LatencyBurnRate|TTFTBurnRate|TailLatencyBreach|SITEarlyWarning"),),
        equal=("stream", "backend"),
    ),
    InhibitRule(
        source=(("severity", "page"), ("alertname", ".*BurnRate")),
        target=(("severity", "ticket"), ("alertname", ".*BurnRate")),
        equal=("stream", "backend", "slo"),
    ),
)


@dataclass(frozen=True)
class AlertPolicy:
    """Timing, inhibition and grouping. Durations in seconds."""

    for_s: Mapping[str, float] = field(default_factory=dict)  #: per alert name; default 0
    keep_firing_for_s: Mapping[str, float] = field(default_factory=dict)  #: default 0
    default_for_s: float = 0.0
    default_keep_firing_for_s: float = 0.0
    inhibit: tuple[InhibitRule, ...] = DEFAULT_INHIBIT
    group_by: tuple[str, ...] = ("stream",)
    group_wait_s: float = 30.0
    group_interval_s: float = 300.0
    repeat_interval_s: float = 4 * 3600.0

    def for_of(self, name: str) -> float:
        return float(self.for_s.get(name, self.default_for_s))

    def keep_of(self, name: str) -> float:
        return float(self.keep_firing_for_s.get(name, self.default_keep_firing_for_s))

    def to_alertmanager(self, receivers: Mapping[str, str]) -> dict[str, Any]:
        """An Alertmanager ``route`` and ``inhibit_rules`` fragment with the same semantics.

        ``receivers`` maps a severity to a receiver name."""

        def matchers(ms: tuple[tuple[str, str], ...]) -> list[str]:
            return [f'{k}=~"{v}"' for k, v in ms]

        routes = [
            {"receiver": receivers[s], "matchers": [f'severity="{s}"'], "continue": False}
            for s in ("page", "ticket", "info")
            if s in receivers
        ]
        return {
            "route": {
                "receiver": receivers.get("info", next(iter(receivers.values()))),
                "group_by": list(self.group_by),
                "group_wait": f"{int(self.group_wait_s)}s",
                "group_interval": f"{int(self.group_interval_s)}s",
                "repeat_interval": f"{int(self.repeat_interval_s)}s",
                "routes": routes,
            },
            "inhibit_rules": [
                {
                    "source_matchers": matchers(r.source),
                    "target_matchers": matchers(r.target),
                    "equal": list(r.equal),
                }
                for r in self.inhibit
            ],
        }


@dataclass
class _Group:
    first_seen: float
    last_notify: float | None = None
    notified: frozenset[tuple[str, Labels]] = frozenset()


class AlertTracker:
    """Applies :class:`Signal` evaluations, in time order, under an :class:`AlertPolicy`."""

    def __init__(self, policy: AlertPolicy | None = None) -> None:
        self.policy = policy or AlertPolicy()
        self.alerts: dict[tuple[str, Labels], Alert] = {}
        self._groups: dict[Labels, _Group] = {}
        self.counts = {"pending": 0, "firing": 0, "resolved": 0, "suppressed": 0,
                       "cancelled": 0, "notifications": 0, "pages": 0}  # fmt: skip

    # -- lifecycle ------------------------------------------------------------------------------

    def update(self, t: float, signals: Iterable[Signal],
               scope: Sequence[str] | None = None) -> list[AlertTransition]:  # fmt: skip
        """Apply one evaluation at time ``t``.

        ``scope`` lists the streams this evaluation covered (``None``: all). An existing alert of a
        covered stream that received no signal counts as false (its condition was not raised)."""
        out: list[AlertTransition] = []
        seen: set[tuple[str, Labels]] = set()
        for s in sorted(signals, key=lambda x: x.key):
            if s.severity not in _RANK:
                raise ValueError(f"unknown severity {s.severity!r}")
            seen.add(s.key)
            a = self.alerts.get(s.key)
            if a is None:
                if not s.active:
                    continue
                a = self.alerts[s.key] = Alert(s.name, s.labels, s.severity)
            self._step(t, a, s.active, s.value, s.summary, out)
        covered = None if scope is None else set(scope)
        for key, a in sorted(self.alerts.items()):
            if key in seen or a.state == "inactive":
                continue
            stream = dict(a.labels).get("stream")
            if covered is None or stream in covered:
                self._step(t, a, False, a.value, a.summary, out)
        out.extend(self._inhibit(t))
        for key in [k for k, a in self.alerts.items() if a.state == "inactive"]:
            del self.alerts[key]
        return out

    def _step(self, t: float, a: Alert, active: bool, value: float | None, summary: str,
              out: list[AlertTransition]) -> None:  # fmt: skip
        p = self.policy
        if active:
            a.value, a.summary, a.last_active = value, summary, t
            a.clear_since = None
            if a.state == "inactive":
                a.state, a.pending_since = "pending", t
                self.counts["pending"] += 1
                out.append(
                    AlertTransition(t, a.name, a.labels, a.severity, "pending", value, summary)
                )
            since = t if a.pending_since is None else a.pending_since
            if a.state == "pending" and t - since >= p.for_of(a.name):
                a.state, a.firing_since = "firing", t
                a.fired += 1
                self.counts["firing"] += 1
                out.append(
                    AlertTransition(t, a.name, a.labels, a.severity, "firing", value, summary)
                )
            return
        if a.state == "pending":
            a.state, a.pending_since = "inactive", None
            self.counts["cancelled"] += 1
            out.append(
                AlertTransition(t, a.name, a.labels, a.severity, "cancelled", value, summary)
            )
        elif a.state == "firing":
            # Prometheus semantics: keep firing for keep_firing_for after the first evaluation
            # at which the condition was false
            if a.clear_since is None:
                a.clear_since = t
            if t - a.clear_since < p.keep_of(a.name):
                return
            a.state, a.firing_since, a.clear_since = "inactive", None, None
            a.suppressed = False
            self.counts["resolved"] += 1
            out.append(AlertTransition(t, a.name, a.labels, a.severity, "resolved", value, summary))

    def _inhibit(self, t: float) -> list[AlertTransition]:
        firing = [a for _, a in sorted(self.alerts.items()) if a.state == "firing"]
        out = []
        for dst in firing:
            sup = any(r.suppresses(src, dst) for r in self.policy.inhibit for src in firing)
            if sup != dst.suppressed:
                dst.suppressed = sup
                to = "suppressed" if sup else "unsuppressed"
                self.counts["suppressed"] += int(sup)
                out.append(AlertTransition(t, dst.name, dst.labels, dst.severity, to, dst.value))
        return out

    # -- notifications --------------------------------------------------------------------------

    def _group_key(self, a: Alert) -> Labels:
        lb = dict(a.labels)
        return labels_of({**{k: lb.get(k, "") for k in self.policy.group_by},
                          "severity": a.severity})  # fmt: skip

    def notify(self, t: float) -> list[Notification]:
        """Notifications due at ``t`` (call after :meth:`update`)."""
        p = self.policy
        members: dict[Labels, set[tuple[str, Labels]]] = {}
        for key, a in self.alerts.items():
            if a.state == "firing" and not a.suppressed:
                members.setdefault(self._group_key(a), set()).add(key)
        out: list[Notification] = []
        for g in sorted(set(members) | set(self._groups)):
            cur = frozenset(members.get(g, ()))
            st = self._groups.get(g)
            sev = dict(g)["severity"]
            if not cur:
                if st is not None:
                    if st.last_notify is not None:
                        out.append(Notification(t, g, sev, "resolved", tuple(sorted(st.notified))))
                    del self._groups[g]
                continue
            if st is None:
                st = self._groups[g] = _Group(first_seen=t)
            kind = None
            if st.last_notify is None:
                if t - st.first_seen >= p.group_wait_s:
                    kind = "firing"
            elif cur - st.notified and t - st.last_notify >= p.group_interval_s:
                kind = "update"
            elif t - st.last_notify >= p.repeat_interval_s:
                kind = "repeat"
            if kind is not None:
                st.last_notify, st.notified = t, cur
                out.append(Notification(t, g, sev, kind, tuple(sorted(cur))))
        for n in out:
            self.counts["notifications"] += 1
            self.counts["pages"] += int(n.is_page)
        return out

    def firing(self) -> list[Alert]:
        return [a for _, a in sorted(self.alerts.items()) if a.state == "firing"]
