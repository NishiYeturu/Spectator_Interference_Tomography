"""Bounded, auditable mitigation: the action controller.

Automation that changes a running service is the most dangerous part of a monitoring system, so
every rule here errs toward doing nothing (``docs/platform/ACTIONS.md``):

* **Modes.** ``observe`` records which incidents *would* trigger an action; ``dry_run`` (the
  default) also reads the target's current state and records the exact change it would make;
  only ``enforce`` changes anything, and only with an ``authorization`` block (who authorized it,
  when, for which scope, until when). An expired or missing authorization downgrades the action
  to ``dry_run`` and says so in the audit log.
* **Kill switch.** A file (for example a ConfigMap key) or an API toggle stops every change at
  once. It is checked immediately before each change, including rollbacks.
* **Bounds.** A scale action never leaves ``[min, max]`` and never moves more than ``max_step``;
  an HTTP action may only send one of the bodies its specification lists.
* **Rate.** At most ``max_per_hour`` executions per action, and ``cooldown`` between two
  executions on the same target; both are recomputed from the audit log at start-up, so a
  restart does not reset them.
* **Idempotency.** An execution is identified by a key derived from the incident, the action and
  its parameters; a key is executed at most once. An execution interrupted by a crash is never
  retried automatically: it is recorded as ``interrupted`` for an operator to review.
* **Verification and rollback.** After a change the controller reads the target back until it
  reaches the desired state or ``verify_timeout`` expires, and then checks that it keeps that
  state for ``verify_hold`` (15 s by default; a change another actor undoes within it fails);
  on failure it restores the previous state (when ``rollback`` is set) and records the outcome.
  An undo after the hold is found by the drift check, not by verification.
* **Audit.** Every decision (blocked, observed, dry run, intent, applied, verified, failed,
  rolled back) is appended, before the next step, to a hash-chained log
  (:class:`AuditLog`): each record carries the hash of its predecessor, so an edit, deletion or
  reordering anywhere but the very end is detected by ``sit audit verify``.
"""

from __future__ import annotations

import asyncio
import contextlib
import errno
import fnmatch
import hashlib
import json
import logging
import math
import os
import ssl
import time
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

__all__ = [
    "ActionController",
    "ActionSpec",
    "AuditLog",
    "Authorization",
    "Executor",
    "HttpJsonExecutor",
    "KillSwitch",
    "KubernetesScaleExecutor",
    "MemoryExecutor",
    "load_action_specs",
    "verify_audit_log",
]

log = logging.getLogger("sit.ops.actions")
MODES = ("observe", "dry_run", "enforce")
#: seconds between the reads that check a verified change holds (``verify_hold``)
HOLD_READ_S = 1.0
#: action outcomes that mean the mitigation did not hold (the ActionFailedOrUndone alert)
ACTION_FAILURE_RESULTS = ("failed", "rolled_back", "rollback_failed")
_RANK = {"info": 0, "ticket": 1, "page": 2}


# --------------------------------------------------------------------------------------------- audit


def _canon(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode()


class AuditLogFailed(RuntimeError):
    """The audit log refuses appends after an error it could not undo; nothing that it cannot
    record may happen until the monitor restarts."""


class AuditLog:
    """Append-only, hash-chained JSON-lines log. Each record is ``fsync``-ed before returning.

    A write that fails (a full volume) is truncated away and the append raises, so the file never
    holds a record that the chain in memory lacks; later appends may succeed once there is space.
    A failed fsync also removes the record, and then, like a truncation that fails, stops the log
    (:class:`AuditLogFailed`, :attr:`failed`) until a restart reads the file again (final review
    05, round 2: a half-written record, or one whose fsync failed followed by the next append under
    the same sequence number, broke the chain, and the monitor could not start)."""

    GENESIS = "0" * 64

    def __init__(self, path: str | Path, clock: Callable[[], float] = time.time) -> None:
        self.path = Path(path)
        self.clock = clock  #: the controller sets its own, so record times and decisions agree
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.repaired_bytes = self._repair_torn_tail()
        ok, n, last_hash, problem = verify_audit_log(self.path)
        if not ok:
            raise RuntimeError(f"audit log {self.path} fails verification: {problem}")
        self.seq = n
        self.last_hash = last_hash
        self.failed: str | None = None  #: why appends are refused, or None

    def _repair_torn_tail(self) -> int:
        """Drop a last line that a crash left unfinished (no newline). It was never completed,
        so nothing was acknowledged: a torn ``intent`` was never executed, and a torn later
        record leaves an open intent that start-up records as ``interrupted``. Damage anywhere
        else still fails verification (review 05)."""
        if not self.path.exists():
            return 0
        data = self.path.read_bytes()
        if not data or data.endswith(b"\n"):
            return 0
        keep = data.rfind(b"\n") + 1
        with open(self.path, "r+b") as f:
            f.truncate(keep)
            os.fsync(f.fileno())
        log.warning("audit log %s: dropped an unfinished last record (%d bytes)", self.path,
                    len(data) - keep)  # fmt: skip
        return len(data) - keep

    def append(self, record: Mapping[str, Any]) -> dict[str, Any]:
        if self.failed is not None:
            raise AuditLogFailed(f"the audit log refuses appends after an error: {self.failed}")
        rec = {"seq": self.seq + 1, "wall": self.clock(), "prev": self.last_hash, **record}
        rec["hash"] = hashlib.sha256(self.last_hash.encode() + _canon(rec)).hexdigest()
        line = _canon(rec) + b"\n"
        fd = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
        try:
            before = os.fstat(fd).st_size
            step = "write"
            try:
                view = memoryview(line)
                while view:
                    n = os.write(fd, view)
                    if n <= 0:
                        raise OSError(errno.EIO, "short write to the audit log")
                    view = view[n:]
                step = "fsync"
                os.fsync(fd)
            except OSError as e:
                self._undo(fd, before, step, e)
                raise
        finally:
            os.close(fd)
        self.seq += 1
        self.last_hash = rec["hash"]
        return rec

    def _undo(self, fd: int, size: int, step: str, err: OSError) -> None:
        """Remove what a failed append left in the file; stop the log if that fails or if the
        failure was an fsync (the kernel's copy of the file is then in doubt)."""
        try:
            os.ftruncate(fd, size)
            log.warning("audit log %s failed (%s); the record was removed", step, err)
        except OSError as e:
            self.failed = f"{step} failed ({err}); removing the record failed too ({e})"
        else:
            if step == "fsync":
                self.failed = f"fsync failed ({err})"
        if self.failed is not None:
            log.error("audit log: refusing further appends: %s", self.failed)

    def records(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        return [json.loads(line) for line in self.path.read_text().splitlines() if line]


def verify_audit_log(path: str | Path) -> tuple[bool, int, str, str]:
    """``(ok, records, last hash, problem)``: recompute the whole chain."""
    p = Path(path)
    prev = AuditLog.GENESIS
    if not p.exists():
        return True, 0, prev, ""
    n = 0
    for i, line in enumerate(p.read_text().splitlines(), 1):
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            return False, n, prev, f"line {i} is not JSON"
        h = rec.pop("hash", None)
        if rec.get("prev") != prev:
            return False, n, prev, f"line {i}: chain broken (record removed, reordered or edited)"
        if rec.get("seq") != i:
            return False, n, prev, f"line {i}: sequence number {rec.get('seq')} != {i}"
        if hashlib.sha256(prev.encode() + _canon(rec)).hexdigest() != h:
            return False, n, prev, f"line {i}: hash mismatch (record edited)"
        prev, n = str(h), i
    return True, n, prev, ""


# ------------------------------------------------------------------------------------------ switches


class KillSwitch:
    """Engaged when the file exists and does not read ``off``, or when set through the API.

    The API switch is kept in ``state_path`` (on the monitor's volume) and read back at start-up,
    so a restart never releases it (it used to live only in memory: reviews 05, 09 and 10). An
    unreadable state file counts as engaged."""

    def __init__(self, path: str | Path | None = None,
                 state_path: str | Path | None = None) -> None:  # fmt: skip
        self.path = Path(path) if path else None
        self.state_path = Path(state_path) if state_path else None
        self.api_engaged = False
        self.api_reason = ""
        if self.state_path is not None and self.state_path.exists():
            try:
                st = json.loads(self.state_path.read_text())
                self.api_engaged = bool(st["engaged"])
                self.api_reason = str(st.get("reason", ""))
            except (OSError, ValueError, KeyError, TypeError) as e:
                self.api_engaged = True
                self.api_reason = f"kill-switch state {self.state_path} unreadable ({e})"

    def set_api(self, engaged: bool, reason: str) -> None:
        """Engage or release the API switch durably. Engaging takes effect even if saving fails
        (the error is raised after); releasing takes effect only once it is saved."""
        if engaged:
            self.api_engaged, self.api_reason = True, reason
        if self.state_path is not None:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.state_path.with_suffix(".tmp")
            with open(tmp, "w") as f:
                json.dump({"engaged": engaged, "reason": reason, "at": time.time()}, f)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.state_path)
        if not engaged:
            self.api_engaged, self.api_reason = False, reason

    def engaged(self) -> tuple[bool, str]:
        if self.api_engaged:
            return True, f"engaged through the API: {self.api_reason}"
        if self.path is not None and self.path.exists():
            with contextlib.suppress(OSError):
                if self.path.read_text().strip().lower() in ("off", "false", "0", "disengaged"):
                    return False, ""
            return True, f"kill-switch file {self.path} present"
        return False, ""


#: the longest an authorization may last: enforce is granted for a drill, an experiment or an
#: incident, not left on (review 10, R6)
MAX_AUTHORIZATION_S = 7 * 86400.0


@dataclass(frozen=True)
class Authorization:
    by: str
    at: str  #: ISO-8601 date-time
    scope: str  #: who and what it covers, in words (for the audit log and the reader)
    expires: str  #: ISO-8601 date-time
    #: the targets it covers (``namespace/deployment`` or a URL); when given, an action whose
    #: target is not among them is not authorized. Empty: the free-text scope only.
    targets: tuple[str, ...] = ()

    def valid_at(self, now: float) -> tuple[bool, str]:
        try:
            exp_dt = datetime.fromisoformat(self.expires.replace("Z", "+00:00"))
            at_dt = datetime.fromisoformat(self.at.replace("Z", "+00:00"))
        except ValueError as e:
            return False, f"authorization dates unreadable: {e}"
        if exp_dt.tzinfo is None or at_dt.tzinfo is None:
            # a naive time would be read in the host's zone, which a container may not share
            return False, "authorization dates need a time zone (e.g. 2026-11-07T08:00:00Z)"
        exp = exp_dt.timestamp()
        if not self.by or not self.scope:
            return False, "authorization lacks 'by' or 'scope'"
        if exp - at_dt.timestamp() > MAX_AUTHORIZATION_S:
            return False, (f"authorization lasts longer than {MAX_AUTHORIZATION_S / 86400:g} days "
                           "(grant enforce for a bounded purpose, then renew it)")  # fmt: skip
        if now > exp:
            return False, f"authorization expired at {self.expires}"
        return True, ""

    def covers(self, target: str) -> bool:
        """``target`` as an executor describes it (``deployment sit/llm-canary`` or a URL)."""
        return not self.targets or target in self.targets or \
            target.removeprefix("deployment ") in self.targets  # fmt: skip


# ------------------------------------------------------------------------------------------- specs


@dataclass(frozen=True)
class Trigger:
    alerts: tuple[str, ...]  #: alert names; any of them firing in the incident triggers
    streams: tuple[str, ...] = ("*",)
    min_severity: str = "page"

    def matches(self, stream: str, severity: str, alert_names: Iterable[str]) -> bool:
        if _RANK.get(severity, -1) < _RANK[self.min_severity]:
            return False
        if not any(fnmatch.fnmatchcase(stream, p) for p in self.streams):
            return False
        names = set(alert_names)
        return any(fnmatch.fnmatchcase(n, pat) for n in names for pat in self.alerts)


@dataclass(frozen=True)
class ActionSpec:
    name: str
    kind: str  #: "k8s_scale" | "http_json" | "memory"
    target: Mapping[str, Any]
    trigger: Trigger
    desired: Any  #: k8s_scale: absolute replicas; http_json: the body to send
    mode: str = "dry_run"
    min_value: int = 0
    max_value: int = 10
    max_step: int = 1
    max_per_hour: int = 2
    cooldown_s: float = 600.0
    timeout_s: float = 15.0
    verify_timeout_s: float = 120.0
    #: once the target first shows the desired state, it must keep showing it this long (I55)
    verify_hold_s: float = 15.0
    rollback: bool = True
    requires_approval: bool = False
    authorization: Authorization | None = None
    description: str = ""


def _problems_of(raw: Mapping[str, Any], i: int) -> tuple[ActionSpec | None, list[str]]:
    w = f"actions[{i}]"
    p: list[str] = []
    allowed = {"name", "kind", "target", "trigger", "desired", "mode", "bounds", "max_per_hour",
               "cooldown", "timeout", "verify_timeout", "verify_hold", "rollback",
               "requires_approval", "authorization", "description"}  # fmt: skip
    unknown = set(raw) - allowed
    if unknown:
        p.append(f"{w}: unknown key(s) {sorted(unknown)}")
    from sit.ops.slo import parse_duration

    name = raw.get("name")
    if not isinstance(name, str) or not name or len(name) > 63:
        p.append(f"{w}.name must be a short non-empty string")
        name = f"action{i}"
    kind = raw.get("kind")
    if kind not in ("k8s_scale", "http_json", "memory"):
        p.append(f"{w}.kind must be k8s_scale, http_json or memory")
    mode = raw.get("mode", "dry_run")
    if mode not in MODES:
        p.append(f"{w}.mode must be one of {MODES}")
    target = raw.get("target", {})
    if not isinstance(target, Mapping):
        p.append(f"{w}.target must be a mapping")
        target = {}
    if kind == "k8s_scale" and not (isinstance(target.get("namespace"), str)
                                    and isinstance(target.get("deployment"), str)):  # fmt: skip
        p.append(f"{w}.target needs namespace and deployment")
    if kind == "http_json" and not str(target.get("url", "")).startswith(("http://", "https://")):
        p.append(f"{w}.target.url must be an http(s) URL")
    trig = raw.get("trigger", {})
    if not isinstance(trig, Mapping) or not trig.get("alerts"):
        p.append(f"{w}.trigger needs a non-empty 'alerts' list")
        trig = {"alerts": ["-"]}
    sev = trig.get("min_severity", "page")
    if sev not in _RANK:
        p.append(f"{w}.trigger.min_severity must be info, ticket or page")
        sev = "page"
    trigger = Trigger(tuple(trig.get("alerts", ())), tuple(trig.get("streams", ["*"])), str(sev))
    bounds = raw.get("bounds", {}) or {}
    lo, hi, step = bounds.get("min", 0), bounds.get("max", 10), bounds.get("max_step", 1)
    if not all(isinstance(v, int) and not isinstance(v, bool) for v in (lo, hi, step)) or not (
        0 <= lo <= hi and step >= 1
    ):
        p.append(f"{w}.bounds needs integers 0 <= min <= max and max_step >= 1")
        lo, hi, step = 0, 10, 1
    desired = raw.get("desired")
    if kind == "k8s_scale" and not (isinstance(desired, int) and lo <= desired <= hi):
        p.append(f"{w}.desired must be an integer replica count within the bounds")
    if kind == "http_json" and not isinstance(desired, Mapping):
        p.append(f"{w}.desired must be the JSON object to send")
    try:
        cooldown = parse_duration(raw.get("cooldown", "10m"))
        timeout = parse_duration(raw.get("timeout", "15s"))
        vtimeout = parse_duration(raw.get("verify_timeout", "2m"))
        hold = raw.get("verify_hold", "15s")  # 0 (or "0s") turns the hold off: a point check
        vhold = 0.0 if hold in (0, "0", "0s") else parse_duration(hold)
    except ValueError as e:
        p.append(f"{w}: {e}")
        cooldown, timeout, vtimeout, vhold = 600.0, 15.0, 120.0, 15.0
    if not 0 <= vhold <= 600:
        p.append(f"{w}.verify_hold must be between 0s and 10m")
        vhold = 15.0
    mph = raw.get("max_per_hour", 2)
    if not isinstance(mph, int) or isinstance(mph, bool) or not 1 <= mph <= 60:
        p.append(f"{w}.max_per_hour must be an integer in [1, 60]")
        mph = 2
    auth = None
    a = raw.get("authorization")
    if a is not None:
        if not isinstance(a, Mapping) or not all(isinstance(a.get(k), str) and a.get(k)
                                                 for k in ("by", "at", "scope", "expires")):  # fmt: skip
            p.append(f"{w}.authorization needs by, at, scope and expires (strings)")
        elif a.get("targets") is not None and not (
            isinstance(a["targets"], list) and all(isinstance(t, str) and t for t in a["targets"])
        ):
            p.append(f"{w}.authorization.targets must be a list of target names")
        else:
            auth = Authorization(a["by"], a["at"], a["scope"], a["expires"],
                                 tuple(a.get("targets") or ()))  # fmt: skip
            ok, why = auth.valid_at(0.0)
            if not ok and "expired" not in why:
                p.append(f"{w}.authorization: {why}")
    if mode == "enforce" and auth is None:
        p.append(f"{w}: mode 'enforce' needs an authorization block (who, when, scope, expiry)")
    if p:
        return None, p
    spec = ActionSpec(
        name=str(name), kind=str(kind), target=dict(target), trigger=trigger, desired=desired,
        mode=str(mode), min_value=lo, max_value=hi, max_step=step, max_per_hour=mph,
        cooldown_s=cooldown, timeout_s=timeout, verify_timeout_s=vtimeout, verify_hold_s=vhold,
        rollback=bool(raw.get("rollback", True)),
        requires_approval=bool(raw.get("requires_approval", False)), authorization=auth,
        description=str(raw.get("description", "")),
    )  # fmt: skip
    return spec, []


def load_action_specs(doc: Any) -> list[ActionSpec]:
    """Validate an actions document (``{"apiVersion": "sit/v1", "kind": "ActionPolicy",
    "actions": [...]}``); raise ``ValueError`` listing every problem."""
    if (
        not isinstance(doc, Mapping)
        or doc.get("kind") != "ActionPolicy"
        or doc.get("apiVersion") != "sit/v1"
    ):
        raise ValueError("an action policy needs apiVersion 'sit/v1' and kind 'ActionPolicy'")
    raw = doc.get("actions", [])
    if not isinstance(raw, list):
        raise ValueError("actions must be a list")
    specs, problems = [], []
    for i, r in enumerate(raw):
        if not isinstance(r, Mapping):
            problems.append(f"actions[{i}] must be a mapping")
            continue
        s, p = _problems_of(r, i)
        problems.extend(p)
        if s is not None:
            specs.append(s)
    names = [s.name for s in specs]
    if len(set(names)) != len(names):
        problems.append("action names must be unique")
    if problems:
        raise ValueError("; ".join(problems))
    return specs


# --------------------------------------------------------------------------------------- executors


class Executor(Protocol):
    def describe(self) -> str: ...
    async def read(self) -> Any: ...
    async def write(self, value: Any) -> None: ...


class MemoryExecutor:
    """An in-memory target (tests and the local demo). ``fail_writes`` simulates a refusal."""

    def __init__(self, value: Any = 1, fail_writes: bool = False, lag_reads: int = 0) -> None:
        self.value = value
        self.fail_writes = fail_writes
        self.lag_reads = lag_reads  #: reads that still return the old value after a write
        self._lag = 0
        self._old: Any = value
        self.writes: list[Any] = []

    def describe(self) -> str:
        return "memory"

    async def read(self) -> Any:
        if self._lag > 0:
            self._lag -= 1
            return self._old
        return self.value

    async def write(self, value: Any) -> None:
        if self.fail_writes:
            raise RuntimeError("target refused the change")
        self._old, self.value = self.value, value
        self._lag = self.lag_reads
        self.writes.append(value)


class KubernetesScaleExecutor:
    """Reads and patches ``deployments/<name>/scale`` with the pod's service-account token.

    RBAC can and should restrict the service account to ``get`` and ``patch`` on exactly these
    deployments' ``scale`` subresource (``deploy/k8s/base/rbac.yaml``)."""

    SA = Path("/var/run/secrets/kubernetes.io/serviceaccount")

    def __init__(self, namespace: str, deployment: str, api: str | None = None,
                 token_path: Path | None = None, ca_path: Path | None = None) -> None:  # fmt: skip
        host = os.environ.get("KUBERNETES_SERVICE_HOST")
        port = os.environ.get("KUBERNETES_SERVICE_PORT", "443")
        self.api = api or (f"https://{host}:{port}" if host else "")
        self.namespace, self.deployment = namespace, deployment
        self.token_path = token_path or self.SA / "token"
        self.ca_path = ca_path or self.SA / "ca.crt"

    def describe(self) -> str:
        return f"deployment {self.namespace}/{self.deployment}"

    def _url(self) -> str:
        return (f"{self.api}/apis/apps/v1/namespaces/{self.namespace}/deployments/"
                f"{self.deployment}/scale")  # fmt: skip

    def _headers(self, patch: bool = False) -> dict[str, str]:
        token = self.token_path.read_text().strip()  # re-read: tokens are rotated
        h = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
        if patch:
            h["Content-Type"] = "application/merge-patch+json"
        return h

    def _ssl(self) -> ssl.SSLContext | None:
        # plain HTTP only for a local `kubectl proxy` (and tests); the in-cluster API is HTTPS
        # verified against the service account's CA
        if self.api.startswith("http://"):
            return None
        return ssl.create_default_context(cafile=str(self.ca_path))

    async def read(self) -> int:
        import aiohttp

        async with (
            aiohttp.ClientSession() as s,
            s.get(self._url(), headers=self._headers(), ssl=self._ssl()) as r,
        ):
            if r.status != 200:
                raise RuntimeError(f"GET scale returned HTTP {r.status}: {(await r.text())[:200]}")
            body = await r.json()
            # autoscaling/v1 Scale declares spec.replicas `omitempty`: a deployment scaled to zero
            # comes back as "spec": {}. Reading that as an error made every scale-to-zero action
            # fail its verification and roll itself back (found by drill 4; OPERATING_RECORD.md)
            return int((body.get("spec") or {}).get("replicas", 0))

    async def observed(self) -> int:
        """The replicas the Deployment really has now: pods that exist (``status.replicas``) and
        are available (``status.availableReplicas``), whichever is fewer. After a scale-down the
        old pods are gone; after a scale-up the new ones exist *and* pass their readiness
        checks: created pods that never become ready do not verify (review 09, R1). Both fields
        are omitted when zero. Needs ``get`` on the Deployment itself (the monitor's Role)."""
        import aiohttp

        url = self._url().removesuffix("/scale")
        async with (
            aiohttp.ClientSession() as s,
            s.get(url, headers=self._headers(), ssl=self._ssl()) as r,
        ):
            if r.status != 200:
                raise RuntimeError(f"GET deployment returned HTTP {r.status}: "
                                   f"{(await r.text())[:200]}")  # fmt: skip
            st = (await r.json()).get("status") or {}
            return min(int(st.get("replicas", 0)), int(st.get("availableReplicas", 0)))

    async def write(self, value: Any) -> None:
        import aiohttp

        data = json.dumps({"spec": {"replicas": int(value)}})
        async with (
            aiohttp.ClientSession() as s,
            s.patch(
                self._url(), headers=self._headers(patch=True), data=data, ssl=self._ssl()
            ) as r,
        ):
            if r.status not in (200, 201):
                raise RuntimeError(
                    f"PATCH scale returned HTTP {r.status}: {(await r.text())[:200]}"
                )


class HttpJsonExecutor:
    """GETs and PUTs a JSON document at ``url`` (an admin endpoint, e.g. the gateway's routing
    weights), with a bearer token read from ``token_file``."""

    def __init__(self, url: str, token_file: str | None = None) -> None:
        self.url = url
        self.token_file = token_file

    def describe(self) -> str:
        return self.url

    def _headers(self) -> dict[str, str]:
        h = {"Content-Type": "application/json"}
        if self.token_file:
            h["Authorization"] = f"Bearer {Path(self.token_file).read_text().strip()}"
        return h

    async def read(self) -> Any:
        import aiohttp

        async with aiohttp.ClientSession() as s, s.get(self.url, headers=self._headers()) as r:
            if r.status != 200:
                raise RuntimeError(f"GET {self.url} returned HTTP {r.status}")
            return await r.json()

    async def write(self, value: Any) -> None:
        import aiohttp

        async with (
            aiohttp.ClientSession() as s,
            s.put(self.url, headers=self._headers(), data=json.dumps(value)) as r,
        ):
            if r.status not in (200, 204):
                raise RuntimeError(f"PUT {self.url} returned HTTP {r.status}")


def _deep_merge(base: Mapping[str, Any], patch: Mapping[str, Any]) -> dict[str, Any]:
    """``patch`` applied to ``base`` key by key (nested mappings merge; other values replace)."""
    out = dict(base)
    for k, v in patch.items():
        if isinstance(v, Mapping) and isinstance(out.get(k), Mapping):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


# -------------------------------------------------------------------------------------- controller


@dataclass
class Execution:
    key: str
    action: str
    incident: str
    target: str
    status: str
    started_wall: float
    previous: Any = None
    desired: Any = None
    detail: list[dict[str, Any]] = field(default_factory=list)


Reporter = Callable[[str, str, Mapping[str, Any]], None]  #: (incident id, phase, detail)


class ActionController:
    """Decides and runs actions for incidents. One action runs at a time (the safest choice)."""

    def __init__(self, specs: Sequence[ActionSpec], executors: Mapping[str, Executor],
                 audit: AuditLog, kill: KillSwitch, report: Reporter | None = None,
                 clock: Callable[[], float] = time.time,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> None:  # fmt: skip
        self.specs = {s.name: s for s in specs}
        self.executors = dict(executors)
        missing = sorted(set(self.specs) - set(self.executors))
        if missing:
            raise ValueError(f"no executor for action(s) {missing}")
        self.audit = audit
        self.audit.clock = clock
        self.kill = kill
        self.report = report or (lambda *_: None)
        self.clock = clock
        self.sleep = sleep
        self._lock = asyncio.Lock()
        self.approvals: set[str] = set()
        self.awaiting: set[str] = set()
        self.counts = {m: 0 for m in ("observed", "dry_run", "blocked", "succeeded", "failed",
                                      "rolled_back", "interrupted", "noop")}  # fmt: skip
        self.done_keys: set[str] = set()
        self.history: list[tuple[float, str, str]] = []  #: (wall, action, target) of changes
        #: action -> (incident, value) of its last verified change: what must hold while that
        #: incident is open (drift detection, review 09 R2)
        self.holding: dict[str, tuple[str, Any]] = {}
        self.drifting: dict[str, Any] = {}  #: action -> the value read when drift was found
        self._recover()

    # -- recovery from the audit log ------------------------------------------------------------

    def _recover(self) -> None:
        open_intents: dict[str, dict[str, Any]] = {}
        for rec in self.audit.records():
            key = rec.get("key")
            ev = rec.get("event")
            if not key:
                continue
            if ev == "awaiting_approval":
                self.awaiting.add(key)
            if ev == "approved":
                self.approvals.add(key)
            if ev in ("observed", "dry_run", "blocked", "noop", "succeeded", "failed",
                      "rolled_back", "rollback_failed", "interrupted"):  # fmt: skip
                self.done_keys.add(key)
                self.awaiting.discard(key)
                self.approvals.discard(key)
                open_intents.pop(key, None)
            if ev == "intent":
                open_intents[key] = rec
                # every attempted write counts against the rate limits, whether it was recorded
                # applied, timed out (and may have taken effect) or was interrupted (final review
                # 05: only applied writes counted, so neither of the others did after a restart)
                self.history.append((float(rec.get("wall", 0.0)), str(rec.get("action", "")),
                                     str(rec.get("target", ""))))  # fmt: skip
            if ev == "succeeded" and "now" in rec:
                self.holding[str(rec["action"])] = (str(rec.get("incident")), rec["now"])
            if ev == "rolled_back":
                self.holding.pop(str(rec.get("action")), None)
        for key, rec in open_intents.items():
            self.audit.append({"event": "interrupted", "key": key, "action": rec.get("action"),
                               "incident": rec.get("incident"),
                               "reason": "the controller stopped during this execution; not "
                                         "retried automatically, review the target"})  # fmt: skip
            self.done_keys.add(key)
            self.counts["interrupted"] += 1

    # -- decisions ------------------------------------------------------------------------------

    @staticmethod
    def key_of(incident: str, spec: ActionSpec) -> str:
        return hashlib.sha256(_canon([incident, spec.name, spec.kind, dict(spec.target),
                                      spec.desired])).hexdigest()[:32]  # fmt: skip

    def candidates(self, incident: str, stream: str, severity: str,
                   alert_names: Iterable[str]) -> list[ActionSpec]:  # fmt: skip
        names = list(alert_names)
        return [s for s in self.specs.values() if s.trigger.matches(stream, severity, names)]

    def _rate_ok(self, spec: ActionSpec, target: str, now: float) -> tuple[bool, str]:
        recent = [w for w, a, _ in self.history if a == spec.name and now - w < 3600]
        if len(recent) >= spec.max_per_hour:
            return False, f"rate limit: {len(recent)} executions in the last hour"
        last = max((w for w, _, t in self.history if t == target), default=-math.inf)
        if now - last < spec.cooldown_s:
            return False, f"cooldown: last change to {target} {now - last:.0f}s ago"
        return True, ""

    async def handle(self, incident: str, stream: str, severity: str,
                     alert_names: Iterable[str], incident_uid: str | None = None) -> list[str]:  # fmt: skip
        """Consider every matching action for an incident; return the final status of each.

        ``incident_uid`` identifies this incident for idempotency (the service passes the id and
        the opening time): incident ids restart at INC-00001 after a state reset while the audit
        log, which remembers finished executions, is kept."""
        out = []
        for spec in self.candidates(incident, stream, severity, alert_names):
            out.append(await self.run(spec, incident, incident_uid, stream))
        return out

    async def run(self, spec: ActionSpec, incident: str, incident_uid: str | None = None,
                  stream: str | None = None) -> str:  # fmt: skip
        key = self.key_of(incident_uid or incident, spec)
        if key in self.done_keys:
            return "already_done"
        async with self._lock:
            if key in self.done_keys:
                return "already_done"
            ex = self.executors[spec.name]
            # the affected service in every record of this execution: the incident's stream and
            # the streams the trigger covers (an audit record without them was review 12, M4)
            base = {"key": key, "action": spec.name, "incident": incident, "stream": stream,
                    "trigger_streams": list(spec.trigger.streams), "target": ex.describe(),
                    "mode": spec.mode}  # fmt: skip
            now = self.clock()
            mode = spec.mode
            if mode == "enforce":
                auth = spec.authorization
                ok, why = auth.valid_at(now) if auth else (False, "no authorization")
                if ok and auth is not None and not auth.covers(ex.describe()):
                    ok, why = False, (f"authorization covers {list(auth.targets)}, not "
                                      f"{ex.describe()}")  # fmt: skip
                if not ok:
                    self.audit.append({**base, "event": "downgraded", "reason": why})
                    mode = "dry_run"
            if mode == "observe":
                return self._finish(base, key, "observed", incident, {})
            try:
                current = await asyncio.wait_for(ex.read(), spec.timeout_s)
            except Exception as e:
                return self._finish(base, key, "failed", incident,
                                    {"step": "read", "error": f"{type(e).__name__}: {e}"})  # fmt: skip
            desired = self._bounded(spec, current)
            if desired == current:
                return self._finish(base, key, "noop", incident,
                                    {"current": current, "reason": "already in the desired state"})  # fmt: skip
            if mode == "dry_run":
                return self._finish(base, key, "dry_run", incident,
                                    {"current": current, "would_set": desired})  # fmt: skip
            engaged, why = self.kill.engaged()
            if engaged:
                return self._finish(base, key, "blocked", incident, {"reason": why})
            ok, why = self._rate_ok(spec, ex.describe(), now)
            if not ok:
                return self._finish(base, key, "blocked", incident, {"reason": why})
            if spec.requires_approval and key not in self.approvals:
                if key not in self.awaiting:
                    self.awaiting.add(key)
                    self.audit.append({**base, "event": "awaiting_approval", "current": current,
                                       "would_set": desired})  # fmt: skip
                    self.report(incident, "awaiting_approval", {"action": spec.name, "key": key})
                return "awaiting_approval"
            return await self._execute(spec, ex, base, key, incident, current, desired)

    def _bounded(self, spec: ActionSpec, current: Any) -> Any:
        integer = isinstance(current, int) and not isinstance(current, bool)
        if spec.kind == "k8s_scale" or (spec.kind == "memory" and integer):
            cur = int(current)
            want = min(max(int(spec.desired), spec.min_value), spec.max_value)
            step = max(-spec.max_step, min(spec.max_step, want - cur))
            return min(max(cur + step, spec.min_value), spec.max_value)
        if isinstance(current, Mapping) and isinstance(spec.desired, Mapping):
            return _deep_merge(current, spec.desired)
        return spec.desired

    def _finish(self, base: Mapping[str, Any], key: str, event: str, incident: str,
                detail: Mapping[str, Any]) -> str:  # fmt: skip
        self.done_keys.add(key)  # first: a failed append must not leave the key runnable
        self.approvals.discard(key)
        self.awaiting.discard(key)
        self.audit.append({**base, "event": event, **detail})
        self.counts[event if event in self.counts else "failed"] += 1
        phase = {"observed": "observed", "dry_run": "dry_run", "blocked": "blocked",
                 "noop": "noop"}.get(event, event)  # fmt: skip
        self.report(incident, phase, {"action": base["action"], **detail})
        return event

    async def _execute(self, spec: ActionSpec, ex: Executor, base: Mapping[str, Any], key: str,
                       incident: str, current: Any, desired: Any) -> str:  # fmt: skip
        # If the intent cannot be recorded, nothing has been changed: the error reaches the caller.
        self.audit.append({**base, "event": "intent", "previous": current, "desired": desired})
        try:
            return await self._apply(spec, ex, base, key, incident, current, desired)
        except Exception as e:  # a record after the intent could not be written
            return self._abandon(spec, key, incident, e)

    def _abandon(self, spec: ActionSpec, key: str, incident: str, err: Exception) -> str:
        """An execution whose audit record could not be completed after its intent (final review
        05, round 3: a cleanly refused ``applied`` record left the change made but unverified,
        uncounted and unpaged, and the same key could run again). The change may have been
        made, so: the audit log stops (nothing more runs unrecorded, and ``StateWriteFailed``
        pages), the key never runs again, and the outcome counts as failed
        (``ActionFailedOrUndone``). After a restart the open intent is recorded as
        ``interrupted`` for an operator to review."""
        self.done_keys.add(key)
        self.approvals.discard(key)
        self.awaiting.discard(key)
        why = f"{type(err).__name__}: {err}"[:300]
        if self.audit.failed is None:
            self.audit.failed = (
                f"an action's record could not be completed after its intent ({why})"
            )
        self.counts["failed"] += 1
        log.error("action %s abandoned after its intent, audit log stopped: %s", spec.name, why)
        self.report(incident, "failed", {"action": spec.name, "step": "audit", "error": why})
        return "failed"

    async def _apply(self, spec: ActionSpec, ex: Executor, base: Mapping[str, Any], key: str,
                     incident: str, current: Any, desired: Any) -> str:  # fmt: skip
        self.history.append((self.clock(), spec.name, ex.describe()))  # an attempt counts (05)
        self.report(incident, "started", {"action": spec.name, "previous": current,
                                          "desired": desired})  # fmt: skip
        engaged, why = self.kill.engaged()  # checked again immediately before the change
        if engaged:
            return self._finish(base, key, "blocked", incident, {"reason": why})
        try:
            await asyncio.wait_for(ex.write(desired), spec.timeout_s)
        except Exception as e:
            return self._finish(base, key, "failed", incident,
                                {"step": "write", "error": f"{type(e).__name__}: {e}"})  # fmt: skip
        self.audit.append({**base, "event": "applied", "desired": desired})
        verified, last_read = await self._verify(spec, ex, desired)
        if verified:
            self.holding[spec.name] = (incident, desired)
            self.drifting.pop(spec.name, None)
            return self._finish(base, key, "succeeded", incident,
                                {"previous": current, "now": desired,
                                 "verified": last_read})  # fmt: skip
        if not spec.rollback:
            return self._finish(base, key, "failed", incident,
                                {"step": "verify", "error": "target did not reach the state",
                                 "last_read": last_read})  # fmt: skip
        engaged, why = self.kill.engaged()
        if engaged:
            return self._finish(base, key, "failed", incident,
                                {"step": "verify", "rollback": f"skipped: {why}",
                                 "last_read": last_read})  # fmt: skip
        try:
            await asyncio.wait_for(ex.write(current), spec.timeout_s)
        except Exception as e:
            return self._finish(base, key, "rollback_failed", incident,
                                {"error": f"{type(e).__name__}: {e}", "last_read": last_read})  # fmt: skip
        return self._finish(base, key, "rolled_back", incident,
                            {"restored": current, "reason": "verification failed",
                             "last_read": last_read})  # fmt: skip

    async def _verify(self, spec: ActionSpec, ex: Executor, desired: Any) -> tuple[bool, str]:
        """Whether the target reached ``desired`` within the verify timeout and then held it, and
        what was last read from it (a value or the read's error), which goes into the audit record
        so the cause of a failed verification is visible there and not only in a log.

        An executor that can observe the target's actual state (``observed``: for a Deployment,
        the number of pods that exist) must show it too: reading back the value just written
        proves only that the write was stored (review 09).

        Once both show ``desired``, they must keep showing it for ``verify_hold`` (read about
        every second): a change that another actor undoes within that time fails verification
        and is rolled back instead of being recorded as a success (AUDIT_V3 I55: in drill C5 a
        single matching read 0.54 s after the write was accepted although a second actor reset
        the target every two seconds). A read that fails during the hold is not a mismatch and
        does not fail it, but a hold in which every read failed is not confirmed and fails. An
        undo after the hold is the drift check's to find (``MitigationReverted``)."""
        deadline = self.clock() + spec.verify_timeout_s
        delay = 0.5
        while True:
            ok, last = await self._matches(spec, ex, desired)
            if ok:
                break
            if self.clock() >= deadline:
                return False, last
            await self.sleep(delay)
            delay = min(delay * 2, 5.0)
        if spec.verify_hold_s <= 0:
            return True, last
        first = self.clock()
        end = first + spec.verify_hold_s
        reads = failed = 0
        while self.clock() < end:
            await self.sleep(min(HOLD_READ_S, end - self.clock()))
            ok, seen = await self._matches(spec, ex, desired)
            if ok is None:
                failed += 1
                continue
            reads += 1
            if not ok:
                after = self.clock() - first
                return False, f"did not hold: {seen} {after:.1f} s after it first matched"[:200]
        if reads == 0:  # nothing confirmed the hold (final review 05, round 3)
            return False, f"hold not confirmed: all {failed} reads during it failed"
        note = f", {failed} read(s) failed" if failed else ""
        return True, f"{last}; held {spec.verify_hold_s:g} s ({reads} reads{note})"[:200]

    async def _matches(
        self, spec: ActionSpec, ex: Executor, desired: Any
    ) -> tuple[bool | None, str]:
        """One read, and one observation where the executor has them: ``True`` when both show
        ``desired``, ``False`` when either does not, ``None`` when a read failed; with what was
        seen."""
        observe = getattr(ex, "observed", None)
        try:
            got = await asyncio.wait_for(ex.read(), spec.timeout_s)
            if got != desired:
                return False, "read " + json.dumps(got, default=str)[:200]
            if observe is None:
                return True, json.dumps(got, default=str)[:200]
            seen = await asyncio.wait_for(observe(), spec.timeout_s)
            if seen == desired:
                return True, f"read {json.dumps(got)}, observed {json.dumps(seen)}"
            return False, f"read {json.dumps(got)}, observed {json.dumps(seen, default=str)}"[:200]
        except Exception as e:
            log.warning("verification read failed: %s", e)
            return None, f"read failed: {type(e).__name__}: {e}"[:200]

    async def check_drift(self, open_incidents: Iterable[str]) -> dict[str, Any]:
        """Read every target whose last verified change was made for an incident that is still
        open, and return action -> the value found where it differs from the value that action
        set (review 09, R2: a redeploy or a person undoing a mitigation mid-incident must not
        go unnoticed). The first time an action drifts, an audit record says so; a mitigation
        whose incident is closed is no longer watched. Never writes anything."""
        if self._lock.locked():  # an action is changing a target right now: check next time
            return dict(self.drifting)
        open_ids = set(open_incidents)
        found: dict[str, Any] = {}
        for action, (incident, value) in list(self.holding.items()):
            if incident not in open_ids:
                self.holding.pop(action, None)
                self.drifting.pop(action, None)
                continue
            ex, spec = self.executors.get(action), self.specs.get(action)
            if ex is None or spec is None:
                continue
            try:
                now = await asyncio.wait_for(ex.read(), spec.timeout_s)
            except Exception as e:
                log.warning("drift check read failed for %s: %s", action, e)
                continue
            if now != value:
                found[action] = now
                if action not in self.drifting:
                    self.audit.append({"event": "drift", "action": action, "incident": incident,
                                       "target": ex.describe(), "expected": value,
                                       "found": now})  # fmt: skip
        self.drifting = found
        return found

    async def update_policy(self, specs: Sequence[ActionSpec],
                            executors: Mapping[str, Executor]) -> list[str]:  # fmt: skip
        """Replace the action specifications (a configuration reload). Waits for a running
        action to finish; keeps the audit log, the change history (so rate limits and cooldowns
        carry over), the finished execution keys and the approvals. The new policy and what
        changed are appended to the audit log, so a mode change has a record next to the
        decisions it affects."""
        new = {s.name: s for s in specs}
        missing = sorted(set(new) - set(executors))
        if missing:
            raise ValueError(f"no executor for action(s) {missing}")
        async with self._lock:
            changes = [f"added {n} ({new[n].mode})" for n in sorted(set(new) - set(self.specs))]
            changes += [f"removed {n}" for n in sorted(set(self.specs) - set(new))]
            for n in sorted(set(new) & set(self.specs)):
                old, cur = self.specs[n], new[n]
                if old.mode != cur.mode:
                    changes.append(f"{n}: mode {old.mode} -> {cur.mode}")
                if old.authorization != cur.authorization:
                    changes.append(f"{n}: authorization changed")
                if old != cur and not any(c.startswith(f"{n}:") for c in changes):
                    changes.append(f"{n}: parameters changed")
            self.specs = new
            self.executors = {n: executors[n] for n in new}
            self.audit.append({"event": "policy_reloaded", "changes": changes,
                               "modes": {n: s.mode for n, s in new.items()},
                               "authorizations": {n: (s.authorization.by if s.authorization
                                                      else None) for n, s in new.items()}})  # fmt: skip
        return changes

    def approve(self, key: str, actor: str) -> tuple[bool, str]:
        """Approve an execution that is awaiting approval. A finished execution is never
        re-armed (a repeated approval used to run an action twice: review 05, M4)."""
        if key in self.done_keys:
            why = "this execution has already finished"
        elif key not in self.awaiting:
            why = "no execution with this key is awaiting approval"
        else:
            self.approvals.add(key)
            self.audit.append({"event": "approved", "key": key, "actor": actor})
            return True, ""
        self.audit.append({"event": "approval_refused", "key": key, "actor": actor, "reason": why})
        return False, why

    def status(self) -> dict[str, Any]:
        engaged, why = self.kill.engaged()
        return {"kill_switch": engaged, "kill_reason": why, "counts": dict(self.counts),
                "actions": {n: s.mode for n, s in self.specs.items()},
                "audit_records": self.audit.seq}  # fmt: skip
