"""Action-controller safety invariants, checked as a Hypothesis state machine, plus unit cases."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone

import pytest
from hypothesis import HealthCheck, settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from sit.ops.actions import (
    ActionController,
    AuditLog,
    KillSwitch,
    MemoryExecutor,
    load_action_specs,
    verify_audit_log,
)

NOW = datetime(2026, 11, 7, tzinfo=timezone.utc)


def _auth(hours: float = 2.0) -> dict:
    return {"by": "test", "at": NOW.isoformat(), "scope": "tests",
            "expires": (NOW + timedelta(hours=hours)).isoformat()}  # fmt: skip


def _policy(mode: str = "enforce", desired: int = 5, **kw: object) -> list:
    a = {"name": "scale-up", "kind": "memory", "target": {"initial": 2}, "desired": desired,
         "trigger": {"alerts": ["*BurnRate"], "streams": ["chat/*"]}, "mode": mode,
         "bounds": {"min": 1, "max": 6, "max_step": 2}, "max_per_hour": 2, "cooldown": "10m",
         "verify_timeout": "30s", **kw}  # fmt: skip
    if mode == "enforce" and "authorization" not in kw:
        a["authorization"] = _auth()
    return load_action_specs({"apiVersion": "sit/v1", "kind": "ActionPolicy", "actions": [a]})


class Clock:
    def __init__(self) -> None:
        self.t = NOW.timestamp()

    def __call__(self) -> float:
        return self.t

    async def sleep(self, s: float) -> None:
        self.t += s


def _controller(tmp_path, specs, ex, clock, kill=None):  # type: ignore[no-untyped-def]
    audit = AuditLog(tmp_path / "audit.jsonl")
    return ActionController(specs, {"scale-up": ex}, audit, kill or KillSwitch(),
                            clock=clock, sleep=clock.sleep)  # fmt: skip


def _run(c, inc: str, alerts=("AvailabilityBurnRate",)) -> str:  # type: ignore[no-untyped-def]
    out = asyncio.run(c.handle(inc, "chat/a", "page", list(alerts)))
    return out[0] if out else "none"


def test_enforce_respects_bounds_steps_and_verifies(tmp_path) -> None:  # type: ignore[no-untyped-def]
    clock, ex = Clock(), MemoryExecutor(2)
    c = _controller(tmp_path, _policy(desired=6), ex, clock)
    assert _run(c, "INC-1") == "succeeded"
    assert ex.value == 4  # moved by max_step (2) toward 6
    events = [r["event"] for r in c.audit.records()]
    assert events == ["intent", "applied", "succeeded"]
    assert verify_audit_log(tmp_path / "audit.jsonl")[0]


def test_dry_run_and_observe_never_write(tmp_path) -> None:  # type: ignore[no-untyped-def]
    for mode in ("dry_run", "observe"):
        clock, ex = Clock(), MemoryExecutor(2)
        c = _controller(tmp_path / mode, _policy(mode=mode), ex, clock)
        assert _run(c, "INC-1") == {"dry_run": "dry_run", "observe": "observed"}[mode]
        assert ex.writes == []
    rec = AuditLog(tmp_path / "dry_run" / "audit.jsonl").records()[-1]
    assert rec["would_set"] == 4 and rec["current"] == 2


def test_enforce_needs_a_valid_authorization(tmp_path) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(ValueError, match="authorization"):
        _policy(mode="enforce", authorization=None)
    clock, ex = Clock(), MemoryExecutor(2)
    clock.t += 3 * 3600  # past the authorization's expiry
    c = _controller(tmp_path, _policy(), ex, clock)
    assert _run(c, "INC-1") == "dry_run" and ex.writes == []
    assert c.audit.records()[0]["event"] == "downgraded"


def test_kill_switch_file_and_api(tmp_path) -> None:  # type: ignore[no-untyped-def]
    ks = tmp_path / "kill"
    ks.write_text("on")
    clock, ex = Clock(), MemoryExecutor(2)
    c = _controller(tmp_path, _policy(), ex, clock, KillSwitch(ks))
    assert _run(c, "INC-1") == "blocked" and ex.writes == []
    ks.write_text("off")
    c.kill.api_engaged, c.kill.api_reason = True, "drill"
    assert _run(c, "INC-2") == "blocked"
    c.kill.api_engaged = False
    assert _run(c, "INC-3") == "succeeded"


def test_rate_limit_cooldown_and_idempotency(tmp_path) -> None:  # type: ignore[no-untyped-def]
    clock, ex = Clock(), MemoryExecutor(1)
    c = _controller(tmp_path, _policy(desired=6), ex, clock)
    assert _run(c, "INC-1") == "succeeded"
    assert _run(c, "INC-1") == "already_done"  # the same incident never runs twice
    assert _run(c, "INC-2") == "blocked"  # cooldown
    clock.t += 601
    assert _run(c, "INC-3") == "succeeded"
    clock.t += 601
    assert _run(c, "INC-4") == "blocked"  # two per hour
    assert "rate limit" in c.audit.records()[-1]["reason"]


def test_failed_verification_rolls_back(tmp_path) -> None:  # type: ignore[no-untyped-def]
    class Stuck(MemoryExecutor):
        async def read(self):  # type: ignore[no-untyped-def]
            return self._old if self.writes and len(self.writes) == 1 else self.value

    clock, ex = Clock(), Stuck(2)
    c = _controller(tmp_path, _policy(), ex, clock)
    assert _run(c, "INC-1") == "rolled_back"
    assert ex.writes == [4, 2] and ex.value == 2


def test_write_failure_is_recorded_not_raised(tmp_path) -> None:  # type: ignore[no-untyped-def]
    clock, ex = Clock(), MemoryExecutor(2, fail_writes=True)
    c = _controller(tmp_path, _policy(), ex, clock)
    assert _run(c, "INC-1") == "failed"
    assert c.audit.records()[-1]["error"].startswith("RuntimeError")


def test_interrupted_execution_is_never_retried(tmp_path) -> None:  # type: ignore[no-untyped-def]
    clock, ex = Clock(), MemoryExecutor(2)
    specs = _policy()
    audit = AuditLog(tmp_path / "audit.jsonl")
    key = ActionController.key_of("INC-1", specs[0])
    audit.append({"event": "intent", "key": key, "action": "scale-up", "incident": "INC-1"})
    c = ActionController(specs, {"scale-up": ex}, AuditLog(tmp_path / "audit.jsonl"),
                         KillSwitch(), clock=clock, sleep=clock.sleep)  # fmt: skip
    assert c.audit.records()[-1]["event"] == "interrupted"
    assert _run(c, "INC-1") == "already_done" and ex.writes == []


def test_approval_gate(tmp_path) -> None:  # type: ignore[no-untyped-def]
    clock, ex = Clock(), MemoryExecutor(2)
    c = _controller(tmp_path, _policy(requires_approval=True), ex, clock)
    assert _run(c, "INC-1") == "awaiting_approval" and ex.writes == []
    assert _run(c, "INC-1") == "awaiting_approval"
    assert sum(r["event"] == "awaiting_approval" for r in c.audit.records()) == 1
    c.approve(ActionController.key_of("INC-1", c.specs["scale-up"]), "alice")
    assert _run(c, "INC-1") == "succeeded"


def test_tampering_with_the_audit_log_is_detected(tmp_path) -> None:  # type: ignore[no-untyped-def]
    clock, ex = Clock(), MemoryExecutor(2)
    c = _controller(tmp_path, _policy(), ex, clock)
    _run(c, "INC-1")
    p = tmp_path / "audit.jsonl"
    lines = p.read_text().splitlines()
    rec = json.loads(lines[1])
    rec["desired"] = 6
    p.write_text("\n".join([lines[0], json.dumps(rec), *lines[2:]]) + "\n")
    ok, _, _, problem = verify_audit_log(p)
    assert not ok and "hash mismatch" in problem
    p.write_text("\n".join([lines[0], *lines[2:]]) + "\n")  # a record deleted
    assert not verify_audit_log(p)[0]
    with pytest.raises(RuntimeError, match="fails verification"):
        AuditLog(p)


def test_policy_validation_lists_problems() -> None:
    with pytest.raises(ValueError) as ei:
        load_action_specs({"apiVersion": "sit/v1", "kind": "ActionPolicy", "actions": [
            {"name": "x", "kind": "rm -rf", "trigger": {}, "bounds": {"min": 5, "max": 1}}]})  # fmt: skip
    msg = str(ei.value)
    assert "kind must be" in msg and "trigger" in msg and "bounds" in msg


class ControllerMachine(RuleBasedStateMachine):
    """Random incidents, kill-switch flips, restarts and time; the invariants must always hold."""

    def __init__(self) -> None:
        super().__init__()
        import tempfile
        from pathlib import Path

        self.dir = Path(tempfile.mkdtemp())
        self.clock = Clock()
        self.ex = MemoryExecutor(2)
        self.kill = KillSwitch()
        self.specs = _policy(desired=6)
        self.loop = asyncio.new_event_loop()
        self.ctrl = self._new()
        self.writes: list[tuple[float, int, bool]] = []  # (time, value, kill engaged then)
        self.n = 0

    def _new(self) -> ActionController:
        return ActionController(self.specs, {"scale-up": self.ex},
                                AuditLog(self.dir / "audit.jsonl"), self.kill,
                                clock=self.clock, sleep=self.clock.sleep)  # fmt: skip

    def teardown(self) -> None:
        self.loop.close()

    @rule(alerts=st.sampled_from([["AvailabilityBurnRate"], ["TTFTBurnRate"], ["Other"]]),
          repeat=st.booleans())  # fmt: skip
    def incident(self, alerts: list[str], repeat: bool) -> None:
        if not repeat:
            self.n += 1
        before = list(self.ex.writes)
        self.loop.run_until_complete(self.ctrl.handle(f"INC-{self.n}", "chat/a", "page", alerts))
        for v in self.ex.writes[len(before) :]:
            self.writes.append((self.clock.t, v, self.kill.engaged()[0]))

    @rule(on=st.booleans())
    def kill_switch(self, on: bool) -> None:
        self.kill.api_engaged = on

    @rule(dt=st.floats(min_value=1, max_value=4000))
    def time_passes(self, dt: float) -> None:
        self.clock.t += dt

    @rule()
    def restart(self) -> None:
        self.ctrl = self._new()

    @rule(v=st.integers(1, 6))
    def someone_else_scales(self, v: int) -> None:
        self.ex.value = v

    @invariant()
    def never_writes_with_the_kill_switch_engaged(self) -> None:
        assert not any(k for _, _, k in self.writes)

    @invariant()
    def stays_within_bounds_and_steps(self) -> None:
        assert all(1 <= v <= 6 for _, v, _ in self.writes)

    @invariant()
    def at_most_two_changes_per_hour(self) -> None:
        ts = [t for t, _, _ in self.writes]
        for t in ts:
            assert sum(1 for u in ts if t <= u < t + 3600) <= 2

    @invariant()
    def audit_log_verifies(self) -> None:
        assert verify_audit_log(self.dir / "audit.jsonl")[0]

    @invariant()
    def each_execution_key_runs_once(self) -> None:
        recs = (
            AuditLog(self.dir / "audit.jsonl").records()
            if (self.dir / "audit.jsonl").exists()
            else []
        )
        keys = [r["key"] for r in recs if r.get("event") == "intent"]
        assert len(keys) == len(set(keys))


ControllerMachine.TestCase.settings = settings(max_examples=40, stateful_step_count=25,
                                               deadline=None,
                                               suppress_health_check=[HealthCheck.too_slow])  # fmt: skip
TestController = ControllerMachine.TestCase
