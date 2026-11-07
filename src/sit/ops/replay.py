"""Applying journal records to an engine, live and in replay.

The service and recovery both go through :func:`apply_record`, so a replay of the journal follows
exactly the code path the live service took. :func:`replay_file` re-runs a journal directory or a
plain JSON-lines event file offline and returns the outputs, which makes "the same inputs give the
same decisions" a test anyone can run (``sit replay-journal``).
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Iterator, Mapping
from pathlib import Path
from typing import Any

from sit.ops.alerting import Labels, Notification, labels_of
from sit.ops.engine import Engine
from sit.ops.events import Event, parse_record
from sit.ops.journal import Journal, JournalRecord

__all__ = ["apply_record", "notification_from_alertmanager", "output_digest", "replay_events"]


def notification_from_alertmanager(payload: Mapping[str, Any], t: float) -> Notification:
    """Convert an Alertmanager webhook payload (version 4) into a :class:`Notification`.

    The group is the payload's ``groupLabels`` (``stream`` in the generated configuration); the
    severity is the highest among the *firing* alerts (a group can mix pages and tickets); only
    firing alerts are listed. A payload whose status is ``resolved`` resolves the group."""
    rank = {"info": 0, "ticket": 1, "page": 2}
    group = {k: str(v) for k, v in (payload.get("groupLabels") or {}).items() if k != "severity"}
    alerts: list[tuple[str, Labels]] = []
    severity = "info"
    for a in payload.get("alerts") or []:
        lb = {str(k): str(v) for k, v in (a.get("labels") or {}).items()}
        sev = lb.pop("severity", "ticket")
        name = lb.pop("alertname", "unknown")
        if a.get("status", "firing") != "firing":
            continue
        if rank.get(sev, 1) > rank.get(severity, 0):
            severity = sev
        alerts.append((name, labels_of(lb)))
    resolved = payload.get("status") == "resolved" or not alerts
    if resolved:
        common = (payload.get("commonLabels") or {}).get("severity")
        severity = str(common) if common in rank else "ticket"
    # the group stays as Alertmanager formed it (without severity), so the firing and the
    # resolved notifications of one group match whatever their severities
    kind = "resolved" if resolved else "update"
    return Notification(t, labels_of(group), severity, kind, tuple(sorted(alerts)))


def apply_record(engine: Engine, rec: JournalRecord) -> list[Any]:
    """Apply one journal record; return the engine's outputs (window records, alerts...)."""
    kind, data = rec.kind, rec.data
    if kind == "events":
        events = [ev for obj in data for ev in parse_record(obj)]
        engine.ingest(events)
        return []
    if kind == "tick":
        return engine.advance(float(data))
    if kind == "am":
        n = notification_from_alertmanager(data["payload"], float(data["t"]))
        inc = engine.incidents.on_notification(n)
        return [n] if inc is not None else []
    if kind == "op":
        op = data["op"]
        im = engine.incidents
        t, actor = float(data["t"]), str(data.get("actor", "operator"))
        if op == "ack":
            im.acknowledge(data["incident"], actor, t)
        elif op == "note":
            im.note(data["incident"], actor, str(data["text"]), t)
        elif op == "resolve":
            im.resolve(data["incident"], actor, t, str(data.get("reason", "")))
        elif op == "classify":
            im.classify(data["incident"], actor, str(data["classification"]), t)
        elif op == "action_event":
            im.action_event(data["incident"], t, str(data["phase"]), data.get("detail", {}))
        else:
            raise ValueError(f"unknown operator command {op!r}")
        return []
    if kind == "config":
        return []  # configuration records are applied by the service (they need file access)
    raise ValueError(f"unknown journal record kind {kind!r}")


def output_digest(outputs: Iterable[Any]) -> str:
    """A stable SHA-256 over outputs, to compare two runs."""
    import hashlib

    h = hashlib.sha256()
    for o in outputs:
        d = o.as_dict() if hasattr(o, "as_dict") else o.__dict__
        h.update(json.dumps(d, sort_keys=True, default=str).encode())
    return h.hexdigest()


def replay_events(engine: Engine, events: Iterable[Event], tick_every: int = 100,
                  final_advance_s: float | None = None) -> Iterator[Any]:  # fmt: skip
    """Feed events in order, advancing the clock to the latest event time every ``tick_every``
    events (an event-time driven clock, as a trace replay needs); yield outputs."""
    latest = None
    for i, ev in enumerate(events, 1):
        engine.ingest([ev])
        latest = ev.t if latest is None else max(latest, ev.t)
        if i % tick_every == 0:
            yield from engine.advance(latest)
    if latest is not None and final_advance_s is not None:
        yield from engine.advance(latest + final_advance_s)


def journal_records(directory: str | Path) -> Iterator[JournalRecord]:
    j = Journal(directory).open()
    try:
        yield from j.read()
    finally:
        j.close()
