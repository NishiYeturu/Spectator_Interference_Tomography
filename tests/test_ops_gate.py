"""The deployment SLO gate (sit slo-gate), against scripted monitor responses."""

from __future__ import annotations

from typing import Any

from sit.ops.gate import run_gate


def _window(i: int, ok: int, error: int = 0, breach: bool = False) -> dict[str, Any]:
    return {"index": i, "counts": {"ok": ok, "error": error}, "breach": breach}


class FakeMonitor:
    def __init__(self, frames: list[tuple[list[dict[str, Any]], dict[str, Any]]]) -> None:
        self.frames, self.i, self.t = frames, 0, 0.0

    def get(self, url: str, token: str | None) -> Any:
        alerts, windows = self.frames[min(self.i, len(self.frames) - 1)]
        if url.endswith("/v1/status"):
            return {"alerts": alerts}
        self.i += 1
        return windows

    def sleep(self, s: float) -> None:
        self.t += s

    def clock(self) -> float:
        return self.t


def _gate(m: FakeMonitor, **kw: Any) -> Any:
    return run_gate("http://m", "t", ["chat/canary"], minutes=1.0, interval_s=15.0, get=m.get,
                    sleep=m.sleep, clock=m.clock, **kw)  # fmt: skip


def test_a_calm_canary_passes_and_each_window_counts_once() -> None:
    m = FakeMonitor([([], {"chat/canary": _window(1, 12)}), ([], {"chat/canary": _window(1, 12)}),
                     ([], {"chat/canary": _window(2, 12)})])  # fmt: skip
    res = _gate(m)
    assert res.passed and res.requests["chat/canary"] == 24 and res.windows["chat/canary"] == [1, 2]


def test_a_page_or_fast_signal_fails_at_once() -> None:
    page = {"name": "AvailabilityBurnRate", "labels": {"stream": "chat/canary"}, "severity": "page"}
    res = _gate(FakeMonitor([([page], {})]))
    assert not res.passed and "AvailabilityBurnRate" in res.reason and res.samples == 1
    fast = {"name": "TailLatencyBreach", "labels": {"stream": "chat/canary"}, "severity": "ticket"}
    assert not _gate(FakeMonitor([([fast], {})])).passed
    other = {"name": "TailLatencyBreach", "labels": {"stream": "chat/stable"}, "severity": "ticket"}
    assert "too little traffic" in _gate(FakeMonitor([([other], {})])).reason  # not watched


def test_errors_breaches_and_silence_fail() -> None:
    res = _gate(FakeMonitor([([], {"chat/canary": _window(1, 18, error=3)})]))
    assert not res.passed and "error ratio" in res.reason
    res = _gate(FakeMonitor([([], {"chat/canary": _window(i, 20, breach=True)}) for i in (1, 2)]))
    assert not res.passed and "breached" in res.reason
    res = _gate(FakeMonitor([([], {"chat/canary": _window(1, 5)})]))
    assert not res.passed and "too little traffic" in res.reason


def test_an_unreadable_monitor_fails() -> None:
    def broken(url: str, token: str | None) -> Any:
        raise OSError("connection refused")

    res = run_gate("http://m", None, ["chat/canary"], 1.0, get=broken, sleep=lambda s: None)
    assert not res.passed and "cannot read" in res.reason
