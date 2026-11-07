"""The service configuration file (``deploy/config/sit.yaml``): parsing and strict validation.

One YAML document configures the engine, the alert conditions and policy, incidents, storage,
the HTTP server, authentication and the optional pieces (detectors, actions, Alertmanager,
sharding). SLOs and actions live in their own files because they change for different reasons and
are reviewed by different people. :func:`load_service_config` checks everything, including that
the referenced files exist and validate, and raises :class:`ServiceConfigError` listing every
problem (``sit validate deploy/config/sit.yaml``).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sit.ops.alerting import DEFAULT_INHIBIT, AlertPolicy
from sit.ops.engine import AlertThresholds, EngineConfig, EngineError
from sit.ops.incidents import IncidentPolicy
from sit.ops.slo import SLOConfig, SLOConfigError, load_slo_config, parse_duration

__all__ = ["ServiceConfig", "ServiceConfigError", "load_service_config", "parse_service_config"]


class ServiceConfigError(ValueError):
    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


@dataclass(frozen=True)
class DetectorRef:
    streams: tuple[str, ...]
    bundle: Path


@dataclass(frozen=True)
class ServiceConfig:
    revision: str
    engine: EngineConfig
    slos: SLOConfig | None
    slo_file: Path | None
    actions_file: Path | None
    detectors: tuple[DetectorRef, ...]
    storage_dir: Path
    fsync: str = "interval"
    fsync_interval_ms: float = 200.0
    checkpoint_interval_s: float = 60.0
    keep_checkpoints: int = 3
    #: the window-outputs file is rotated past this size, keeping ``outputs_keep`` older files
    #: (review 02, defect 4: it grew without bound on the state volume); 0 never rotates
    outputs_max_bytes: int = 32 << 20
    outputs_keep: int = 3
    # all interfaces: a container service; NetworkPolicies limit who connects
    listen_host: str = "0.0.0.0"  # nosec B104
    listen_port: int = 8080
    max_body_bytes: int = 4 << 20
    #: the Alertmanager webhook's largest body; a payload over it is refused with 413 before it
    #: is read (review 10, R3)
    webhook_max_bytes: int = 1 << 20
    #: lifecycle events the ingest queue may hold; beyond it a batch gets 429 (review 06, R6)
    queue_events: int = 200_000
    max_records_per_batch: int = 10_000
    queue_batches: int = 256
    tick_s: float = 1.0
    ack: str = "durable"
    drain_timeout_s: float = 20.0
    #: after start-up, the clock moves but no window closes for this long, so telemetry the
    #: gateways buffered while the monitor was down still counts (0 disables)
    startup_grace_s: float = 60.0
    incident_source: str = "internal"
    ingest_token_file: Path | None = None
    operator_token_file: Path | None = None
    #: Alertmanager's token for POST /v1/alertmanager, distinct from the ingest token so that a
    #: gateway cannot forge alerts (review 10, R2)
    webhook_token_file: Path | None = None
    checkpoint_key_file: Path | None = None
    #: serve without an ingest or operator token (refused otherwise: review 10, R11)
    allow_unauthenticated: bool = False
    alertmanager_url: str | None = None
    alertmanager_push_s: float = 15.0
    shard_index: int = 0
    shard_count: int = 1
    kill_switch_file: Path | None = None
    outputs_file: Path | None = None
    metrics_max_streams: int = 500
    #: streams /metrics always exports first (review 10, R3)
    metrics_priority_streams: tuple[str, ...] = ()
    extra: Mapping[str, Any] = field(default_factory=dict)


_TOP = {"apiVersion", "kind", "revision", "engine", "alerts", "policy", "incidents", "slo_file",
        "actions_file", "detectors", "storage", "server", "auth", "alertmanager", "shard",
        "kill_switch_file", "outputs_file", "metrics"}  # fmt: skip


def _dur(raw: Mapping[str, Any], key: str, default: float, where: str, p: list[str],
         allow_zero: bool = False) -> float:  # fmt: skip
    v = raw.get(key)
    if v is None:
        return default
    if allow_zero and v in (0, "0", "0s"):
        return 0.0
    try:
        return parse_duration(v)
    except ValueError as e:
        p.append(f"{where}.{key}: {e}")
        return default


def _int(raw: Mapping[str, Any], key: str, default: int, where: str, p: list[str],
         lo: int = 0) -> int:  # fmt: skip
    v = raw.get(key, default)
    if isinstance(v, bool) or not isinstance(v, int) or v < lo:
        p.append(f"{where}.{key} must be an integer >= {lo}")
        return default
    return v


def _num(raw: Mapping[str, Any], key: str, default: float, where: str, p: list[str]) -> float:
    v = raw.get(key, default)
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        p.append(f"{where}.{key} must be a number")
        return default
    return float(v)


def _section(doc: Mapping[str, Any], name: str, keys: set[str], p: list[str]) -> Mapping[str, Any]:
    raw = doc.get(name, {}) or {}
    if not isinstance(raw, Mapping):
        p.append(f"{name} must be a mapping")
        return {}
    unknown = set(raw) - keys
    if unknown:
        p.append(f"{name} has unknown key(s) {sorted(unknown)}")
    return raw


def _path(base: Path, v: Any) -> Path | None:
    if v in (None, ""):
        return None
    q = Path(str(v))
    return q if q.is_absolute() else base / q


def parse_service_config(doc: Any, base: Path = Path(".")) -> ServiceConfig:
    p: list[str] = []
    if not isinstance(doc, Mapping):
        raise ServiceConfigError(["the service configuration must be a mapping"])
    unknown = set(doc) - _TOP
    if unknown:
        p.append(f"unknown top-level key(s) {sorted(unknown)}")
    if doc.get("apiVersion") != "sit/v1" or doc.get("kind") != "ServiceConfig":
        p.append("apiVersion must be 'sit/v1' and kind 'ServiceConfig'")
    revision = doc.get("revision")
    if not isinstance(revision, str) or not revision:
        p.append("revision must be a non-empty string")
        revision = ""

    e = _section(doc, "engine", {"window", "allowed_lateness", "request_timeout",
                                 "dedup_retention", "max_future", "max_streams",
                                 "max_inflight_per_stream", "max_inflight_total",
                                 "max_dedup_total", "streams",
                                 "stream_idle_ttl", "sketch_eps", "t0", "budget_bucket"}, p)  # fmt: skip
    a = _section(doc, "alerts", {"latency_metric", "window_slo", "window_quantile", "n_min",
                                 "error_rate_window", "error_rate_threshold",
                                 "error_rate_min_events", "unavailable_window",
                                 "unavailable_min_events", "unavailable_max_success",
                                 "max_inflight", "max_queue", "max_missing_share",
                                 "missing_min_events", "silent_windows", "sit_severity"}, p)  # fmt: skip
    pol = _section(doc, "policy", {"for", "keep_firing_for", "group_by", "group_wait",
                                   "group_interval", "repeat_interval"}, p)  # fmt: skip
    inc = _section(doc, "incidents", {"source", "resolve_after", "reopen_window",
                                      "ack_timeout"}, p)  # fmt: skip
    sto = _section(doc, "storage", {"dir", "fsync", "fsync_interval", "checkpoint_interval",
                                    "keep_checkpoints", "outputs_max_bytes", "outputs_keep"},
                   p)  # fmt: skip
    srv = _section(doc, "server", {"listen", "max_body_bytes", "webhook_max_bytes",
                                   "queue_events", "max_records_per_batch", "queue_batches",
                                   "tick", "ack", "drain_timeout", "startup_grace"}, p)  # fmt: skip
    auth = _section(doc, "auth", {"ingest_token_file", "operator_token_file", "webhook_token_file",
                                  "checkpoint_key_file", "allow_unauthenticated"}, p)  # fmt: skip
    am = _section(doc, "alertmanager", {"url", "push_interval"}, p)
    sh = _section(doc, "shard", {"index", "count"}, p)
    met = _section(doc, "metrics", {"max_streams", "priority_streams"}, p)
    pri = met.get("priority_streams", [])
    if not isinstance(pri, list) or not all(isinstance(x, str) and x for x in pri):
        p.append("metrics.priority_streams must be a list of stream names")
        pri = []

    window_slo = a.get("window_slo")
    try:
        window_slo_s = parse_duration(window_slo) if window_slo is not None else None
    except ValueError as err:
        p.append(f"alerts.window_slo: {err}")
        window_slo_s = None
    thresholds = AlertThresholds(
        latency_metric=str(a.get("latency_metric", "ttft")),
        window_slo_s=window_slo_s,
        window_quantile=_num(a, "window_quantile", 0.95, "alerts", p),
        n_min=_int(a, "n_min", 20, "alerts", p, lo=1),
        error_rate_window_s=_dur(a, "error_rate_window", 300.0, "alerts", p),
        error_rate_threshold=_num(a, "error_rate_threshold", 0.05, "alerts", p),
        error_rate_min_events=_int(a, "error_rate_min_events", 20, "alerts", p, lo=1),
        unavailable_window_s=_dur(a, "unavailable_window", 180.0, "alerts", p),
        unavailable_min_events=_int(a, "unavailable_min_events", 10, "alerts", p, lo=1),
        unavailable_max_success=_num(a, "unavailable_max_success", 0.0, "alerts", p),
        max_inflight=a.get("max_inflight"),
        max_queue=a.get("max_queue"),
        max_missing_share=_num(a, "max_missing_share", 0.05, "alerts", p),
        missing_min_events=_int(a, "missing_min_events", 20, "alerts", p, lo=1),
        silent_windows=_int(a, "silent_windows", 5, "alerts", p, lo=1),
        sit_severity=str(a.get("sit_severity", "ticket")),
    )
    for k in ("max_inflight", "max_queue"):
        v = a.get(k)
        if v is not None and (isinstance(v, bool) or not isinstance(v, int) or v < 1):
            p.append(f"alerts.{k} must be a positive integer")

    def durmap(raw: Any, where: str) -> dict[str, float]:
        if raw is None:
            return {}
        if not isinstance(raw, Mapping):
            p.append(f"{where} must map alert names to durations")
            return {}
        out = {}
        for k, v in raw.items():
            try:
                out[str(k)] = 0.0 if v in (0, "0", "0s") else parse_duration(v)
            except ValueError as err:
                p.append(f"{where}.{k}: {err}")
        return out

    default_for = {"TailLatencyBreach": 60.0, "HighConcurrency": 120.0, "QueueBuildup": 120.0,
                   "TelemetryLoss": 120.0, "HighErrorRate": 120.0}  # fmt: skip
    group_by = pol.get("group_by", ["stream"])
    if not isinstance(group_by, list) or not all(isinstance(g, str) for g in group_by):
        p.append("policy.group_by must be a list of label names")
        group_by = ["stream"]
    policy = AlertPolicy(
        for_s={**default_for, **durmap(pol.get("for"), "policy.for")},
        keep_firing_for_s=durmap(pol.get("keep_firing_for"), "policy.keep_firing_for"),
        inhibit=DEFAULT_INHIBIT,
        group_by=tuple(group_by),
        group_wait_s=_dur(pol, "group_wait", 30.0, "policy", p, allow_zero=True),
        group_interval_s=_dur(pol, "group_interval", 300.0, "policy", p),
        repeat_interval_s=_dur(pol, "repeat_interval", 4 * 3600.0, "policy", p),
    )
    source = inc.get("source", "internal")
    if source not in ("internal", "alertmanager"):
        p.append("incidents.source must be 'internal' or 'alertmanager'")
    ipol = IncidentPolicy(
        resolve_after_s=_dur(inc, "resolve_after", 300.0, "incidents", p),
        reopen_window_s=_dur(inc, "reopen_window", 1800.0, "incidents", p),
        ack_timeout_s=_dur(inc, "ack_timeout", 900.0, "incidents", p),
    )
    streams = e.get("streams", ["*"])
    if not isinstance(streams, list) or not streams or not all(isinstance(s, str) for s in streams):
        p.append("engine.streams must be a non-empty list of glob patterns")
        streams = ["*"]
    engine = EngineConfig(
        width_s=_dur(e, "window", 60.0, "engine", p),
        allowed_lateness_s=_dur(e, "allowed_lateness", 30.0, "engine", p, allow_zero=True),
        request_timeout_s=_dur(e, "request_timeout", 300.0, "engine", p),
        dedup_retention_s=_dur(e, "dedup_retention", 600.0, "engine", p),
        max_future_s=_dur(e, "max_future", 120.0, "engine", p),
        max_streams=_int(e, "max_streams", 10_000, "engine", p, lo=1),
        max_inflight_per_stream=_int(e, "max_inflight_per_stream", 100_000, "engine", p, lo=1),
        max_inflight_total=_int(e, "max_inflight_total", 500_000, "engine", p, lo=1),
        max_dedup_total=_int(e, "max_dedup_total", 1_000_000, "engine", p, lo=1),
        stream_patterns=tuple(streams),
        stream_idle_ttl_s=_dur(e, "stream_idle_ttl", 86_400.0, "engine", p),
        sketch_eps=_num(e, "sketch_eps", 0.01, "engine", p),
        t0=_num(e, "t0", 0.0, "engine", p),
        budget_bucket_s=_dur(e, "budget_bucket", 3600.0, "engine", p),
        alerts=thresholds, policy=policy, incidents=ipol, revision=str(revision),
        incidents_from_notifications=source != "alertmanager",
    )  # fmt: skip
    p.extend(engine.problems())

    slo_file = _path(base, doc.get("slo_file"))
    slos = None
    if slo_file is not None:
        if not slo_file.exists():
            p.append(f"slo_file {slo_file} does not exist")
        else:
            try:
                slos = load_slo_config(slo_file)
                for s in slos.slos:
                    for r in s.rules:
                        for secs in (r.long_s, r.short_s):
                            n = secs / engine.width_s
                            if abs(n - round(n)) > 1e-9:
                                p.append(f"slo {s.name}: burn window {secs:g}s is not a whole "
                                         f"number of {engine.width_s:g}s windows")  # fmt: skip
            except SLOConfigError as err:
                p.extend(f"slo_file: {x}" for x in err.problems)
    actions_file = _path(base, doc.get("actions_file"))
    if actions_file is not None and not actions_file.exists():
        p.append(f"actions_file {actions_file} does not exist")
    elif actions_file is not None:
        import yaml

        from sit.ops.actions import load_action_specs

        try:
            load_action_specs(yaml.safe_load(actions_file.read_text()))
        except (ValueError, yaml.YAMLError) as err:
            p.append(f"actions_file: {err}")
    dets = []
    raw_dets = doc.get("detectors", []) or []
    if not isinstance(raw_dets, list):
        p.append("detectors must be a list")
        raw_dets = []
    for i, d in enumerate(raw_dets):
        if not isinstance(d, Mapping) or not isinstance(d.get("bundle"), str):
            p.append(f"detectors[{i}] needs 'bundle' (a path) and 'streams'")
            continue
        path = _path(base, d["bundle"])
        assert path is not None
        if not path.exists():
            p.append(f"detectors[{i}].bundle {path} does not exist")
        dets.append(DetectorRef(tuple(d.get("streams", ["*"])), path))

    fsync = sto.get("fsync", "interval")
    if fsync not in ("always", "interval", "never"):
        p.append("storage.fsync must be always, interval or never")
    ack = srv.get("ack", "durable")
    if ack not in ("durable", "queued"):
        p.append("server.ack must be 'durable' or 'queued'")
    listen = str(srv.get("listen", "0.0.0.0:8080"))
    host, _, port_s = listen.rpartition(":")
    if not host or not port_s.isdigit() or not 0 <= int(port_s) < 65536:
        p.append("server.listen must be host:port")
        host, port_s = "0.0.0.0", "8080"  # nosec B104
    shard_index = _int(sh, "index", 0, "shard", p)
    shard_count = _int(sh, "count", 1, "shard", p, lo=1)
    if shard_index >= shard_count:
        p.append("shard.index must be smaller than shard.count")
    am_url = am.get("url")
    if am_url is not None and not str(am_url).startswith(("http://", "https://")):
        p.append("alertmanager.url must be an http(s) URL")
    if source == "alertmanager" and am_url is None:
        p.append("incidents.source 'alertmanager' needs alertmanager.url")
    storage_dir = _path(base, sto.get("dir", "state"))
    assert storage_dir is not None
    if p:
        raise ServiceConfigError(p)
    return ServiceConfig(
        revision=str(revision), engine=engine, slos=slos, slo_file=slo_file,
        actions_file=actions_file, detectors=tuple(dets), storage_dir=storage_dir,
        fsync=str(fsync), fsync_interval_ms=_dur(sto, "fsync_interval", 0.2, "storage", p) * 1000,
        checkpoint_interval_s=_dur(sto, "checkpoint_interval", 60.0, "storage", p),
        keep_checkpoints=_int(sto, "keep_checkpoints", 3, "storage", p, lo=1),
        outputs_max_bytes=_int(sto, "outputs_max_bytes", 32 << 20, "storage", p),
        outputs_keep=_int(sto, "outputs_keep", 3, "storage", p),
        listen_host=host, listen_port=int(port_s),
        max_body_bytes=_int(srv, "max_body_bytes", 4 << 20, "server", p, lo=1024),
        webhook_max_bytes=_int(srv, "webhook_max_bytes", 1 << 20, "server", p, lo=1024),
        queue_events=_int(srv, "queue_events", 200_000, "server", p, lo=1),
        max_records_per_batch=_int(srv, "max_records_per_batch", 10_000, "server", p, lo=1),
        queue_batches=_int(srv, "queue_batches", 256, "server", p, lo=1),
        tick_s=_dur(srv, "tick", 1.0, "server", p), ack=str(ack),
        drain_timeout_s=_dur(srv, "drain_timeout", 20.0, "server", p),
        startup_grace_s=_dur(srv, "startup_grace", 60.0, "server", p, allow_zero=True),
        incident_source=str(source),
        ingest_token_file=_path(base, auth.get("ingest_token_file")),
        operator_token_file=_path(base, auth.get("operator_token_file")),
        webhook_token_file=_path(base, auth.get("webhook_token_file")),
        checkpoint_key_file=_path(base, auth.get("checkpoint_key_file")),
        allow_unauthenticated=bool(auth.get("allow_unauthenticated", False)),
        alertmanager_url=str(am_url) if am_url else None,
        alertmanager_push_s=_dur(am, "push_interval", 15.0, "alertmanager", p),
        shard_index=shard_index, shard_count=shard_count,
        kill_switch_file=_path(base, doc.get("kill_switch_file")),
        outputs_file=_path(base, doc.get("outputs_file")),
        metrics_max_streams=_int(met, "max_streams", 500, "metrics", p, lo=1),
        metrics_priority_streams=tuple(pri),
    )  # fmt: skip


def load_service_config(path: str | Path) -> ServiceConfig:
    import yaml

    path = Path(path)
    try:
        doc = yaml.safe_load(path.read_text())
    except (OSError, yaml.YAMLError) as e:
        raise ServiceConfigError([f"cannot read {path}: {e}"]) from e
    try:
        return parse_service_config(doc, base=path.parent)
    except EngineError as e:
        raise ServiceConfigError([str(e)]) from e
