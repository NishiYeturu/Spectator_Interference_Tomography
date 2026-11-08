"""SLO verification gate for deployments and canaries.

    sit slo-gate --url http://monitor:8080 --token-file op.token --streams chat/canary \\
        --minutes 10 --max-error-ratio 0.01 --max-breach-windows 1

For ``minutes`` it reads the monitor's status and newest windows every ``interval`` seconds and
fails as soon as one of the conditions holds for a watched stream:

* a firing alert of severity ``page``, or one of the fast signals ``ServiceUnavailable``,
  ``HighErrorRate``, ``TailLatencyBreach`` (any severity);
* the error ratio over the windows seen since the gate started (server errors, timeouts and
  rejections over valid requests) is above ``max_error_ratio`` with at least ``min_requests``
  requests;
* more than ``max_breach_windows`` determined windows had their p95 above the window SLO.

Otherwise it passes at the end. It also fails, conservatively, when it cannot read the monitor
or when the stream had fewer than ``min_requests`` requests (a gate that saw no traffic has
verified nothing). Every observation is in the JSON it prints, so a pipeline keeps the evidence.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any
from urllib import request as urlrequest

from sit.ops.urls import http_url

__all__ = ["GateResult", "evaluate", "run_gate"]

FAST_SIGNALS = ("ServiceUnavailable", "HighErrorRate", "TailLatencyBreach")


@dataclass
class GateResult:
    passed: bool
    reason: str
    windows: dict[str, list[int]] = field(default_factory=dict)
    requests: dict[str, int] = field(default_factory=dict)
    failed: dict[str, int] = field(default_factory=dict)
    breach_windows: dict[str, int] = field(default_factory=dict)
    alerts: list[str] = field(default_factory=list)
    samples: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {"passed": self.passed, "reason": self.reason, "windows": self.windows,
                "requests": self.requests, "failed": self.failed,
                "breach_windows": self.breach_windows, "alerts": self.alerts,
                "samples": self.samples}  # fmt: skip


def evaluate(res: GateResult, streams: Iterable[str], status: dict[str, Any],
             windows: dict[str, Any], max_error_ratio: float, max_breach_windows: int,
             min_requests: int) -> str | None:  # fmt: skip
    """Fold one observation into ``res``; return a failure reason or None."""
    watched = set(streams)
    for a in status.get("alerts") or []:
        stream = (a.get("labels") or {}).get("stream")
        if stream in watched and (a.get("severity") == "page" or a.get("name") in FAST_SIGNALS):
            tag = f"{a.get('name')}|{stream}|{a.get('severity')}"
            if tag not in res.alerts:
                res.alerts.append(tag)
            return f"alert {tag} is firing"
    for s in watched:
        w = windows.get(s)
        if not w or w.get("index") in res.windows.get(s, []):
            continue
        res.windows.setdefault(s, []).append(int(w["index"]))
        c = w.get("counts") or {}
        failed = int(c.get("error", 0)) + int(c.get("timeout", 0)) + int(c.get("rejected", 0))
        res.requests[s] = res.requests.get(s, 0) + failed + int(c.get("ok", 0))
        res.failed[s] = res.failed.get(s, 0) + failed
        if w.get("breach"):
            res.breach_windows[s] = res.breach_windows.get(s, 0) + 1
        if res.breach_windows.get(s, 0) > max_breach_windows:
            return f"{s}: {res.breach_windows[s]} windows breached the window SLO"
        n = res.requests[s]
        if n >= min_requests and res.failed[s] / n > max_error_ratio:
            return f"{s}: error ratio {res.failed[s] / n:.3f} above {max_error_ratio}"
    return None


def _get(url: str, token: str | None) -> Any:
    req = urlrequest.Request(http_url(url))
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    with urlrequest.urlopen(req, timeout=10) as r:  # nosec B310
        return json.loads(r.read())


def run_gate(url: str, token: str | None, streams: list[str], minutes: float,
             max_error_ratio: float = 0.01, max_breach_windows: int = 1, min_requests: int = 20,
             interval_s: float = 15.0, get: Callable[[str, str | None], Any] = _get,
             sleep: Callable[[float], None] = time.sleep,
             clock: Callable[[], float] = time.monotonic) -> GateResult:  # fmt: skip
    res = GateResult(passed=False, reason="")
    end = clock() + minutes * 60.0
    base = url.rstrip("/")
    while True:
        try:
            status = get(base + "/v1/status", token)
            windows = get(base + "/v1/streams", token)
        except Exception as e:  # unreadable monitor: the gate cannot verify anything
            res.reason = f"cannot read the monitor: {e}"
            return res
        res.samples += 1
        why = evaluate(res, streams, status, windows, max_error_ratio, max_breach_windows,
                       min_requests)  # fmt: skip
        if why:
            res.reason = why
            return res
        if clock() >= end:
            break
        sleep(interval_s)
    short = [s for s in streams if res.requests.get(s, 0) < min_requests]
    if short:
        res.reason = f"too little traffic to verify {short} (fewer than {min_requests} requests)"
        return res
    res.passed, res.reason = (
        True,
        "no page or fast-signal alert, error ratio and breaches in bounds",
    )
    return res
