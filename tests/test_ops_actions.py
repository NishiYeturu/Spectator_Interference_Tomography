"""Action-controller safety invariants, checked as a Hypothesis state machine, plus unit cases."""

from __future__ import annotations

import asyncio
import json
import os
from datetime import datetime, timedelta, timezone

import pytest
from hypothesis import HealthCheck, settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from sit.ops.actions import (
    ActionController,
    AuditLog,
    KillSwitch,
    KubernetesScaleExecutor,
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
    # the audit record says what verification last saw, so the cause is not only in a log
    assert c.audit.records()[-1]["last_read"] == "read 2"


def test_kubernetes_scale_to_zero_is_verified(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """The API server omits ``spec.replicas`` when it is 0 (autoscaling/v1 declares it
    ``omitempty``). Read as an error, that made every scale-to-zero action fail verification and
    roll itself back on the cluster (drill 4, OPERATING_RECORD.md); this server answers the way
    the real one does."""
    from aiohttp import web
    from aiohttp.test_utils import TestServer

    state = {"replicas": 1}
    auth: list[str | None] = []

    async def scale(request: web.Request) -> web.Response:
        auth.append(request.headers.get("Authorization"))
        if request.method == "PATCH":
            assert request.headers["Content-Type"] == "application/merge-patch+json"
            state["replicas"] = int((await request.json())["spec"]["replicas"])
        spec = {"replicas": state["replicas"]} if state["replicas"] else {}
        return web.json_response({"kind": "Scale", "apiVersion": "autoscaling/v1",
                                  "spec": spec, "status": {"replicas": state["replicas"]}})  # fmt: skip

    async def deployment(request: web.Request) -> web.Response:
        n = state["replicas"]  # zero-valued status fields are omitted, as the API server does
        return web.json_response({"kind": "Deployment", "status": {
            k: n for k in ("replicas", "availableReplicas") if n}})  # fmt: skip

    async def main() -> tuple[list[str], list[str]]:
        app = web.Application()
        app.router.add_route("*", "/apis/apps/v1/namespaces/sit/deployments/llm-canary/scale",
                             scale)  # fmt: skip
        app.router.add_get("/apis/apps/v1/namespaces/sit/deployments/llm-canary", deployment)
        server = TestServer(app, host="127.0.0.1")
        await server.start_server()
        try:
            token = tmp_path / "token"
            token.write_text("t0k\n")
            ex = KubernetesScaleExecutor("sit", "llm-canary",
                                         api=f"http://127.0.0.1:{server.port}", token_path=token)  # fmt: skip
            specs = load_action_specs({"apiVersion": "sit/v1", "kind": "ActionPolicy", "actions": [{
                "name": "rollback-canary", "kind": "k8s_scale",
                "target": {"namespace": "sit", "deployment": "llm-canary"}, "desired": 0,
                "bounds": {"min": 0, "max": 2, "max_step": 2},
                "trigger": {"alerts": ["*BurnRate"], "streams": ["chat/*"]},
                "mode": "enforce", "authorization": _auth(), "max_per_hour": 2,
                "cooldown": "10m", "verify_timeout": "30s"}]})  # fmt: skip
            clock = Clock()
            audit = AuditLog(tmp_path / "audit.jsonl")
            c = ActionController(specs, {"rollback-canary": ex}, audit, KillSwitch(),
                                 clock=clock, sleep=clock.sleep)  # fmt: skip
            out = await c.handle("INC-1", "chat/canary", "page", ["AvailabilityBurnRate"])
            assert await ex.read() == 0
            return out, [r["event"] for r in audit.records()]
        finally:
            await server.close()

    out, events = asyncio.run(main())
    assert out == ["succeeded"] and state["replicas"] == 0
    assert events == ["intent", "applied", "succeeded"]
    assert auth and set(auth) == {"Bearer t0k"}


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


def test_api_kill_switch_survives_a_restart(tmp_path) -> None:  # type: ignore[no-untyped-def]
    state = tmp_path / "actions" / "kill-switch.json"
    k = KillSwitch(state_path=state)
    assert k.engaged()[0] is False
    k.set_api(True, "incident review")
    k2 = KillSwitch(state_path=state)  # a new process reads it back
    assert k2.engaged() == (True, "engaged through the API: incident review")
    k2.set_api(False, "review done")
    assert KillSwitch(state_path=state).engaged()[0] is False
    state.write_text("{not json")
    assert KillSwitch(state_path=state).engaged()[0] is True  # unreadable: fail safe


def test_a_repeated_approval_never_reruns_an_action(tmp_path) -> None:  # type: ignore[no-untyped-def]
    clock, ex = Clock(), MemoryExecutor(2)
    c = _controller(tmp_path, _policy(requires_approval=True), ex, clock)
    assert _run(c, "INC-1") == "awaiting_approval"
    key = c.key_of("INC-1", c.specs["scale-up"])
    assert c.approve("not-a-key", "alice")[0] is False
    assert c.approve(key, "alice") == (True, "")
    assert _run(c, "INC-1") == "succeeded"
    ok, why = c.approve(key, "alice")  # again, after it ran
    assert not ok and "already finished" in why
    assert _run(c, "INC-1") == "already_done" and ex.writes == [4]
    # a restart rebuilds the pending approvals from the audit log
    clock.t += 3601  # past the cooldown and the hourly limit of the first execution
    c2 = _controller(tmp_path, _policy(requires_approval=True), MemoryExecutor(2), clock)
    assert _run(c2, "INC-2") == "awaiting_approval"
    c3 = _controller(tmp_path, _policy(requires_approval=True), MemoryExecutor(2), clock)
    assert c3.approve(c3.key_of("INC-2", c3.specs["scale-up"]), "bob")[0] is True


def test_incident_ids_reused_after_a_state_reset_still_act(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """Incident numbering restarts with a new engine state while the audit log is kept; the
    execution key includes the incident's opening time, so INC-00001 of the new state is not
    mistaken for the one that already ran (review 05, M4)."""
    clock = Clock()
    c = _controller(tmp_path, _policy(), MemoryExecutor(2), clock)
    out = asyncio.run(c.handle("INC-00001", "chat/a", "page", ["AvailabilityBurnRate"],
                               incident_uid="INC-00001@1000.0"))  # fmt: skip
    assert out == ["succeeded"]
    clock.t += 3601  # past the cooldown and the hourly limit
    c2 = _controller(tmp_path, _policy(), MemoryExecutor(2), clock)
    out = asyncio.run(c2.handle("INC-00001", "chat/a", "page", ["AvailabilityBurnRate"],
                                incident_uid="INC-00001@9000.0"))  # fmt: skip
    assert out == ["succeeded"]


def test_authorization_times_need_a_time_zone() -> None:
    from sit.ops.actions import Authorization

    t = NOW.timestamp()
    naive = Authorization("ayaan", "2026-11-07T00:00:00", "tests", "2026-11-07T02:00:00")
    assert naive.valid_at(t)[0] is False and "time zone" in naive.valid_at(t)[1]
    zulu = Authorization("ayaan", "2026-11-07T00:00:00Z", "tests", "2026-11-07T02:00:00Z")
    assert zulu.valid_at(t) == (True, "")
    assert zulu.valid_at(t + 3 * 3600)[0] is False


def test_verification_waits_for_the_observed_state(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """A Deployment's pods take time to go: verification reads both the stored value and the
    pods that exist, and rolls back (saying what it saw) if they never agree (review 09)."""

    class Pods(MemoryExecutor):
        def __init__(self, value: int, lag: int) -> None:
            super().__init__(value)
            self.pods, self.lag = value, lag

        async def observed(self) -> int:
            if self.lag > 0:
                self.lag -= 1
                return self.pods
            self.pods = self.value
            return self.pods

    clock = Clock()
    ex = Pods(2, lag=3)
    c = _controller(tmp_path, _policy(), ex, clock)
    assert _run(c, "INC-1") == "succeeded" and ex.pods == 4
    stuck = Pods(2, lag=10_000)
    c2 = _controller(tmp_path / "b", _policy(), stuck, Clock())
    assert _run(c2, "INC-1") == "rolled_back"
    assert c2.audit.records()[-1]["last_read"] == "read 4, observed 2"


def test_an_unfinished_last_audit_record_is_dropped_not_fatal(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """A crash in the middle of an append used to stop the monitor from starting (review 05)."""
    clock, ex = Clock(), MemoryExecutor(2)
    c = _controller(tmp_path, _policy(), ex, clock)
    assert _run(c, "INC-1") == "succeeded"
    path = tmp_path / "audit.jsonl"
    whole = path.read_bytes()
    path.write_bytes(whole + b'{"seq": 4, "event": "inte')  # torn by a crash
    log = AuditLog(path)
    assert log.repaired_bytes > 0 and log.seq == 3 and path.read_bytes() == whole
    path.write_bytes(whole.replace(b'"succeeded"', b'"failed"'))  # damage inside: still refused
    with pytest.raises(RuntimeError, match="fails verification"):
        AuditLog(path)


def test_authorization_names_its_targets_and_lasts_at_most_a_week(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """Review 10, R6: an authorization that lists targets covers only those, and enforce is
    granted for a bounded purpose (at most 7 days), not left on."""
    from sit.ops.actions import Authorization

    clock = Clock()
    other = _controller(tmp_path / "a", _policy(authorization={**_auth(), "targets": ["sit/batch-cpu"]}),
                        ex := MemoryExecutor(2), clock)  # fmt: skip
    assert _run(other, "INC-1") == "dry_run" and ex.writes == []
    rec = other.audit.records()[0]
    assert rec["event"] == "downgraded" and "sit/batch-cpu" in rec["reason"]
    mine = _controller(tmp_path / "b", _policy(authorization={**_auth(), "targets": ["memory"]}),
                       ex2 := MemoryExecutor(2), clock)  # fmt: skip
    assert _run(mine, "INC-1") == "succeeded" and ex2.value == 4
    scoped = Authorization("t", NOW.isoformat(), "tests", (NOW + timedelta(hours=1)).isoformat(),
                           ("sit/batch-cpu",))  # fmt: skip
    assert scoped.covers("deployment sit/batch-cpu") and not scoped.covers(
        "deployment sit/llm-canary"
    )
    assert Authorization("t", NOW.isoformat(), "tests", NOW.isoformat()).covers("anything")
    with pytest.raises(ValueError, match="longer than 7 days"):
        _policy(authorization=_auth(hours=8 * 24))
    with pytest.raises(ValueError, match="targets must be a list"):
        _policy(authorization={**_auth(), "targets": "sit/batch-cpu"})


def test_a_scale_up_verifies_only_once_the_new_pods_are_available(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """Review 09, R1: after a scale-up, pods that exist but never become available (failing
    readiness) do not verify; the action rolls back and records what it saw."""
    from aiohttp import web
    from aiohttp.test_utils import TestServer

    state = {"replicas": 0, "available": 0, "ready_after_reads": 3}

    async def scale(request: web.Request) -> web.Response:
        if request.method == "PATCH":
            state["replicas"] = int((await request.json())["spec"]["replicas"])
        spec = {"replicas": state["replicas"]} if state["replicas"] else {}
        return web.json_response({"spec": spec, "status": {"replicas": state["replicas"]}})

    async def deployment(request: web.Request) -> web.Response:
        if state["ready_after_reads"] > 0:
            state["ready_after_reads"] -= 1
        elif state["ready_after_reads"] == 0:
            state["available"] = state["replicas"]
        st = {"replicas": state["replicas"], "availableReplicas": state["available"]}
        return web.json_response({"status": {k: v for k, v in st.items() if v}})

    async def main(ready_after: int) -> tuple[list[str], dict]:
        state.update(replicas=0, available=0, ready_after_reads=ready_after)
        app = web.Application()
        app.router.add_route("*", "/apis/apps/v1/namespaces/sit/deployments/batch-cpu/scale", scale)
        app.router.add_get("/apis/apps/v1/namespaces/sit/deployments/batch-cpu", deployment)
        server = TestServer(app, host="127.0.0.1")
        await server.start_server()
        try:
            token = tmp_path / "token"
            token.write_text("t")
            ex = KubernetesScaleExecutor("sit", "batch-cpu", api=f"http://127.0.0.1:{server.port}",
                                         token_path=token)  # fmt: skip
            specs = load_action_specs({"apiVersion": "sit/v1", "kind": "ActionPolicy", "actions": [{
                "name": "scale-up", "kind": "k8s_scale",
                "target": {"namespace": "sit", "deployment": "batch-cpu"}, "desired": 1,
                "bounds": {"min": 0, "max": 2, "max_step": 1},
                "trigger": {"alerts": ["*BurnRate"], "streams": ["chat/*"]},
                "mode": "enforce", "authorization": _auth(), "max_per_hour": 2,
                "cooldown": "10m", "verify_timeout": "30s"}]})  # fmt: skip
            clock = Clock()
            audit = AuditLog(tmp_path / f"audit-{ready_after}.jsonl")
            c = ActionController(specs, {"scale-up": ex}, audit, KillSwitch(),
                                 clock=clock, sleep=clock.sleep)  # fmt: skip
            out = await c.handle("INC-1", "chat/a", "page", ["AvailabilityBurnRate"])
            return out, audit.records()[-1]
        finally:
            await server.close()

    out, last = asyncio.run(main(ready_after=3))
    assert out == ["succeeded"] and last["event"] == "succeeded"
    out, last = asyncio.run(main(ready_after=-1))  # never available
    assert out == ["rolled_back"] and "observed 0" in last["last_read"]


def test_a_mitigation_undone_while_its_incident_is_open_is_detected(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """Review 09, R2: a redeploy that resets a mitigated target (or a person undoing it) while
    the incident is open is found by the drift check, recorded once in the audit log, and no
    longer watched once the incident closes; a restarted controller keeps watching."""
    clock, ex = Clock(), MemoryExecutor(2)
    c = _controller(tmp_path, _policy(), ex, clock)
    assert _run(c, "INC-1") == "succeeded" and ex.value == 4
    assert asyncio.run(c.check_drift(["INC-1"])) == {}
    ex.value = 2  # a deploy re-applied the manifest
    assert asyncio.run(c.check_drift(["INC-1"])) == {"scale-up": 2}
    assert asyncio.run(c.check_drift(["INC-1"])) == {"scale-up": 2}
    drift = [r for r in c.audit.records() if r["event"] == "drift"]
    assert len(drift) == 1 and drift[0]["expected"] == 4 and drift[0]["found"] == 2
    again = _controller(tmp_path, _policy(), ex, clock)  # restart: recovered from the audit log
    assert asyncio.run(again.check_drift(["INC-1"])) == {"scale-up": 2}
    assert ex.writes == [4]  # the check never writes
    assert asyncio.run(again.check_drift([])) == {} and again.holding == {}


# --- the safety requirements review 12 found untested (M4) ------------------------------------


def test_preconditions_alert_name_stream_severity_and_noop(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """An action runs only for a matching alert name, stream and severity, and does nothing
    (``noop``) when the target already holds the bounded value."""
    clock, ex = Clock(), MemoryExecutor(2)
    c = _controller(tmp_path, _policy(), ex, clock)  # trigger: *BurnRate on chat/*, page
    assert asyncio.run(c.handle("INC-1", "chat/a", "page", ["HighErrorRate"])) == []
    assert asyncio.run(c.handle("INC-2", "other/a", "page", ["AvailabilityBurnRate"])) == []
    assert asyncio.run(c.handle("INC-3", "chat/a", "ticket", ["AvailabilityBurnRate"])) == []
    assert asyncio.run(c.handle("INC-4", "chat/a", "unknown", ["AvailabilityBurnRate"])) == []
    assert ex.writes == [] and c.audit.records() == []
    clock2, at_target = Clock(), MemoryExecutor(5)
    c2 = _controller(tmp_path / "noop", _policy(desired=5), at_target, clock2)
    assert _run(c2, "INC-5") == "noop" and at_target.writes == []
    assert c2.audit.records()[-1]["current"] == 5


class _Slow(MemoryExecutor):
    """Reads or writes that take longer than the action's timeout."""

    def __init__(self, value: int, slow: str) -> None:
        super().__init__(value)
        self.slow = slow

    async def read(self):  # type: ignore[no-untyped-def]
        if self.slow == "read":
            await asyncio.sleep(5)
        return await super().read()

    async def write(self, value):  # type: ignore[no-untyped-def]
        if self.slow == "write":
            await asyncio.sleep(5)
        await super().write(value)


@pytest.mark.parametrize("slow", ["read", "write"])
def test_reads_and_writes_that_outlast_the_timeout_fail(tmp_path, slow) -> None:  # type: ignore[no-untyped-def]
    clock, ex = Clock(), _Slow(2, slow)
    c = _controller(tmp_path, _policy(timeout="100ms"), ex, clock)
    assert _run(c, "INC-1") == "failed"
    rec = c.audit.records()[-1]
    assert rec["step"] == slow and rec["error"].startswith("TimeoutError")
    assert ex.writes == [] and ex.value == 2  # the cancelled write changed nothing


def test_failed_reads_and_failed_rollbacks_are_recorded_not_raised(tmp_path) -> None:  # type: ignore[no-untyped-def]
    class BadRead(MemoryExecutor):
        async def read(self):  # type: ignore[no-untyped-def]
            raise ConnectionError("API unavailable")

    clock, ex = Clock(), BadRead(2)
    c = _controller(tmp_path / "read", _policy(), ex, clock)
    assert _run(c, "INC-1") == "failed" and ex.writes == []
    assert c.audit.records()[-1]["step"] == "read"

    class StuckThenRefuses(MemoryExecutor):
        """Accepts the change but never shows it, then refuses the rollback."""

        async def read(self):  # type: ignore[no-untyped-def]
            return self._old if self.writes else self.value

        async def write(self, value):  # type: ignore[no-untyped-def]
            if self.writes:
                raise RuntimeError("rollback refused")
            await super().write(value)

    clock2, ex2 = Clock(), StuckThenRefuses(2)
    c2 = _controller(tmp_path / "rollback", _policy(), ex2, clock2)
    assert _run(c2, "INC-2") == "rollback_failed"
    rec = c2.audit.records()[-1]
    assert rec["error"].startswith("RuntimeError") and rec["last_read"] == "read 2"


def test_every_audit_record_of_an_execution_names_the_affected_service(tmp_path) -> None:  # type: ignore[no-untyped-def]
    for mode in ("enforce", "dry_run"):
        clock, ex = Clock(), MemoryExecutor(2)
        c = _controller(tmp_path / mode, _policy(mode=mode), ex, clock)
        _run(c, "INC-1")
        recs = [r for r in c.audit.records() if r.get("action")]
        assert recs and all(r["stream"] == "chat/a" and r["trigger_streams"] == ["chat/*"]
                            and r["target"] == "memory" for r in recs)  # fmt: skip


def test_the_controller_may_change_only_the_two_named_deployments() -> None:
    """Scope: the Role grants get/patch on the scale, and get on the Deployment, of exactly the
    targets of deploy/config/actions.yaml, and nothing else (no wildcard, no other verb)."""
    from pathlib import Path

    import yaml

    root = Path(__file__).resolve().parents[1]
    docs = list(yaml.safe_load_all((root / "deploy/k8s/base/monitor/rbac.yaml").read_text()))
    role = next(d for d in docs if d["kind"] == "Role")
    targets = sorted(
        a["target"]["deployment"]
        for a in yaml.safe_load((root / "deploy/config/actions.yaml").read_text())["actions"]
        if a["kind"] == "k8s_scale"
    )
    assert targets == ["batch-cpu", "llm-canary"]
    grants = {
        (g, r, v): sorted(rule["resourceNames"])
        for rule in role["rules"]
        for g in rule["apiGroups"]
        for r in rule["resources"]
        for v in rule["verbs"]
    }
    assert grants == {
        ("apps", "deployments/scale", "get"): targets,
        ("apps", "deployments/scale", "patch"): targets,
        ("apps", "deployments", "get"): targets,
    }


def test_a_write_that_timed_out_or_was_interrupted_counts_against_the_rate_limit(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """Final review 05: only writes recorded as applied counted, so a write that timed out (and
    may have taken effect) or was interrupted by a restart allowed further changes."""
    clock, ex = Clock(), _Slow(1, "write")
    c = _controller(tmp_path, _policy(desired=6, timeout="100ms", cooldown="1s"), ex, clock)
    assert _run(c, "INC-1") == "failed"  # the write timed out
    clock.t += 2  # past the cooldown, inside the hour
    ex.slow = ""
    assert _run(c, "INC-2") == "succeeded"
    clock.t += 2
    assert _run(c, "INC-3") == "blocked"  # two attempts in the hour: the timed-out one counts
    # after a restart the history is rebuilt from the audit log's intents
    c2 = _controller(tmp_path, _policy(desired=6, timeout="100ms", cooldown="1s"),
                     MemoryExecutor(3), clock)  # fmt: skip
    assert _run(c2, "INC-4") == "blocked"


# --- verification must see the change hold (AUDIT_V3 I55, drill C5) ---------------------------


class _Fought(MemoryExecutor):
    """A second actor that puts the old value back after the controller's write has been read
    ``after`` times: the change appears, then is undone, as in drill C5."""

    def __init__(self, value: int, after: int) -> None:
        super().__init__(value)
        self.after, self.reads = after, 0

    async def read(self):  # type: ignore[no-untyped-def]
        if self.writes and len(self.writes) == 1:
            self.reads += 1
            if self.reads > self.after:
                self.value = self._old
        return self.value


def test_a_change_undone_during_the_hold_fails_verification_and_is_rolled_back(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """Drill C5: a point check accepted a change that a second actor undid two seconds later, and
    the action recorded ``succeeded``. The change must hold for ``verify_hold``."""
    clock, ex = Clock(), _Fought(2, after=3)
    c = _controller(tmp_path, _policy(), ex, clock)
    t0 = clock.t
    assert _run(c, "INC-1") == "rolled_back"
    assert ex.writes == [4, 2] and ex.value == 2
    last = c.audit.records()[-1]
    assert last["event"] == "rolled_back"
    assert (
        last["last_read"].startswith("did not hold: read 2 ")
        and "after it first matched" in (last["last_read"])
    )
    assert clock.t - t0 < 15  # found within the hold, not after it
    assert c.holding == {}  # nothing left to watch: the change was undone and rolled back


def test_a_change_that_holds_succeeds_and_says_how_it_was_verified(tmp_path) -> None:  # type: ignore[no-untyped-def]
    clock, ex = Clock(), MemoryExecutor(2)
    c = _controller(tmp_path, _policy(), ex, clock)
    t0 = clock.t
    assert _run(c, "INC-1") == "succeeded"
    assert clock.t - t0 >= 15  # it waited out the hold
    rec = c.audit.records()[-1]
    assert rec["verified"] == "4; held 15 s (15 reads)"
    # an undo later than the hold is the drift check's to find
    ex.value = 2
    assert asyncio.run(c.check_drift(["INC-1"])) == {"scale-up": 2}


def test_a_failed_read_during_the_hold_is_not_a_mismatch(tmp_path) -> None:  # type: ignore[no-untyped-def]
    class Flaky(MemoryExecutor):
        n = 0

        async def read(self):  # type: ignore[no-untyped-def]
            if self.writes:
                self.n += 1
                if self.n == 4:
                    raise ConnectionError("API server unavailable")
            return self.value

    clock, ex = Clock(), Flaky(2)
    c = _controller(tmp_path, _policy(), ex, clock)
    assert _run(c, "INC-1") == "succeeded"
    assert c.audit.records()[-1]["verified"].endswith("(14 reads, 1 read(s) failed)")


def test_verify_hold_zero_is_a_point_check_and_its_bounds_are_validated(tmp_path) -> None:  # type: ignore[no-untyped-def]
    clock, ex = Clock(), _Fought(2, after=1)
    c = _controller(tmp_path, _policy(verify_hold="0s"), ex, clock)
    assert _run(c, "INC-1") == "succeeded"  # what drill C5 saw: the undo comes after the check
    for bad in ("11m", "-1s", "soon"):
        with pytest.raises(ValueError):
            _policy(verify_hold=bad)


# --- the audit log on a full or failing volume (final review 05, round 2) -----------------------


def test_a_failed_audit_write_is_removed_and_the_log_stays_verifiable(
    tmp_path, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    import errno

    from sit.ops import actions as am

    log = AuditLog(tmp_path / "audit.jsonl")
    log.append({"event": "first"})
    real = os.write
    calls = {"n": 0}

    def half_then_full(fd: int, data) -> int:  # type: ignore[no-untyped-def]
        calls["n"] += 1
        if calls["n"] == 1:
            return real(fd, bytes(data[: len(data) // 2]))
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(am.os, "write", half_then_full)
    with pytest.raises(OSError):
        log.append({"event": "refused"})
    monkeypatch.setattr(am.os, "write", real)
    assert log.failed is None  # removed cleanly: later appends may succeed once there is space
    log.append({"event": "second"})
    assert verify_audit_log(tmp_path / "audit.jsonl")[:2] == (True, 2)
    again = AuditLog(tmp_path / "audit.jsonl")  # the monitor can start
    assert [r["event"] for r in again.records()] == ["first", "second"]


def test_a_failed_audit_fsync_stops_the_log_and_the_monitor_can_still_start(
    tmp_path, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    import errno

    from sit.ops import actions as am

    log = AuditLog(tmp_path / "audit.jsonl")
    log.append({"event": "first"})
    real = os.fsync

    def failing(fd: int) -> None:
        raise OSError(errno.EIO, "I/O error")

    monkeypatch.setattr(am.os, "fsync", failing)
    with pytest.raises(OSError):
        log.append({"event": "refused"})
    monkeypatch.setattr(am.os, "fsync", real)
    assert log.failed and "fsync failed" in log.failed
    with pytest.raises(am.AuditLogFailed):
        log.append({"event": "after"})  # nothing may happen that the log cannot record
    assert verify_audit_log(tmp_path / "audit.jsonl")[:2] == (True, 1)
    again = AuditLog(tmp_path / "audit.jsonl")
    assert again.failed is None and [r["event"] for r in again.records()] == ["first"]
    again.append({"event": "after restart"})
    assert verify_audit_log(tmp_path / "audit.jsonl")[:2] == (True, 2)


def test_an_action_whose_audit_record_cannot_be_written_does_not_run(tmp_path) -> None:  # type: ignore[no-untyped-def]
    clock, ex = Clock(), MemoryExecutor(2)
    c = _controller(tmp_path, _policy(), ex, clock)
    c.audit.failed = "fsync failed (test)"
    from sit.ops.actions import AuditLogFailed

    with pytest.raises(AuditLogFailed):
        _run(c, "INC-1")
    assert ex.writes == []


def test_an_audit_failure_after_the_change_stops_the_log_and_the_key(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Final review 05, round 3: a cleanly refused ``applied`` record left the change made but
    unverified, uncounted and unpaged, and the same key could run again. Now the log stops
    (StateWriteFailed), the outcome counts as failed, the key never runs again, and a restart
    records the open intent as interrupted."""
    import errno

    from sit.ops import actions as am

    clock, ex = Clock(), MemoryExecutor(2)
    reports: list[str] = []
    c = _controller(tmp_path, _policy(), ex, clock)
    c.report = lambda inc, phase, detail: reports.append(phase)
    real = c.audit.append

    def refuse_applied(record):  # type: ignore[no-untyped-def]
        if record.get("event") == "applied":
            raise OSError(errno.ENOSPC, "No space left on device")
        return real(record)

    monkeypatch.setattr(c.audit, "append", refuse_applied)
    assert _run(c, "INC-1") == "failed"
    assert ex.writes == [4]  # the change was made before the record failed
    assert c.audit.failed and "could not be completed after its intent" in c.audit.failed
    assert "failed" in reports
    assert _run(c, "INC-1") == "already_done" and ex.writes == [4]  # never twice
    monkeypatch.setattr(c.audit, "append", real)
    with pytest.raises(am.AuditLogFailed):
        c.audit.append({"event": "noop"})  # nothing can hide the open intent
    again = _controller(tmp_path, _policy(), ex, clock)  # a restart reads the file
    assert [r["event"] for r in again.audit.records()][-2:] == ["intent", "interrupted"]


def test_a_hold_in_which_every_read_fails_is_not_confirmed(tmp_path) -> None:  # type: ignore[no-untyped-def]
    class Blind(MemoryExecutor):
        n = 0

        async def read(self):  # type: ignore[no-untyped-def]
            if self.writes:
                self.n += 1
                if self.n > 1:  # the first read matches; every read in the hold fails
                    raise ConnectionError("API server unavailable")
            return self.value

    clock, ex = Clock(), Blind(2)
    c = _controller(tmp_path, _policy(), ex, clock)
    assert _run(c, "INC-1") in ("rolled_back", "rollback_failed")
    assert (
        "hold not confirmed"
        in [r for r in c.audit.records() if r["event"] in ("rolled_back", "rollback_failed")][-1][
            "last_read"
        ]
    )
