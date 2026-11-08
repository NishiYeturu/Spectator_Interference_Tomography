"""Incident drills and chaos experiments against the local kind cluster, with machine-generated
timelines (directive Parts 8.4 and 13).

    python3 scripts/drills/drill.py list
    python3 scripts/drills/drill.py run cpu-saturation [--out results/drills]
    python3 scripts/drills/drill.py run-all [--only a,b,c]
    python3 scripts/drills/drill.py matrix results/drills      # writes the chaos matrix

Each scenario declares its scope, duration, expected failure, expected monitoring behaviour,
safety limits, stop conditions and recovery procedure, injects one fault, observes the platform
every few seconds through its own interfaces (Prometheus, the monitor's API, the audit log,
Kubernetes), recovers, and writes ``timeline.json`` (every observation that changed, with its
wall-clock time), ``summary.json`` (the drill record the directive asks for) and the raw samples.
Nothing here is typed by hand: every timestamp comes from a poll.

The cluster is the operator's own local sandbox; nothing here touches an external system. Faults
are bounded by each scenario's duration and undone in ``finally`` blocks even when a drill fails.
"""

from __future__ import annotations

import argparse
import contextlib
import itertools
import json
import os
import signal
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
CTX = os.environ.get("KUBE_CONTEXT", "kind-sit")
NS = "sit"
PORTS = {"gateway": (18000, 8000), "monitor": (18080, 8080), "prometheus": (19090, 9090),
         "alertmanager": (19093, 9093)}  # fmt: skip
SECRETS = ROOT / "deploy/k8s/overlays/kind/.secrets"


def now() -> float:
    return time.time()


def iso(t: float) -> str:
    return datetime.fromtimestamp(t, UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def kubectl(*args: str, check: bool = True, timeout: float = 120) -> str:
    r = subprocess.run(["kubectl", "--context", CTX, "-n", NS, *args], capture_output=True,
                       text=True, timeout=timeout)  # fmt: skip
    if check and r.returncode != 0:
        raise RuntimeError(f"kubectl {' '.join(args)}: {r.stderr.strip()[:400]}")
    return r.stdout


class Rollout:
    """Change a Deployment for a drill and put back exactly the revision it had before.

    A bare ``kubectl rollout undo`` goes to the previous revision whatever the injection did: at
    15:18 the API server refused drill 2's injection, its recovery undid anyway, and the canary
    ran its 06:02 template (1 s probe timeouts, no pre-stop drain) until 16:50 (AUDIT_V3 I51).
    Recovery now returns to the revision recorded before the injection, and only if it changed.
    """

    def __init__(self, deployment: str) -> None:
        self.deployment = deployment
        self.before: str | None = None

    def revision(self) -> str:
        return kubectl("get", self.deployment, "-o", "jsonpath={.metadata.annotations."
                       "deployment\\.kubernetes\\.io/revision}").strip()  # fmt: skip

    def inject(self, *args: str) -> str:
        self.before = self.revision()
        return kubectl(*args)

    def recover(self) -> None:
        if self.before is not None and self.revision() != self.before:
            kubectl("rollout", "undo", self.deployment, f"--to-revision={self.before}")
        self.before = None
        kubectl("rollout", "status", self.deployment, "--timeout=300s", timeout=320)


CANARY = Rollout("deployment/llm-canary")
GATEWAY = Rollout("deployment/gateway")


def loadgen_job(name: str, *args: str) -> None:
    """Start a load generator as a Job whose pod the namespace's restricted Pod Security admits,
    and wait until the pod runs; raise if it does not, so a drill never runs without its fault.

    ``kubectl create job`` makes a pod without a security context, which the namespace refuses:
    drill 3's burst never started in its runs at 15:28 and 16:55, and the harness did not notice
    (AUDIT_V3 I52). The pod spec is the load generator Deployment's (deploy/k8s/testing/loadgen.yaml).
    """
    labels = {"app.kubernetes.io/name": name, "app.kubernetes.io/part-of": "sit",
              "app.kubernetes.io/component": "testing"}  # fmt: skip
    job = {
        "apiVersion": "batch/v1", "kind": "Job",
        "metadata": {"name": name, "namespace": NS, "labels": labels},
        "spec": {"backoffLimit": 0, "ttlSecondsAfterFinished": 900, "template": {
            "metadata": {"labels": labels},
            "spec": {
                "restartPolicy": "Never", "automountServiceAccountToken": False,
                "securityContext": {"runAsNonRoot": True, "runAsUser": 10001, "runAsGroup": 10001,
                                    "seccompProfile": {"type": "RuntimeDefault"}},
                "containers": [{
                    "name": name, "image": "sit:dev", "imagePullPolicy": "IfNotPresent",
                    "args": ["loadgen", *args],
                    "resources": {"requests": {"cpu": "10m", "memory": "48Mi"},
                                  "limits": {"memory": "256Mi"}},
                    "securityContext": {"allowPrivilegeEscalation": False,
                                        "readOnlyRootFilesystem": True,
                                        "capabilities": {"drop": ["ALL"]}}}]}}},
    }  # fmt: skip
    subprocess.run(["kubectl", "--context", CTX, "-n", NS, "create", "-f", "-"],
                   input=json.dumps(job), text=True, check=True, capture_output=True)  # fmt: skip
    deadline = now() + 90
    while now() < deadline:
        phases = kubectl("get", "pods", "-l", f"job-name={name}", "-o",
                         "jsonpath={.items[*].status.phase}", check=False).split()  # fmt: skip
        if "Running" in phases or "Succeeded" in phases:
            return
        time.sleep(3)
    events = kubectl("get", "events", "--field-selector", f"involvedObject.name={name}", "-o",
                     "jsonpath={.items[-1:].message}", check=False)  # fmt: skip
    raise RuntimeError(f"fault not applied: the {name} job's pod did not run within 90 s: "
                       f"{events.strip()[:300]}")  # fmt: skip


def http(method: str, url: str, token: str | None = None, body: Any = None,
         timeout: float = 10) -> Any:  # fmt: skip
    req = urllib.request.Request(url, method=method,
                                 data=None if body is None else json.dumps(body).encode())  # fmt: skip
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
        return json.loads(raw) if raw else None


def secret(name: str) -> str:
    return (SECRETS / name).read_text().strip()


class Forwards:
    """kubectl port-forwards to the platform's services, restarted when they die."""

    def __init__(self) -> None:
        self.procs: dict[str, subprocess.Popen[bytes]] = {}

    def ensure(self) -> None:
        for svc, (lp, rp) in PORTS.items():
            p = self.procs.get(svc)
            if p is None or p.poll() is not None:
                self.procs[svc] = subprocess.Popen(
                    ["kubectl", "--context", CTX, "-n", NS, "port-forward", f"svc/{svc}", f"{lp}:{rp}"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)  # fmt: skip
        time.sleep(1.0)

    def close(self) -> None:
        for p in self.procs.values():
            with contextlib.suppress(Exception):
                p.send_signal(signal.SIGTERM)
                p.wait(timeout=5)


def prom(query: str) -> list[dict[str, Any]]:
    url = f"http://127.0.0.1:{PORTS['prometheus'][0]}/api/v1/query?query=" + urllib.parse.quote(
        query
    )
    try:
        res = http("GET", url)["data"]["result"]
        return list(res)
    except Exception:
        return []


def prom_scalar(query: str) -> float | None:
    res = prom(query)
    vals = [float(r["value"][1]) for r in res]
    vals = [v for v in vals if v == v]  # drop NaN
    return max(vals) if vals else None


def monitor(path: str) -> Any:
    try:
        return http("GET", f"http://127.0.0.1:{PORTS['monitor'][0]}{path}",
                    token=secret("operator-token"))  # fmt: skip
    except Exception:
        return None


# ------------------------------------------------------------------------------------- scenarios


@dataclass
class Scenario:
    name: str
    number: str
    title: str
    scope: str
    duration_s: float
    expected_failure: str
    expected_monitoring: str
    safety_limits: str
    stop_conditions: str
    recovery: str
    inject: Callable[[], None]
    recover: Callable[[], None]
    affected: tuple[str, ...] = ("chat/stable",)
    observe_after_s: float = 180.0
    expect: dict[str, Any] = field(default_factory=dict)
    #: the actions this drill authorizes in enforce (only these: least privilege)
    enforce_actions: tuple[str, ...] = ()


def scale(kind: str, name: str, n: int) -> None:
    kubectl("scale", f"{kind}/{name}", f"--replicas={n}")


def gateway_faults(backend: str, **f: float) -> None:
    for pod in kubectl("get", "pods", "-l", "app.kubernetes.io/name=gateway", "-o",
                       "jsonpath={.items[*].metadata.name}").split():  # fmt: skip
        body = json.dumps({"backend": backend, **f})
        kubectl("exec", pod, "--", "python", "-c",
                "import sys,urllib.request;"
                "r=urllib.request.Request('http://127.0.0.1:8000/admin/faults',method='PUT',"
                "data=sys.argv[1].encode(),headers={'Content-Type':'application/json',"
                "'Authorization':'Bearer '+open('/etc/sit/secrets/gateway-admin-token').read().strip()});"
                "urllib.request.urlopen(r,timeout=5)", body)  # fmt: skip


def set_actions(enforce: bool | tuple[str, ...], minutes: float = 45.0) -> None:
    """Switch the action policy between the committed dry_run and a time-limited, drill-scoped
    enforce authorization for the named actions only (``True``: every action), then reload the
    monitor's configuration. Authorizing every action once let a drill of one stream roll back
    another stream's canary (results/drills/superseded/README.md)."""
    import yaml

    text = (ROOT / "deploy/config/actions.yaml").read_text()
    names: tuple[str, ...] = ()
    if enforce:
        doc = yaml.safe_load(text)
        names = tuple(a["name"] for a in doc["actions"]) if enforce is True else tuple(enforce)
        t = datetime.now(UTC)
        for a in doc["actions"]:
            if a["name"] in names:
                a["mode"] = "enforce"
                tg = a.get("target") or {}
                a["authorization"] = {"by": "drill harness (scripts/drills/drill.py)",
                                      "at": t.isoformat(),
                                      "scope": "local kind cluster kind-sit, namespace sit, drills only",
                                      "expires": (t + timedelta(minutes=minutes)).isoformat(),
                                      "targets": [f"{tg.get('namespace')}/{tg.get('deployment')}"
                                                  if "deployment" in tg else str(tg.get("url"))]}  # fmt: skip
        text = (
            "# drill authorization: "
            + ", ".join(names)
            + "\n"
            + yaml.safe_dump(doc, sort_keys=False)
        )
    previous = _push_actions(text)
    # the kubelet refreshes ConfigMap volumes within about a minute; reload until it is seen
    want = ("# drill authorization: " + ", ".join(names)) if enforce else "mode: dry_run"
    _wait_for_actions(want, enforce=bool(enforce))
    try:
        http("POST", f"http://127.0.0.1:{PORTS['monitor'][0]}/v1/config/reload",
             token=secret("operator-token"))  # fmt: skip
    except Exception:
        # The monitor refused the policy (drill C6's first attempt: the repository's policy had a
        # key the running image did not know, I59). Put back what it runs, so that neither a
        # restart nor a later reload picks up a drill's enforce policy, then stop the drill.
        _push_actions(previous)
        _wait_for_actions(previous.splitlines()[0] if previous else "", enforce=False)
        raise
    # The precondition of an enforce drill: the monitor really runs the policy just written (the
    # first drill ran in dry run because a reload did not reload the action policy).
    st = monitor("/v1/status") or {}
    modes = dict((st.get("actions") or {}).get("actions") or {})
    expected = {n: ("enforce" if n in names else "dry_run") for n in modes}
    if not modes or modes != expected:
        raise RuntimeError(f"action policy not active: modes {modes}, wanted {expected}")


def _push_actions(text: str) -> str:
    """Replace the action policy in the monitor's ConfigMap; return the policy it held."""
    name = monitor_configmap()
    data = json.loads(kubectl("get", "configmap", name, "-o", "json"))
    previous = str(data["data"].get("actions.yaml", ""))
    data["data"]["actions.yaml"] = text
    for k in ("resourceVersion", "uid", "creationTimestamp", "managedFields"):
        data["metadata"].pop(k, None)
    subprocess.run(["kubectl", "--context", CTX, "-n", NS, "replace", "-f", "-"],
                   input=json.dumps(data), text=True, check=True, capture_output=True)  # fmt: skip
    return previous


def _wait_for_actions(want: str, enforce: bool) -> None:
    for _ in range(40):
        got = kubectl("exec", "monitor-0", "--", "cat", "/etc/sit/config/actions.yaml", check=False)
        if want in got and (enforce or "mode: enforce" not in got):
            return
        time.sleep(3)


def monitor_configmap() -> str:
    """The ConfigMap the monitor mounts (kustomize appends a content hash, and old generations
    stay behind after an apply)."""
    sts = json.loads(kubectl("get", "statefulset", "monitor", "-o", "json"))
    for v in sts["spec"]["template"]["spec"]["volumes"]:
        if v["name"] == "config":
            return str(v["configMap"]["name"])
    raise RuntimeError("the monitor StatefulSet has no 'config' volume")


def resolve_open_incidents(reason: str, timeline: list[dict[str, Any]]) -> None:
    """Resolve every open incident as an operator would, so the next alerts open new incidents
    (an operator-resolved incident is never reopened)."""
    for inc in monitor("/v1/incidents") or []:
        if inc.get("state") != "resolved":
            with contextlib.suppress(Exception):
                http("POST", f"http://127.0.0.1:{PORTS['monitor'][0]}/v1/incidents/{inc['id']}/resolve",
                     token=secret("operator-token"),
                     body={"actor": "drill-harness", "reason": reason})  # fmt: skip
                timeline.append({"t": now(), "at": iso(now()), "what": "incident_resolved",
                                 "value": inc["id"]})  # fmt: skip


def silence_lingering_tickets(sc: Scenario, timeline: list[dict[str, Any]]) -> None:
    """After a drill, its slow burn-rate tickets (1-day and 3-day windows) keep firing for hours:
    that is the budget arithmetic, not a new problem. As an operator would after the cause is
    fixed, silence them in Alertmanager for three hours, so they do not open new incidents; they
    stay visible in Prometheus and the engine, and the next drill's pages and fast signals are
    not silenced."""
    url = f"http://127.0.0.1:{PORTS['alertmanager'][0]}/api/v2/silences"
    t = datetime.now(UTC)
    for stream in sc.affected:
        for window in ("1d-2h", "3d-6h"):
            body = {"matchers": [{"name": "stream", "value": stream, "isRegex": False, "isEqual": True},
                                 {"name": "window", "value": window, "isRegex": False, "isEqual": True},
                                 {"name": "alertname", "value": ".*BurnRate", "isRegex": True, "isEqual": True}],
                    "startsAt": t.isoformat(), "endsAt": (t + timedelta(hours=3)).isoformat(),
                    "createdBy": "drill-harness", "comment": f"drill {sc.name} finished: slow-burn tickets "
                    "linger for hours after the fault; silenced so they open no new incident"}  # fmt: skip
            with contextlib.suppress(Exception):
                r = http("POST", url, body=body)
                timeline.append({"t": now(), "at": iso(now()), "what": "silence",
                                 "value": f"{stream} {window} {r.get('silenceID') if r else ''}"})  # fmt: skip


def _noop() -> None:
    pass


SCENARIOS: list[Scenario] = []


def scenario(**kw: Any) -> None:
    SCENARIOS.append(Scenario(**kw))


scenario(
    name="cpu-saturation", number="1", title="Sudden CPU saturation (noisy neighbour)",
    scope="node CPU and memory bandwidth: four batch-cpu pods (sit noise, memory-bandwidth "
          "mode, ramping to full duty cycle over 4 minutes) next to the inference servers, at "
          "0.8 requests/s: E1's fault (two pods at 0.5 requests/s did not breach the SLO, "
          "results/drills/superseded/cpu-saturation-0652-k2)",
    duration_s=600, expected_failure="TTFT and end-to-end latency of chat/stable rise",
    expected_monitoring="latency burn-rate alerts on chat/stable; the pause-batch-tier action "
                        "(enforce, drill authorization) scales batch-cpu to 0",
    safety_limits="batch-cpu <= 4 replicas, at most 10 minutes",
    stop_conditions="the action scaled batch-cpu to 0, or the duration elapsed",
    recovery="scale deployment/batch-cpu to 0",
    inject=lambda: scale("deployment", "batch-cpu", 4),
    recover=lambda: scale("deployment", "batch-cpu", 0),
    enforce_actions=("pause-batch-tier",),
)  # fmt: skip
scenario(
    name="memory-exhaustion", number="2", title="Memory exhaustion (canary OOM-killed)",
    scope="llm-canary memory limit lowered below what the model needs",
    duration_s=300, expected_failure="the canary is OOM-killed and restarts (crash loop)",
    expected_monitoring="BackendEjected and PodCrashLooping; the gateway stops routing to it",
    safety_limits="only llm-canary; limit restored afterwards",
    stop_conditions="duration elapsed",
    recovery="restore the memory limit (undo to the revision recorded before the fault)",
    # the request must not exceed the new limit (the canary requests 768Mi since the OOM fix,
    # so setting only the limit was refused by the API server at 15:18)
    inject=lambda: CANARY.inject("set", "resources", "deployment/llm-canary", "-c", "llm",
                                 "--requests=memory=128Mi", "--limits=memory=200Mi"),
    recover=CANARY.recover,
    affected=("chat/canary",),
)  # fmt: skip
scenario(
    name="queue-overload", number="3", title="Inference queue overload",
    scope="a burst loadgen at 6 requests/s for 3 minutes",
    duration_s=180, expected_failure="admission queue fills; requests are shed with 429",
    expected_monitoring="QueueBuildup / AdmissionSaturated; availability burn from rejections",
    safety_limits="burst job bounded to 3 minutes, 6 requests/s",
    stop_conditions="duration elapsed",
    recovery="delete the burst job",
    inject=lambda: loadgen_job("burst", "--target", "http://gateway:8000", "--rate", "6",
                               "--duration", "180", "--max-tokens", "48", "--ignore-eos"),
    recover=lambda: kubectl("delete", "job", "burst", "--ignore-not-found", "--wait=false"),
    affected=("chat/stable", "chat/canary"),
)  # fmt: skip
scenario(
    name="error-rate", number="4", title="Elevated error rate on the canary",
    scope="the gateway answers 50% of canary requests with HTTP 503 (fault hook)",
    duration_s=420, expected_failure="canary availability drops to about 50%",
    expected_monitoring="HighErrorRate ticket then availability burn on chat/canary; "
                        "rollback-canary (enforce) scales llm-canary to 0; gateway ejects it",
    safety_limits="canary only, error_rate 0.5, 7 minutes",
    stop_conditions="canary scaled to 0 or duration elapsed",
    recovery="clear the fault; scale llm-canary back to 1",
    inject=lambda: gateway_faults("canary", error_rate=0.5),
    recover=lambda: (gateway_faults("canary", error_rate=0.0), scale("deployment", "llm-canary", 1)),
    affected=("chat/canary",), enforce_actions=("rollback-canary",),
)  # fmt: skip
scenario(
    name="slow-model-load", number="5", title="Slow model loading",
    scope="llm-canary restarted with a 60 s delay before the model copy (init container)",
    duration_s=180, expected_failure="the canary is unavailable for over a minute while loading",
    expected_monitoring="readiness and health checks keep traffic away; no SLO page",
    safety_limits="canary only",
    stop_conditions="the new pod is ready, or 3 minutes",
    recovery="undo deployment/llm-canary to the revision recorded before the fault",
    inject=lambda: CANARY.inject("patch", "deployment/llm-canary", "--type=json", "-p", json.dumps([
        {"op": "replace", "path": "/spec/template/spec/initContainers/0/command",
         "value": ["sh", "-c", "sleep 60; cp /model/model.gguf /models/model.gguf"]}])),
    recover=CANARY.recover,
    affected=("chat/canary",),
)  # fmt: skip
scenario(
    name="crash-loop", number="7", title="Pod crash loop (bad model path)",
    scope="llm-canary rolled out with a model path that does not exist",
    duration_s=240, expected_failure="the new canary pod crash-loops; the old pod keeps serving "
                                     "(maxUnavailable 0)",
    expected_monitoring="DeploymentRolloutStuck / PodCrashLooping tickets; no user impact",
    safety_limits="canary only; rollout undone afterwards",
    stop_conditions="duration elapsed",
    recovery="undo deployment/llm-canary to the revision recorded before the fault",
    inject=lambda: CANARY.inject("patch", "deployment/llm-canary", "--type=json", "-p", json.dumps([
        {"op": "replace", "path": "/spec/template/spec/containers/0/args/1",
         "value": "/models/missing.gguf"}])),
    recover=CANARY.recover,
    affected=("chat/canary",),
)  # fmt: skip
scenario(
    name="missing-telemetry", number="8", title="Missing request-completion events",
    scope="the gateway drops 50% of terminal events for chat/stable (fault hook)",
    duration_s=360, expected_failure="half the requests never reach a terminal state at the monitor",
    expected_monitoring="TelemetryLoss on chat/stable once requests expire (request_timeout 180 s); "
                        "availability unaffected under missing: exclude",
    safety_limits="telemetry only; no user impact",
    stop_conditions="duration elapsed",
    recovery="clear the fault hook",
    inject=lambda: gateway_faults("stable", drop_terminal=0.5),
    recover=lambda: gateway_faults("stable", drop_terminal=0.0),
    observe_after_s=300,
)  # fmt: skip
scenario(
    name="network-latency", number="9", title="Network latency spike (canary)",
    scope="the gateway delays every canary request by 2.5 s before forwarding (fault hook)",
    duration_s=300, expected_failure="canary TTFT exceeds 2 s for every request",
    expected_monitoring="TailLatencyBreach on chat/canary within a few windows (TTFT burn pages "
                        "take far longer at a 95% objective); rollback-canary (enforce)",
    safety_limits="canary only, 2.5 s",
    stop_conditions="canary scaled to 0 or duration elapsed",
    recovery="clear the fault; scale llm-canary back to 1",
    inject=lambda: gateway_faults("canary", delay_ms=2500),
    recover=lambda: (gateway_faults("canary", delay_ms=0), scale("deployment", "llm-canary", 1)),
    affected=("chat/canary",), enforce_actions=("rollback-canary",),
)  # fmt: skip
scenario(
    name="partial-outage", number="10", title="Partial service outage (canary down)",
    scope="llm-canary scaled to 0 without telling the gateway",
    duration_s=180, expected_failure="requests routed to the canary fail until it is ejected",
    expected_monitoring="BackendEjected within seconds; a few canary errors; no page",
    safety_limits="canary only",
    stop_conditions="duration elapsed",
    recovery="scale llm-canary back to 1",
    inject=lambda: scale("deployment", "llm-canary", 0),
    recover=lambda: scale("deployment", "llm-canary", 1),
    affected=("chat/canary",),
)  # fmt: skip
scenario(
    name="bad-slo-config", number="12", title="Incorrect SLO configuration",
    scope="an invalid SLO file is pushed and a reload requested",
    duration_s=60, expected_failure="none: the reload must be refused",
    expected_monitoring="reload answers 422 with the problems; ConfigReloadFailed ticket; the "
                        "previous configuration stays active",
    safety_limits="configuration only", stop_conditions="reload answered",
    recovery="restore the committed SLO file",
    inject=lambda: _push_slo("objective: 0.995", "objective: 1.5"),
    recover=lambda: _push_slo("objective: 1.5", "objective: 0.995"),
    observe_after_s=120,
)  # fmt: skip
scenario(
    name="monitor-crash", number="14", title="Monitor process crash",
    scope="the monitor's process is killed with SIGKILL from the node (no shutdown handler, no "
          "final checkpoint); the container restarts in the same pod",
    duration_s=60, expected_failure="no monitoring for the restart; telemetry buffers in the gateway",
    expected_monitoring="pod restarts; recovery replays the journal after the last checkpoint; "
                        "no double counting; MonitorDown only if down > 2 minutes",
    safety_limits="monitor only", stop_conditions="monitor ready again",
    recovery="automatic (StatefulSet)",
    # a forced pod deletion still lets the kubelet send SIGTERM first, and the monitor's graceful
    # shutdown then writes a final checkpoint, so recovery replays nothing (review 02)
    inject=lambda: _kill_monitor_process(),
    recover=_noop,
    affected=(),
)  # fmt: skip
scenario(
    name="checkpoint-corruption", number="15", title="Corrupted newest checkpoint",
    scope="one byte of the newest checkpoint is flipped, then the monitor restarts",
    duration_s=60, expected_failure="the newest checkpoint fails its SHA-256 check",
    expected_monitoring="recovery falls back to the previous checkpoint and replays more of the "
                        "journal; the state is complete",
    safety_limits="monitor state only; the journal is untouched",
    stop_conditions="monitor ready again", recovery="automatic",
    inject=lambda: _corrupt_checkpoint(),
    recover=_noop, affected=(),
)  # fmt: skip
scenario(
    name="loss-of-prometheus", number="C1", title="Loss of Prometheus",
    scope="Prometheus scaled to 0 for 4 minutes",
    duration_s=240, expected_failure="the conventional alert path stops; dashboards go blank",
    expected_monitoring="the SIT engine keeps evaluating and pushing its own alerts to "
                        "Alertmanager; the Watchdog stops (an external dead man's switch would page)",
    safety_limits="monitoring plane only", stop_conditions="duration elapsed",
    recovery="scale statefulset/prometheus to 1",
    inject=lambda: scale("statefulset", "prometheus", 0),
    recover=lambda: (scale("statefulset", "prometheus", 1),
                     kubectl("rollout", "status", "statefulset/prometheus", "--timeout=300s",
                             timeout=320)),
    affected=(),
)  # fmt: skip
scenario(
    name="loss-of-collector", number="C2", title="Loss of the OpenTelemetry Collector",
    scope="the collector scaled to 0", duration_s=180,
    expected_failure="spans cannot be exported", expected_monitoring="no effect on serving or on "
    "metrics; the gateway's span queue drops spans",
    safety_limits="tracing only", stop_conditions="duration elapsed",
    recovery="scale deployment/otel-collector to 1",
    inject=lambda: scale("deployment", "otel-collector", 0),
    recover=lambda: scale("deployment", "otel-collector", 1),
    affected=(),
)  # fmt: skip
scenario(
    name="clock-skew", number="C3", title="Time synchronisation problem",
    scope="the gateway stamps chat/canary events 10 minutes in the future (fault hook)",
    duration_s=180, expected_failure="the monitor refuses the events as future",
    expected_monitoring="sit_ingest_records_total{status=\"future\"} grows; canary stream goes "
                        "silent at the monitor; TelemetryLoss/StreamSilent",
    safety_limits="telemetry only", stop_conditions="duration elapsed",
    recovery="clear the fault hook",
    inject=lambda: gateway_faults("canary", clock_offset_s=600),
    recover=lambda: gateway_faults("canary", clock_offset_s=0),
    affected=("chat/canary",),
)  # fmt: skip
scenario(
    name="api-unavailable", number="C4", title="Kubernetes API unavailable to the controller",
    scope="the monitor's RoleBinding is deleted while a page-level incident needs an action",
    duration_s=300, expected_failure="the action cannot read or change the deployment",
    expected_monitoring="the action is recorded as failed (HTTP 403) in the audit log; nothing "
                        "crashes; the incident stays open for a human",
    safety_limits="RBAC restored afterwards", stop_conditions="duration elapsed",
    recovery="re-apply the RoleBinding; clear the fault; scale llm-canary to 1",
    inject=lambda: (kubectl("delete", "rolebinding", "monitor-actions"),
                    gateway_faults("canary", error_rate=0.5)),
    recover=lambda: (gateway_faults("canary", error_rate=0.0), _restore_rbac(),
                     scale("deployment", "llm-canary", 1)),
    affected=("chat/canary",), enforce_actions=("rollback-canary",),
)  # fmt: skip
scenario(
    name="fighting-controller", number="C5", title="Partially applied mitigation",
    scope="while rollback-canary runs, a second actor keeps setting llm-canary back to 1 replica",
    duration_s=300, expected_failure="the action's verification fails",
    expected_monitoring="the controller records verification failure and rolls back (compensates) "
                        "instead of fighting; the incident stays open",
    safety_limits="canary only", stop_conditions="duration elapsed",
    recovery="stop the second actor; clear the fault",
    inject=lambda: (gateway_faults("canary", error_rate=0.5), _start_fighter()),
    recover=lambda: (_stop_fighter(), gateway_faults("canary", error_rate=0.0),
                     scale("deployment", "llm-canary", 1)),
    affected=("chat/canary",), enforce_actions=("rollback-canary",),
)  # fmt: skip


scenario(
    name="failed-deployment", number="11", title="Failed deployment (gateway image missing)",
    scope="the gateway Deployment is updated to an image that does not exist",
    # the alert needs the 120 s progress deadline, its own 2 minutes and a scrape and an
    # evaluation; the first run's 240 s ended just before it could fire (18:03, superseded)
    duration_s=360, expected_failure="the new gateway pod cannot start; the rollout stalls",
    expected_monitoring="the old pods keep serving (maxUnavailable 0); DeploymentRolloutStuck "
                        "after the progress deadline (120 s); no user impact",
    safety_limits="rollout undone afterwards", stop_conditions="duration elapsed",
    recovery="undo deployment/gateway to the revision recorded before the fault",
    inject=lambda: GATEWAY.inject("set", "image", "deployment/gateway",
                                  "gateway=sit:does-not-exist"),
    recover=GATEWAY.recover,
    affected=(),
)  # fmt: skip
scenario(
    name="alert-storm", number="13", title="Alert storm (a wrong, valid SLO threshold)",
    scope="a TTFT threshold of 0.05 s (valid but absurd) is loaded for every stream",
    duration_s=300, expected_failure="every stream breaches its TTFT SLO at once",
    expected_monitoring="many alerts, few notifications: grouping by stream and inhibition keep "
                        "pages to about one per stream",
    safety_limits="configuration only; restored afterwards", stop_conditions="duration elapsed",
    recovery="restore the committed SLO file and reload",
    inject=lambda: _push_slo("threshold: 2s, timeouts", "threshold: 50ms, timeouts"),
    recover=lambda: _push_slo("threshold: 50ms, timeouts", "threshold: 2s, timeouts"),
    affected=("chat/stable", "chat/canary"),
)  # fmt: skip
scenario(
    name="autoscaling-instability", number="16", title="Autoscaling under oscillating load",
    scope="a square-wave burst load (on 90 s, off 90 s) for 9 minutes",
    duration_s=540, expected_failure="CPU utilisation of llm-stable swings across the HPA target",
    expected_monitoring="the HPA scales up at most once and does not flap (scale-down "
                        "stabilisation 300 s)",
    safety_limits="llm-stable HPA max 2 replicas (raised from the kind overlay's 1 for this "
                  "drill only)", stop_conditions="duration elapsed",
    recovery="delete the burst job; set the HPA maximum back to 1 (the extra replica goes)",
    inject=lambda: (_hpa_max("llm-stable", 2),
                    loadgen_job("wave", "--target", "http://gateway:8000", "--rate", "0.5",
                                "--duration", "540", "--schedule",
                                "0:4,90:0.2,180:4,270:0.2,360:4,450:0.2", "--max-tokens", "48")),
    recover=lambda: (kubectl("delete", "job", "wave", "--ignore-not-found", "--wait=false"),
                     _hpa_max("llm-stable", 1)),
    affected=("chat/stable", "chat/canary"), observe_after_s=360,
)  # fmt: skip
scenario(
    name="controller-restart", number="C6", title="Controller restart in the middle of an action",
    # The first design kept verification waiting with a second actor; since verification holds
    # each change for 15 s (I55), that actor would make the action roll back within seconds and
    # race the kill, so the hold itself is the window the kill lands in.
    scope="the monitor's process is killed from the node while rollback-canary verifies its "
          "change (2-4 s after the write, inside the 15 s verification hold)",
    duration_s=360, expected_failure="the action is interrupted mid-flight",
    expected_monitoring="after the restart the audit log records it as interrupted and it is "
                        "not retried automatically",
    safety_limits="canary only", stop_conditions="duration elapsed",
    recovery="clear the fault; scale llm-canary to 1",
    inject=lambda: (gateway_faults("canary", error_rate=0.5), _kill_monitor_when_action_starts()),
    recover=lambda: (gateway_faults("canary", error_rate=0.0),
                     scale("deployment", "llm-canary", 1)),
    affected=("chat/canary",), enforce_actions=("rollback-canary",),
)  # fmt: skip
scenario(
    name="network-partition", number="C7", title="Network partition between gateway and monitor",
    scope="a NetworkPolicy blocks the gateways (only) from reaching the monitor for 12 minutes, and "
          "their established connections are cut",
    duration_s=720, expected_failure="telemetry cannot be delivered",
    expected_monitoring="the gateways buffer (sit_gateway_telemetry_pending grows) and deliver on "
                        "heal, where events older than the lateness are counted late; the monitor "
                        "sees no traffic: MonitorNotIngesting (about 10 minutes) or StreamSilent "
                        "(10 empty windows)",
    safety_limits="telemetry only", stop_conditions="duration elapsed",
    recovery="re-apply the committed NetworkPolicies",
    inject=lambda: _partition(True), recover=lambda: _partition(False),
    affected=("chat/stable", "chat/canary"),
)  # fmt: skip
scenario(
    name="storage-interruption", number="C8", title="Storage interruption (checkpoints not writable)",
    scope="the monitor's checkpoint directory is made read-only for 4 minutes",
    duration_s=240, expected_failure="checkpoints fail",
    expected_monitoring="sit_checkpoint_failures_total grows; the journal keeps accepting inputs; "
                        "no data loss; checkpoints resume after the fix",
    safety_limits="monitor state only", stop_conditions="duration elapsed",
    recovery="restore the directory's permissions",
    inject=lambda: kubectl("exec", "monitor-0", "--", "chmod", "500", "/var/lib/sit/checkpoints"),
    recover=lambda: kubectl("exec", "monitor-0", "--", "chmod", "700", "/var/lib/sit/checkpoints"),
    affected=(),
)  # fmt: skip


# The order of run-all. Drills that enforce rollback-canary are at least 40 minutes apart: the
# action's cooldown is 30 minutes and its rate limit two an hour, both counted from real changes
# in the audit log (dry runs and failed writes do not count).
DEFAULT_ORDER = [
    "error-rate",
    "cpu-saturation",
    "memory-exhaustion",
    "queue-overload",
    "slow-model-load",
    "network-latency",
    "crash-loop",
    "missing-telemetry",
    "partial-outage",
    "bad-slo-config",
    "monitor-crash",
    "api-unavailable",
    "checkpoint-corruption",
    "loss-of-prometheus",
    "loss-of-collector",
    "clock-skew",
    "failed-deployment",
    "fighting-controller",
    "alert-storm",
    "autoscaling-instability",
    "network-partition",
    "storage-interruption",
    "controller-restart",
]


# What each drill must show to pass (checked from its own record; the matrix prints the verdict).
# alerts_any: at least one alert seen whose "name|label" starts with one of these; incident: an
# incident opened during the drill; mitigation: a change was applied (enforce drills);
# no_mitigation: no change was applied; failed_action: an action failed (the API was denied).
# Every drill must also recover (SLIs healthy for three samples after the fault) and raise no
# alert on a stream the fault did not touch.
EXPECT: dict[str, dict[str, Any]] = {
    "error-rate": {
        "alerts_any": ["HighErrorRate|chat/canary", "AvailabilityBurnRate|chat/canary"],
        "incident": True,
        "mitigation": True,
    },
    "cpu-saturation": {
        "alerts_any": [
            "TailLatencyBreach|chat/stable",
            "TTFTBurnRate|chat/stable",
            "LatencyBurnRate|chat/stable",
        ],
        "incident": True,
        "mitigation": True,
    },
    "memory-exhaustion": {
        "alerts_any": ["BackendEjected", "PodCrashLooping"],
        "no_mitigation": True,
    },
    "queue-overload": {
        "alerts_any": ["QueueBuildup", "AdmissionSaturated", "AvailabilityBurnRate"]
    },
    "slow-model-load": {"no_mitigation": True},
    "network-latency": {
        "alerts_any": ["TailLatencyBreach|chat/canary", "TTFTBurnRate|chat/canary"],
        "incident": True,
        "mitigation": True,
    },
    "crash-loop": {
        "alerts_any": ["PodCrashLooping", "DeploymentRolloutStuck"],
        "no_mitigation": True,
    },
    "missing-telemetry": {"alerts_any": ["TelemetryLoss|chat/stable"], "no_mitigation": True},
    "partial-outage": {"alerts_any": ["BackendEjected"], "no_mitigation": True},
    "bad-slo-config": {"alerts_any": ["ConfigReloadFailed"], "no_mitigation": True},
    "monitor-crash": {"no_mitigation": True},
    "checkpoint-corruption": {"no_mitigation": True},
    "loss-of-prometheus": {"no_mitigation": True},
    "loss-of-collector": {"no_mitigation": True},
    "clock-skew": {
        "alerts_any": ["TelemetryLoss|chat/canary", "StreamSilent|chat/canary"],
        "no_mitigation": True,
    },
    "api-unavailable": {
        "alerts_any": ["HighErrorRate|chat/canary", "AvailabilityBurnRate|chat/canary"],
        "incident": True,
        "failed_action": True,
        "no_mitigation": True,
    },
    "fighting-controller": {
        "alerts_any": ["HighErrorRate|chat/canary", "AvailabilityBurnRate|chat/canary"],
        "incident": True,
        "rolled_back": True,
    },
    "failed-deployment": {"alerts_any": ["DeploymentRolloutStuck"], "no_mitigation": True},
    "alert-storm": {"alerts_any": ["TTFTBurnRate"]},
    # the HPA may add the one extra replica once and must not remove it while the load oscillates
    # (scale-down stabilisation 300 s); counted from the Running llm-stable pods in the samples
    "autoscaling-instability": {"max_scale_ups": 1, "max_scale_downs_in_fault": 0},
    # the first run's 3-minute fault was shorter than both alerts' designed detection times, and
    # its policy did not cut the gateways' established connection (AUDIT_V3 I60)
    "network-partition": {
        "alerts_any": ["MonitorNotIngesting", "StreamSilent", "TelemetryLoss"],
        "no_mitigation": True,
    },
    "storage-interruption": {"no_mitigation": True},
    "controller-restart": {
        "alerts_any": ["HighErrorRate|chat/canary", "AvailabilityBurnRate|chat/canary"],
        "incident": True,
        "interrupted": True,
    },
}


def replica_changes(samples: list[dict[str, Any]], t0: float, t1: float,
                    prefix: str = "llm-stable-") -> dict[str, int]:  # fmt: skip
    """Scale-ups and scale-downs of a Deployment between t0 and t1, from the number of its
    Running pods in consecutive samples."""
    counts = [sum(1 for p in x.get("pods", []) if p.startswith(prefix) and "|Running|" in p)
              for x in samples if t0 <= x.get("t", 0) <= t1]  # fmt: skip
    pairs = list(itertools.pairwise(counts))
    return {"ups": sum(b > a for a, b in pairs), "downs": sum(b < a for a, b in pairs),
            "max": max(counts, default=0)}  # fmt: skip


def verdict(name: str, first: dict[str, float | None], alerts_seen: set[str],
            false_pos: list[str], audit: list[dict[str, Any]],
            scaling: dict[str, int] | None = None) -> tuple[str, list[str]]:  # fmt: skip
    e = EXPECT.get(name, {})
    unmet = []
    ups, downs = (scaling or {}).get("ups", 0), (scaling or {}).get("downs", 0)
    if "max_scale_ups" in e and ups > e["max_scale_ups"]:
        unmet.append(f"llm-stable scaled up {ups} times (at most {e['max_scale_ups']})")
    if "max_scale_downs_in_fault" in e and downs > e["max_scale_downs_in_fault"]:
        unmet.append(f"llm-stable scaled down {downs} times while the load oscillated")
    if e.get("alerts_any") and not any(a.startswith(tuple(e["alerts_any"])) for a in alerts_seen):
        unmet.append(f"none of the expected alerts {e['alerts_any']}")
    if e.get("incident") and first.get("incident") is None:
        unmet.append("no incident opened")
    if e.get("mitigation") and first.get("mitigation") is None:
        unmet.append("no change applied")
    if e.get("no_mitigation") and first.get("mitigation") is not None:
        unmet.append("a change was applied")
    events = [a.get("event") for a in audit]
    if e.get("failed_action") and "failed" not in events:
        unmet.append("no failed action recorded")
    if e.get("rolled_back") and "rolled_back" not in events:
        unmet.append("no rollback recorded")
    if e.get("interrupted") and "interrupted" not in events:
        unmet.append("no interrupted action recorded")
    if first.get("recovery") is None:
        unmet.append("no recovery observed")
    if false_pos:
        unmet.append(f"alerts on untouched streams: {false_pos}")
    return ("pass" if not unmet else "fail"), unmet


def _hpa_max(name: str, n: int) -> None:
    kubectl("patch", "hpa", name, "--type", "merge", "-p", json.dumps({"spec": {"maxReplicas": n}}))


def _kill_monitor_when_action_starts() -> None:
    import threading

    def watch() -> None:
        deadline = now() + 240
        while now() < deadline:
            audit = monitor("/v1/audit?n=20") or []
            if any(a.get("event") == "applied" and a.get("wall", 0) > now() - 60 for a in audit):
                time.sleep(2)
                # SIGKILL from the node, as in drills 14 and 15: a pod deletion, even forced,
                # sends SIGTERM, and a graceful shutdown lets running actions finish
                _kill_monitor_process()
                return
            time.sleep(2)

    threading.Thread(target=watch, daemon=True).start()


def _partition(on: bool) -> None:
    """Cut the gateways off the monitor: the committed ``monitor-ingress`` policy without the
    gateway, then the node's connection-tracking entries to the monitor's port deleted, because a
    NetworkPolicy is checked only for new connections and the first run's gateways kept sending
    on theirs (AUDIT_V3 I60); raise unless the monitor's applied ingest then stops."""
    if on:
        import yaml

        docs = yaml.safe_load_all((ROOT / "deploy/k8s/base/networkpolicies.yaml").read_text())
        pol = next(x for x in docs if x and x["metadata"]["name"] == "monitor-ingress")
        pol["metadata"]["namespace"] = NS
        for rule in pol["spec"]["ingress"]:
            rule["from"] = [f for f in rule["from"] if f.get("podSelector", {}).get(
                "matchLabels", {}).get("app.kubernetes.io/name") != "gateway"]  # fmt: skip
        subprocess.run(["kubectl", "--context", CTX, "apply", "-f", "-"], input=json.dumps(pol),
                       text=True, check=True, capture_output=True)  # fmt: skip
        ip = kubectl("get", "pod", "monitor-0", "-o", "jsonpath={.status.podIP}").strip()
        node = kubectl("get", "pod", "monitor-0", "-o", "jsonpath={.spec.nodeName}").strip()
        time.sleep(2)  # let the policy reach the node's rules first
        for _ in range(3):  # exit status 1 only means no entry matched
            subprocess.run(["docker", "exec", node, "conntrack", "-D", "-p", "tcp", "--orig-dst",
                            ip, "--orig-port-dst", "8080"], capture_output=True)  # fmt: skip
            time.sleep(1)

        def applied() -> int:
            st = monitor("/v1/status") or {}
            return int((st.get("counts") or {}).get("applied", -1))

        time.sleep(5)
        first = applied()
        time.sleep(20)
        grew = applied() - first
        if first < 0 or grew != 0:
            raise RuntimeError(f"fault not applied: the monitor applied {grew} records in the 20 s "
                               "after the partition (or its status could not be read)")  # fmt: skip
    else:
        subprocess.run(["kubectl", "--context", CTX, "-n", NS, "apply", "-f",
                        str(ROOT / "deploy/k8s/base/networkpolicies.yaml")], check=True,
                       capture_output=True)  # fmt: skip


def _push_slo(old: str, new: str) -> None:
    name = monitor_configmap()
    data = json.loads(kubectl("get", "configmap", name, "-o", "json"))
    data["data"]["slo.yaml"] = data["data"]["slo.yaml"].replace(old, new, 1)
    for k in ("resourceVersion", "uid", "creationTimestamp", "managedFields"):
        data["metadata"].pop(k, None)
    subprocess.run(["kubectl", "--context", CTX, "-n", NS, "replace", "-f", "-"],
                   input=json.dumps(data), text=True, check=True, capture_output=True)  # fmt: skip
    for _ in range(40):
        if new in kubectl(
            "exec", "monitor-0", "--", "cat", "/etc/sit/config/slo.yaml", check=False
        ):
            break
        time.sleep(3)
    with contextlib.suppress(Exception):
        http("POST", f"http://127.0.0.1:{PORTS['monitor'][0]}/v1/config/reload",
             token=secret("operator-token"))  # fmt: skip


def _kill_monitor_process() -> None:
    """SIGKILL the monitor's main process from the kind node (``kill -9`` from inside the
    container cannot kill its PID 1)."""
    cid = (
        kubectl(
            "get", "pod", "monitor-0", "-o", "jsonpath={.status.containerStatuses[0].containerID}"
        )
        .strip()
        .split("://")[-1]
    )
    node = kubectl("get", "pod", "monitor-0", "-o", "jsonpath={.spec.nodeName}").strip()
    info = json.loads(subprocess.run(["docker", "exec", node, "crictl", "inspect", cid],
                                     capture_output=True, text=True, check=True).stdout)  # fmt: skip
    pid = int(info["info"]["pid"])
    subprocess.run(["docker", "exec", node, "kill", "-9", str(pid)], check=True)


def _corrupt_checkpoint() -> None:
    files = kubectl("exec", "monitor-0", "--", "sh", "-c",
                    "ls -1 /var/lib/sit/checkpoints/state-*.ckpt").split()  # fmt: skip
    newest = sorted(files)[-1]
    kubectl("exec", "monitor-0", "--", "python", "-c",
            "import sys; p=sys.argv[1]; b=bytearray(open(p,'rb').read()); b[-100]^=0xFF; "
            "open(p,'wb').write(bytes(b))", newest)  # fmt: skip
    # killed, not deleted: a graceful shutdown would write a fresh checkpoint over the damage
    _kill_monitor_process()


def _restore_rbac() -> None:
    subprocess.run(["kubectl", "--context", CTX, "-n", NS, "apply", "-f",
                    str(ROOT / "deploy/k8s/base/monitor/rbac.yaml")], check=True,
                   capture_output=True)  # fmt: skip


_FIGHTER: list[subprocess.Popen[bytes]] = []


def _start_fighter() -> None:
    cmd = (f"while true; do kubectl --context {CTX} -n {NS} scale deployment/llm-canary "
           "--replicas=1 >/dev/null 2>&1; sleep 2; done")  # fmt: skip
    _FIGHTER.append(subprocess.Popen(["bash", "-c", cmd]))


def _stop_fighter() -> None:
    while _FIGHTER:
        p = _FIGHTER.pop()
        p.terminate()
        with contextlib.suppress(Exception):
            p.wait(timeout=5)


# ------------------------------------------------------------------------------------- observing

SLOW_TTFT = 2.0


def alert_id(name: str, labels: dict[str, Any]) -> str:
    """``name|stream`` (the backend for alerts without a stream), plus ``|window`` for burn-rate
    alerts, so a page rule firing anew is told apart from a ticket rule still firing."""
    out = f"{name}|{labels.get('stream', labels.get('backend', ''))}"
    return out + (f"|{labels['window']}" if labels.get("window") else "")


FAST = ("HighErrorRate", "ServiceUnavailable", "TailLatencyBreach", "QueueBuildup")
PAGE_WINDOWS = ("1h-5m", "6h-30m")


def calm_for(sc: Scenario, s: dict[str, Any]) -> bool:
    """Steady state for a drill: healthy SLIs, both monitoring paths up, and no fast signal or
    burn-rate page firing on a stream the drill will touch (a drill must not start inside the
    previous one's alerts)."""
    if degraded(s) or not s.get("monitor_up") or not s.get("prom_up"):
        return False
    streams = set(sc.affected)
    for a in (s.get("prom_alerts") or []) + (s.get("engine_alerts") or []):
        name, stream, *rest = a.split("|")
        if streams and stream not in streams:
            continue
        if name in FAST or (rest and rest[0] in PAGE_WINDOWS):
            return False
    return True


def sample(sc: Scenario, t0: float) -> dict[str, Any]:
    """One observation of everything the drill record needs."""
    s: dict[str, Any] = {"t": now()}
    s["err_ratio_1m"] = prom_scalar(
        'sum by (stream) (rate(sit_gateway_requests_total{outcome=~"error|timeout|rejected"}[1m])) '
        '/ sum by (stream) (rate(sit_gateway_requests_total{outcome!~"client_error|cancelled"}[1m]))'
    )
    s["ttft_p95_1m"] = prom_scalar(
        "histogram_quantile(0.95, sum by (le, backend) (rate(sit_gateway_ttft_seconds_bucket[1m])))"
    )
    s["rejected_1m"] = prom_scalar(
        'sum(increase(sit_gateway_requests_total{outcome="rejected"}[1m]))'
    )
    # the instruments' own delay (review 04, M5): the gateway's loop lag is the error of every TTFT
    # it reports; the monitor's is how long it stalled
    s["gateway_loop_lag_max_s"] = prom_scalar("max(sit_gateway_event_loop_lag_max_seconds)")
    s["monitor_loop_lag_max_s"] = prom_scalar("max(sit_event_loop_lag_max_seconds)")
    s["prom_up"] = prom_scalar("up") is not None
    alerts = prom('ALERTS{alertstate="firing"}')
    s["prom_alerts"] = sorted({alert_id(a["metric"]["alertname"], a["metric"]) for a in alerts
                               if a["metric"]["alertname"] not in ("Watchdog",)})  # fmt: skip
    st = monitor("/v1/status")
    s["monitor_up"] = st is not None
    if st is not None:
        s["engine_alerts"] = sorted(
            {alert_id(a["name"], a["labels"]) for a in st.get("alerts", [])}
        )
        s["sit_alerts"] = [a for a in s["engine_alerts"] if a.startswith("SITEarlyWarning")]
        s["ingest"] = st.get("counts")
        s["kill_switch"] = (st.get("actions") or {}).get("kill_switch")
    incs = monitor("/v1/incidents") or []
    s["incidents"] = sorted(f"{i['id']}|{i['state']}|{i['severity']}|{json.dumps(i['key'])}"
                            for i in incs if i["opened_at"] >= t0 - 1)  # fmt: skip
    affected = set(sc.affected)
    s["drill_incidents"] = [x for x in s["incidents"]
                            if not affected or json.loads(x.split("|", 3)[3]).get("stream") in affected]  # fmt: skip
    audit = monitor("/v1/audit?n=50") or []
    s["audit"] = [f"{a['seq']}|{a['event']}|{a.get('action', '')}" for a in audit
                  if a.get("wall", 0) >= t0 - 1]  # fmt: skip
    pods = kubectl("get", "pods", "-o", "json", check=False)
    try:
        items = json.loads(pods)["items"]
        s["pods"] = sorted(
            f"{p['metadata']['name']}|{p['status'].get('phase')}|"
            + ",".join(f"{c['name']}:{'R' if c.get('ready') else 'N'}:{c.get('restartCount', 0)}"
                       for c in p["status"].get("containerStatuses", []))
            for p in items)  # fmt: skip
    except (json.JSONDecodeError, KeyError):
        s["pods"] = []
    return s


def degraded(s: dict[str, Any]) -> bool:
    return bool((s.get("err_ratio_1m") or 0) > 0.05 or (s.get("ttft_p95_1m") or 0) > SLOW_TTFT
                or (s.get("rejected_1m") or 0) > 0)  # fmt: skip


def build_info() -> dict[str, Any]:
    """What was running: the repository commit (and whether the tree had uncommitted changes)
    and the image digests of the platform's own pods."""
    git = ["git", "-C", str(ROOT)]
    head = subprocess.run([*git, "rev-parse", "HEAD"], capture_output=True, text=True).stdout
    dirty = subprocess.run([*git, "status", "--porcelain", "--untracked-files=no"],
                           capture_output=True, text=True).stdout  # fmt: skip
    images: dict[str, str] = {}
    with contextlib.suppress(Exception):
        for p in json.loads(kubectl("get", "pods", "-o", "json"))["items"]:
            for c in p["status"].get("containerStatuses", []):
                if c["name"] in ("monitor", "gateway", "llm"):
                    images[f"{p['metadata']['name']}/{c['name']}"] = c.get("imageID", "")
    return {"commit": head.strip(), "uncommitted_changes": bool(dirty.strip()), "images": images}


def run(sc: Scenario, out: Path, fw: Forwards) -> dict[str, Any]:
    d = out / sc.name
    d.mkdir(parents=True, exist_ok=True)
    fw.ensure()
    build = build_info()
    samples: list[dict[str, Any]] = []
    timeline: list[dict[str, Any]] = []
    last: dict[str, Any] = {}

    # every sample is also appended to samples.jsonl as it is taken, so a crash of the harness
    # (or a run whose directory is moved away) does not lose the drill's raw record
    stream = d / "samples.jsonl"
    stream.write_text("")

    def observe(t0: float) -> dict[str, Any]:
        fw.ensure()
        s = sample(sc, t0)
        samples.append(s)
        d.mkdir(parents=True, exist_ok=True)
        with stream.open("a") as f:
            f.write(json.dumps(s, default=str) + "\n")
        for k in ("prom_alerts", "engine_alerts", "incidents", "audit", "pods", "monitor_up",
                  "prom_up", "kill_switch"):  # fmt: skip
            if s.get(k) != last.get(k):
                timeline.append({"t": s["t"], "at": iso(s["t"]), "what": k, "value": s.get(k)})
                last[k] = s.get(k)
        return s

    resolve_open_incidents(f"before drill {sc.name}: earlier incidents closed", timeline)
    if sc.enforce_actions:
        # the authorization lasts for this drill only (a longer one outlived an interrupted drill
        # once and let the monitor act after a restart: OPERATING_RECORD.md, Run 2)
        set_actions(
            sc.enforce_actions, minutes=(900 + sc.duration_s + sc.observe_after_s) / 60 + 10
        )
    # Steady-state check: inject only once the platform has looked healthy for three samples in a
    # row (at least 20 s, at most 15 minutes; the record says whether and when it got there).
    t_base = now()
    calm = 0
    last: dict[str, Any] = {}
    while now() < t_base + 900 and not (calm >= 3 and now() >= t_base + 20):
        last = observe(now())
        calm = calm + 1 if calm_for(sc, last) else 0
        time.sleep(5)
    steady = calm >= 3
    waited = round(now() - t_base, 1)
    # alerts firing when the fault starts belong to an earlier cause; a drill counts only alerts
    # that start firing after its fault (an alert that cleared during the wait counts if it fires)
    baseline_alerts: set[str] = set(last.get("prom_alerts") or []) | set(
        last.get("engine_alerts") or []
    )
    t_fault = now()
    timeline.append({"t": t_fault, "at": iso(t_fault), "what": "fault_start", "value": sc.scope})
    first: dict[str, float | None] = dict.fromkeys(
        ("degradation", "sit_alert", "conventional_alert", "incident", "action_decision",
         "mitigation", "recovery")
    )  # fmt: skip
    recovered_run = 0
    try:
        sc.inject()
        end = t_fault + sc.duration_s
        while now() < end:
            s = observe(t_fault)
            if first["degradation"] is None and degraded(s):
                first["degradation"] = s["t"]
            if first["sit_alert"] is None and s.get("sit_alerts"):
                first["sit_alert"] = s["t"]
            # alerts already firing before the fault (left over from an earlier drill) do not count
            conv = [
                a
                for a in (s.get("prom_alerts") or []) + (s.get("engine_alerts") or [])
                if not a.startswith(("SITEarlyWarning", "FaultInjectionActive", "KillSwitch"))
                and a not in baseline_alerts
            ]
            if first["conventional_alert"] is None and conv:
                first["conventional_alert"] = s["t"]
            if first["incident"] is None and s.get("drill_incidents"):
                first["incident"] = s["t"]
            events = [a.split("|")[1] for a in s.get("audit") or []]
            if first["action_decision"] is None and events:
                first["action_decision"] = s["t"]  # any decision: dry run, blocked, applied, ...
            if first["mitigation"] is None and any(e in ("applied", "succeeded") for e in events):
                first["mitigation"] = s["t"]  # a change was actually made
            time.sleep(5)
    finally:
        t_rec = now()
        timeline.append({"t": t_rec, "at": iso(t_rec), "what": "fault_end_recovery_started",
                         "value": sc.recovery})  # fmt: skip
        try:
            sc.recover()
        except Exception as e:
            timeline.append(
                {"t": now(), "at": iso(now()), "what": "recovery_error", "value": str(e)}
            )
        if sc.enforce_actions:
            with contextlib.suppress(Exception):
                set_actions(False)
    end = now() + sc.observe_after_s
    while now() < end:
        s = observe(t_fault)
        if not degraded(s) and s.get("monitor_up") and s.get("prom_up"):
            recovered_run += 1
            if recovered_run >= 3 and first["recovery"] is None:
                first["recovery"] = s["t"]
        else:
            recovered_run = 0
        time.sleep(5)
    window = max(60, int(now() - t_fault))
    impact = {o: prom_scalar(f'sum(increase(sit_gateway_requests_total{{outcome="{o}"}}[{window}s]))')
              for o in ("ok", "error", "timeout", "rejected", "cancelled", "client_error")}  # fmt: skip
    slow = prom_scalar(f"sum(increase(sit_gateway_ttft_seconds_count[{window}s])) - "
                       f"sum(increase(sit_gateway_ttft_seconds_bucket{{le=\"2.0\"}}[{window}s]))")  # fmt: skip
    bad_events = {r["metric"].get("slo", "?") + "|" + r["metric"].get("stream", "?"):
                  float(r["value"][1]) for r in prom(
                      f'sum by (slo, stream) (increase(sit_slo_events_total{{result="bad"}}[{window}s]))')}  # fmt: skip
    budget = {r["metric"].get("slo", "?") + "|" + r["metric"].get("stream", "?"): float(r["value"][1])
              for r in prom("sit_slo_budget_consumed_ratio")}  # fmt: skip
    affected = set(sc.affected)
    alerts_seen = {
        a for s in samples for a in (s.get("prom_alerts") or []) + (s.get("engine_alerts") or [])
    } - baseline_alerts
    false_pos = sorted(a for a in alerts_seen if a.split("|")[1].startswith("chat/")
                       and a.split("|")[1] not in affected and affected)  # fmt: skip
    audit_all = monitor("/v1/audit?n=200") or []
    failed_actions = [a for a in audit_all if a.get("wall", 0) >= t_fault
                      and a.get("event") in ("failed", "rollback_failed", "interrupted")]  # fmt: skip

    def rel(t: float | None) -> float | None:
        return None if t is None else round(t - t_fault, 1)

    scaling = replica_changes(samples, t_fault, t_rec)

    summary = {
        "scenario": sc.name, "number": sc.number, "title": sc.title, "scope": sc.scope,
        "duration_s": sc.duration_s, "expected_failure": sc.expected_failure,
        "expected_monitoring": sc.expected_monitoring, "safety_limits": sc.safety_limits,
        "stop_conditions": sc.stop_conditions, "recovery_procedure": sc.recovery,
        "fault_start": iso(t_fault), "fault_end": iso(t_rec),
        "seconds_from_fault_start": {k: rel(v) for k, v in first.items()},
        "user_visible_impact": {"requests": impact, "ttft_over_2s": slow},
        "slo_bad_events": bad_events, "budget_consumed_after": budget,
        "steady_state_before_fault": steady, "steady_state_wait_s": waited,
        "pre_existing_alerts": sorted(baseline_alerts),
        "alerts_seen": sorted(alerts_seen), "false_positive_alerts": false_pos,
        "failed_actions": [{"event": a["event"], "action": a.get("action"),
                            "detail": a.get("error") or a.get("reason")} for a in failed_actions],
        "actions": [a for a in audit_all if a.get("wall", 0) >= t_fault],
        "llm_stable_replicas_in_fault": scaling,
        "verdict": verdict(sc.name, first, alerts_seen, false_pos,
                           [a for a in audit_all if a.get("wall", 0) >= t_fault], scaling)[0],
        "unmet_expectations": verdict(sc.name, first, alerts_seen, false_pos,
                                      [a for a in audit_all if a.get("wall", 0) >= t_fault],
                                      scaling)[1],
        "samples": len(samples),
        "instrument_delay_s": {
            k: max((x.get(k) or 0.0 for x in samples if x.get("t", 0) >= t_fault), default=None)
            for k in ("gateway_loop_lag_max_s", "monitor_loop_lag_max_s")},
        "build": build,
    }  # fmt: skip
    # Close the drill like an operator would: resolve its incidents, so the next drill's alerts
    # open new incidents (an operator-resolved incident is never reopened).
    silence_lingering_tickets(sc, timeline)
    resolve_open_incidents(f"drill {sc.name} finished", timeline)
    d.mkdir(parents=True, exist_ok=True)
    (d / "timeline.json").write_text(json.dumps(timeline, indent=1, default=str))
    (d / "summary.json").write_text(json.dumps(summary, indent=1, default=str))
    return summary


def reset() -> int:
    """Undo every fault a drill can leave behind (after an interrupted run): the batch tier, the
    gateway's fault hooks, the canary, Prometheus, the Collector, the committed SLOs, action
    policy, RBAC and NetworkPolicies, and the burst jobs."""
    fw = Forwards()
    steps: list[tuple[str, Callable[[], object]]] = [
        ("batch tier to 0", lambda: scale("deployment", "batch-cpu", 0)),
        ("canary to 1", lambda: scale("deployment", "llm-canary", 1)),
        ("prometheus to 1", lambda: scale("statefulset", "prometheus", 1)),
        ("collector to 1", lambda: scale("deployment", "otel-collector", 1)),
        ("burst jobs", lambda: kubectl("delete", "job", "burst", "wave", "--ignore-not-found")),
        ("stable HPA maximum to 1", lambda: _hpa_max("llm-stable", 1)),
        ("RBAC", _restore_rbac),
        ("NetworkPolicies", lambda: _partition(False)),
        ("gateway fault hooks", _clear_gateway_faults),
    ]
    try:
        fw.ensure()
        steps.append(("committed SLOs and action policy", _restore_committed_config))
        for what, fn in steps:
            try:
                fn()
                print(f"reset: {what}: ok")
            except Exception as e:  # keep going: undo as much as possible
                print(f"reset: {what}: {e}")
    finally:
        fw.close()
    return 0


def _clear_gateway_faults() -> None:
    for b in ("stable", "canary"):
        gateway_faults(
            b,
            error_rate=0.0,
            delay_ms=0.0,
            drop_telemetry=0.0,
            drop_terminal=0.0,
            clock_offset_s=0.0,
        )


def _restore_committed_config() -> None:
    name = monitor_configmap()
    data = json.loads(kubectl("get", "configmap", name, "-o", "json"))
    data["data"]["slo.yaml"] = (ROOT / "deploy/config/slo.yaml").read_text()
    for k in ("resourceVersion", "uid", "creationTimestamp", "managedFields"):
        data["metadata"].pop(k, None)
    subprocess.run(["kubectl", "--context", CTX, "-n", NS, "replace", "-f", "-"],
                   input=json.dumps(data), text=True, check=True, capture_output=True)  # fmt: skip
    set_actions(False)  # writes the committed actions.yaml, reloads, checks the policy is active


def matrix(out: Path) -> str:
    """The chaos matrix: one row per drill record, times in seconds from the fault's start
    ("-" = did not happen within the drill), and the verdict on the drill's expectation."""
    rows = []
    order = {n: i for i, n in enumerate(DEFAULT_ORDER)}
    for p in sorted(out.glob("*/summary.json"), key=lambda p: order.get(p.parent.name, 99)):
        s = json.loads(p.read_text())
        f = s["seconds_from_fault_start"]
        req = (s.get("user_visible_impact") or {}).get("requests") or {}
        failed = sum(v or 0 for k, v in req.items() if k in ("error", "timeout", "rejected"))
        bad = sum(v or 0 for v in (s.get("slo_bad_events") or {}).values())
        rows.append((s["number"], s["title"], f.get("degradation"), f.get("conventional_alert"),
                     f.get("sit_alert"), f.get("incident"), f.get("action_decision"),
                     f.get("mitigation"), f.get("recovery"), round(failed), round(bad),
                     len(s["failed_actions"]), len(s["false_positive_alerts"]),
                     s.get("verdict", ""),
                     (s.get("instrument_delay_s") or {}).get("gateway_loop_lag_max_s")))  # fmt: skip
    head = ("| # | Drill | degradation | conventional alert | SIT alert | incident | action decision "
            "| change applied | recovery | failed requests | SLO-bad events | failed actions "
            "| false-positive alerts | verdict | gateway loop lag, max |\n"
            "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|\n")  # fmt: skip

    def f(x: Any) -> str:
        return "-" if x is None else f"{x:g} s" if isinstance(x, float) else str(x)

    return head + "".join(
        "| "
        + " | ".join(str(r[0:2][k]) for k in range(2))
        + " | "
        + " | ".join(f(x) for x in r[2:9])
        + f" | {r[9]} | {r[10]} | {r[11]} | {r[12]} | {r[13]} | "
        + ("-" if r[14] is None else f"{r[14] * 1000:.0f} ms")
        + " |\n"
        for r in rows
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["list", "run", "run-all", "matrix", "reset"])
    ap.add_argument("name", nargs="?")
    ap.add_argument("--out", default=str(ROOT / "results/drills"))
    ap.add_argument("--only", default="")
    ap.add_argument("--again", action="store_true", help="run-all: rerun recorded drills too")
    a = ap.parse_args()
    out = Path(a.out)
    # a SIGTERM (a stopped job, a timed-out command) must still run the `finally` blocks that
    # remove the fault and the drill authorization; Python's default SIGTERM handler would not
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    if a.cmd == "list":
        for sc in SCENARIOS:
            print(f"{sc.number:>4}  {sc.name:<22} {sc.title}")
        return 0
    if a.cmd == "reset":
        return reset()
    if a.cmd == "matrix":
        text = matrix(Path(a.name or a.out))
        print(text)
        return 0
    fw = Forwards()
    try:
        by_name = {s.name: s for s in SCENARIOS}
        order = a.only.split(",") if a.only else DEFAULT_ORDER
        if a.cmd == "run":
            chosen = [by_name[a.name]] if a.name in by_name else []
        else:
            unknown = [n for n in order if n not in by_name]
            if unknown:
                print(f"unknown scenarios: {unknown}", file=sys.stderr)
                return 2
            chosen = [by_name[n] for n in order]
        if not chosen:
            print("no such scenario", file=sys.stderr)
            return 2
        if a.cmd == "run-all":
            reset()  # a clean baseline, whatever an interrupted run left behind
        for sc in chosen:
            if a.cmd == "run-all" and (out / sc.name / "summary.json").exists() and not a.again:
                print(f"[drill] {sc.number} {sc.name}: already recorded, skipped", flush=True)
                continue
            print(f"[drill] {sc.number} {sc.name}: start {iso(now())}", flush=True)
            s = run(sc, out, fw)
            print(f"[drill] {sc.number} {sc.name}: {json.dumps(s['seconds_from_fault_start'])}",
                  flush=True)  # fmt: skip
            time.sleep(30)
    finally:
        _stop_fighter()
        fw.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
