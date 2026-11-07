"""The monitoring service: HTTP ingestion, the engine loop, checkpoints, metrics and operations.

    sit serve --config deploy/config/sit.yaml

Data flow (``docs/platform/ARCHITECTURE.md``)::

    producers --POST /v1/events--> bounded queue --> [journal append] --> engine.ingest
    ticker (every server.tick) ------> queue ------> [journal append] --> engine.advance
    engine outputs --> metrics, outputs file, Alertmanager push, incidents --> action controller

Everything that changes the engine passes through **one queue and one consumer task**, in the
order it was journaled, which is what makes recovery and replay exact. A full queue answers
``429 Too Many Requests`` with ``Retry-After`` (backpressure: producers buffer and retry; the
gateway drops telemetry rather than slowing user requests). With ``server.ack: durable`` (the
default) a batch is acknowledged only after its journal record is written.

Endpoints: ``POST /v1/events`` (ingest token), ``POST /v1/alertmanager`` (webhook, ingest token),
``GET /metrics`` (Prometheus), ``GET /healthz`` (liveness: the loop is alive), ``GET /readyz``
(readiness: recovered, queue below 90%, not draining), ``GET /v1/status``, ``GET /v1/streams``,
``GET /v1/incidents``, ``GET /v1/incidents/{id}`` (these four need the operator token when one
is configured: incident timelines carry operator notes), and with the operator token
``POST /v1/incidents/{id}/{ack|note|resolve|classify}``, ``POST /v1/actions/kill-switch``,
``POST /v1/actions/approve``, ``POST /v1/config/reload``, ``GET /v1/audit``.

Shutdown on SIGTERM: readiness turns false, ingestion answers 503, the queue drains (at most
``server.drain_timeout``), a final checkpoint is written, the journal and audit log are closed.
SIGHUP reloads the configuration (validated first; an invalid file changes nothing).
"""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import json
import logging
import math
import os
import shutil
import signal
import tempfile
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from aiohttp import ClientSession, ClientTimeout, web
from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, generate_latest
from prometheus_client.core import CounterMetricFamily, GaugeMetricFamily
from prometheus_client.registry import Collector

from sit.ops.actions import (
    ACTION_FAILURE_RESULTS,
    ActionController,
    ActionSpec,
    AuditLog,
    Executor,
    HttpJsonExecutor,
    KillSwitch,
    KubernetesScaleExecutor,
    MemoryExecutor,
    load_action_specs,
)
from sit.ops.alerting import AlertTransition, Notification
from sit.ops.config import ServiceConfig, ServiceConfigError, load_service_config
from sit.ops.engine import STATUSES, Engine, LabelRecord, WindowRecord
from sit.ops.events import EventError, parse_record
from sit.ops.journal import Journal, JournalRecord
from sit.ops.replay import (
    RecordError,
    apply_record,
    check_record,
    notification_from_alertmanager,
)
from sit.ops.runtime import GCTimer, LoopLagProbe
from sit.ops.sharding import shard_of
from sit.ops.state import recover, save_state

__all__ = ["MonitorService", "main"]

log = logging.getLogger("sit.ops.service")


class _JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        d = {"ts": round(record.created, 3), "level": record.levelname, "logger": record.name,
             "msg": record.getMessage()}  # fmt: skip
        extra = getattr(record, "fields", None)
        if isinstance(extra, Mapping):
            d.update(extra)
        if record.exc_info:
            d["exc"] = self.formatException(record.exc_info)
        return json.dumps(d, default=str)


def setup_logging(level: str = "INFO") -> None:
    h = logging.StreamHandler()
    h.setFormatter(_JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [h]
    root.setLevel(level)


def _read_secret(path: Path | None) -> bytes | None:
    if path is None:
        return None
    data = path.read_bytes().strip()
    if len(data) < 16:
        raise ServiceConfigError([f"secret {path} must hold at least 16 bytes"])
    return data


def load_detectors(cfg: ServiceConfig) -> dict[str, Any]:
    """Pattern -> fitted detector for every configured bundle."""
    return detector_sources(cfg)[0]


def detector_sources(cfg: ServiceConfig) -> tuple[dict[str, Any], dict[str, str]]:
    """Pattern -> fitted detector, and pattern -> the bundle it came from (``name@sha256``,
    which tells a restarted or reloaded engine whether a stream's detector changed)."""
    import hashlib

    from sit.detector import Detector
    from sit.io import load_bundle

    dets: dict[str, Any] = {}
    srcs: dict[str, str] = {}
    for ref in cfg.detectors:
        model, calib, n_min = load_bundle(str(ref.bundle))
        det = Detector(model, calib, slo=model.features.slo, n_min=n_min, horizon=model.horizon)
        digest = hashlib.sha256(Path(ref.bundle).read_bytes()).hexdigest()[:16]
        for pattern in ref.streams:
            dets[pattern] = det
            srcs[pattern] = f"{Path(ref.bundle).name}@{digest}"
    return dets, srcs


def build_executors(specs: list[ActionSpec]) -> dict[str, Executor]:
    ex: dict[str, Executor] = {}
    for s in specs:
        if s.kind == "k8s_scale":
            ex[s.name] = KubernetesScaleExecutor(str(s.target["namespace"]),
                                                 str(s.target["deployment"]))  # fmt: skip
        elif s.kind == "http_json":
            ex[s.name] = HttpJsonExecutor(str(s.target["url"]), s.target.get("token_file"))
        else:
            ex[s.name] = MemoryExecutor(s.target.get("initial", 1))
    return ex


class RotatingOutputs:
    """The window-outputs file (JSON lines), rotated by size: ``windows.ndjson`` becomes
    ``windows.ndjson.1`` and so on up to ``.<keep>``; the oldest is deleted. Read them oldest
    first (``windows.ndjson.<keep>`` ... ``.1``, then the current file) for the full record."""

    def __init__(self, path: Path, max_bytes: int, keep: int) -> None:
        self.path, self.max_bytes, self.keep = path, max_bytes, keep
        path.parent.mkdir(parents=True, exist_ok=True)
        self._f = open(path, "a")  # noqa: SIM115 - closed by close()
        self.size = self._f.tell()
        self.rotations = 0
        self.on_rotate: Any = None

    def write(self, line: str) -> None:
        # the lines are ASCII (json.dumps escapes the rest), so characters are bytes
        if self.max_bytes and self.size and self.size + len(line) > self.max_bytes:
            self._rotate()
            if self.on_rotate is not None:
                self.on_rotate()
        self._f.write(line)
        self.size += len(line)

    def _rotate(self) -> None:
        self._f.close()
        name = self.path.name
        if self.keep > 0:
            for i in range(self.keep, 0, -1):
                src = self.path if i == 1 else self.path.with_name(f"{name}.{i - 1}")
                if src.exists():
                    os.replace(src, self.path.with_name(f"{name}.{i}"))
        else:
            self.path.unlink(missing_ok=True)
        self._f = open(self.path, "a")  # noqa: SIM115
        self.size = 0
        self.rotations += 1

    def files(self) -> list[Path]:
        """Every outputs file, oldest first."""
        old = [self.path.with_name(f"{self.path.name}.{i}") for i in range(self.keep, 0, -1)]
        return [p for p in [*old, self.path] if p.exists()]

    def flush(self) -> None:
        self._f.flush()

    def close(self) -> None:
        self._f.close()


class _EngineCollector(Collector):
    """Exports the engine's latest per-stream state at scrape time (bounded cardinality)."""

    def __init__(self, svc: MonitorService) -> None:
        self.svc = svc

    def collect(self) -> Any:
        svc = self.svc
        eng = svc.engine
        if eng is None:
            return
        g_lat = GaugeMetricFamily("sit_window_latency_seconds",
                                  "Latency quantile of the last closed window (successful requests)",
                                  labels=["stream", "metric", "quantile"])  # fmt: skip
        g_n = GaugeMetricFamily("sit_window_requests", "Finished requests in the last closed window",
                                labels=["stream", "outcome"])  # fmt: skip
        c_req = CounterMetricFamily("sit_stream_requests", "Finished requests by outcome",
                                    labels=["stream", "outcome"])  # fmt: skip
        c_slo = CounterMetricFamily("sit_slo_events", "Requests classified by an SLO",
                                    labels=["stream", "slo", "result"])  # fmt: skip
        g_burn = GaugeMetricFamily("sit_slo_burn_rate", "Burn rate over a lookback",
                                   labels=["stream", "slo", "window"])  # fmt: skip
        g_budget = GaugeMetricFamily("sit_slo_budget_consumed_ratio",
                                     "Share of the period's error budget consumed",
                                     labels=["stream", "slo"])  # fmt: skip
        g_inf = GaugeMetricFamily("sit_stream_inflight", "Requests in flight at the window end",
                                  labels=["stream"])  # fmt: skip
        g_q = GaugeMetricFamily("sit_stream_queued", "Requests waiting at the window end",
                                labels=["stream"])  # fmt: skip
        g_score = GaugeMetricFamily("sit_detector_score", "SIT detector score of the last window",
                                    labels=["stream"])  # fmt: skip
        g_thr = GaugeMetricFamily("sit_detector_threshold", "SIT detector threshold",
                                  labels=["stream"])  # fmt: skip
        g_alarm = GaugeMetricFamily("sit_detector_alarm", "1 if the last window alarmed",
                                    labels=["stream"])  # fmt: skip
        g_miss = GaugeMetricFamily("sit_window_telemetry_missing",
                                   "Finished requests without complete telemetry (last window)",
                                   labels=["stream", "kind"])  # fmt: skip
        g_good = GaugeMetricFamily("sit_window_goodput_tokens",
                                   "Output tokens of requests meeting every latency SLO (last window)",
                                   labels=["stream"])  # fmt: skip
        for name in svc.exported_streams(svc.last_windows):
            w = svc.last_windows[name]
            for m, (_, q) in w.latency.items():
                for p, v in zip(w.probs, q, strict=True):
                    if math.isfinite(v):
                        g_lat.add_metric([name, m, f"{p:g}"], v)
            for o, c in w.counts.items():
                g_n.add_metric([name, o], c)
            g_inf.add_metric([name], w.inflight)
            g_q.add_metric([name], w.queued)
            g_miss.add_metric([name, "terminal"], w.counts.get("missing", 0))
            g_miss.add_metric([name, "ttft"], w.ttft_missing)
            g_good.add_metric([name], w.goodput_tokens)
            for slo, burns in w.burn.items():
                for win, b in burns.items():
                    if b is not None:
                        g_burn.add_metric([name, slo, win], b)
            for slo, consumed in w.budget_consumed.items():
                if consumed is not None:
                    g_budget.add_metric([name, slo], consumed)
            if w.score is not None:
                if math.isfinite(w.score):
                    g_score.add_metric([name], w.score)
                if w.threshold is not None and math.isfinite(w.threshold):
                    g_thr.add_metric([name], w.threshold)
                g_alarm.add_metric([name], float(bool(w.alarm)))
        exported = set(svc.exported_streams(svc.cum_requests))
        for name in sorted(exported):
            for o, c in svc.cum_requests[name].items():
                c_req.add_metric([name, o], c)
        for (name, slo, res), c in sorted(svc.cum_slo.items()):
            if name in exported:  # bounded like every other per-stream series
                c_slo.add_metric([name, slo, res], c)
        g_alerts = GaugeMetricFamily("sit_alerts_firing", "Firing alerts",
                                     labels=["alertname", "severity", "suppressed"])  # fmt: skip
        agg: dict[tuple[str, str, str], int] = {}
        for a in eng.alerts.firing():
            k = (a.name, a.severity, str(a.suppressed).lower())
            agg[k] = agg.get(k, 0) + 1
        for k, v in sorted(agg.items()):
            g_alerts.add_metric(list(k), v)
        g_inc = GaugeMetricFamily("sit_incidents_open", "Open incidents", labels=["severity"])
        sev: dict[str, int] = {}
        for i in eng.incidents.open_incidents():
            sev[i.severity] = sev.get(i.severity, 0) + 1
        for s, v in sorted(sev.items()):
            g_inc.add_metric([s], v)
        c_refused = CounterMetricFamily(
            "sit_incidents_refused", "Notifications that would have opened an incident beyond the "
            "open-incident limit (review 10, R3)")  # fmt: skip
        c_refused.add_metric([], eng.incidents.counts.get("refused", 0))
        g_streams = GaugeMetricFamily("sit_streams", "Monitored streams")
        g_streams.add_metric([], len(eng.streams))
        g_rec = GaugeMetricFamily("sit_open_request_records", "Request records held in memory")
        g_rec.add_metric([], sum(len(s.records) for s in eng.streams.values()))
        g_dedup = GaugeMetricFamily("sit_dedup_entries", "Request ids kept for deduplication")
        g_dedup.add_metric([], sum(len(s.retired) for s in eng.streams.values()))
        g_wm = GaugeMetricFamily("sit_watermark_seconds", "Engine watermark (event time)")
        if math.isfinite(eng.watermark):
            g_wm.add_metric([], eng.watermark)
        yield from (g_lat, g_n, c_req, c_slo, g_burn, g_budget, g_inf, g_q, g_score, g_thr,
                    g_alarm, g_miss, g_good, g_alerts, g_inc, c_refused, g_streams, g_rec, g_dedup,
                    g_wm)  # fmt: skip


class MonitorService:
    def __init__(self, config_path: str | Path, actions_file: str | Path | None = None) -> None:
        self.config_path = Path(config_path)
        self.actions_override = Path(actions_file) if actions_file else None
        self.cfg = self._load()
        self.engine: Engine | None = None
        self.journal: Journal | None = None
        self.queue: asyncio.Queue[tuple[str, Any, asyncio.Future[Any] | None]] = asyncio.Queue(
            self.cfg.queue_batches
        )
        self.ready = False
        self.draining = False
        self.last_windows: dict[str, WindowRecord] = {}
        self.cum_requests: dict[str, dict[str, int]] = {}
        self.cum_slo: dict[tuple[str, str, str], int] = {}
        self.heartbeat = time.monotonic()
        self.grace_until = 0.0  #: monotonic time until which ticks close no window
        self._next_drift_check = 0.0
        self._queued_events = 0  #: events waiting in the queue
        self._missed_tick: Any = None  #: the newest tick that found the queue full
        self.last_checkpoint_seq = 0
        self.ingest_token = _read_secret(self.cfg.ingest_token_file)
        self.operator_token = _read_secret(self.cfg.operator_token_file)
        self.webhook_token = _read_secret(self.cfg.webhook_token_file)
        self.checkpoint_key = _read_secret(self.cfg.checkpoint_key_file)
        tokens = {"ingest": self.ingest_token, "operator": self.operator_token,
                  "webhook": self.webhook_token}  # fmt: skip
        missing = [n for n, t in tokens.items() if t is None]
        if missing and not self.cfg.allow_unauthenticated:
            raise ServiceConfigError([
                f"no {' or '.join(missing)} token: auth.ingest_token_file, "
                "auth.operator_token_file and auth.webhook_token_file are required unless "
                "auth.allow_unauthenticated is true"])  # fmt: skip
        given = [t for t in tokens.values() if t is not None]
        if len(set(given)) < len(given):
            raise ServiceConfigError(["the ingest, operator and webhook tokens must differ "
                                      "(each is refused on the others' endpoints)"])  # fmt: skip
        if missing:
            log.warning("serving without the %s token%s (auth.allow_unauthenticated): anyone "
                        "who can reach %s:%d can use those endpoints", " and ".join(missing),
                        "s" if len(missing) > 1 else "", self.cfg.listen_host,
                        self.cfg.listen_port)  # fmt: skip
        self._tasks: list[asyncio.Task[Any]] = []
        self._side_tasks: set[asyncio.Task[Any]] = set()
        self._outputs: Any = None
        self._am_session: ClientSession | None = None
        self._resolved_to_push: list[AlertTransition] = []
        self.controller: ActionController | None = None
        self._init_metrics()

    def _load(self) -> ServiceConfig:
        cfg = load_service_config(self.config_path)
        if self.actions_override is not None:
            import dataclasses

            import yaml

            try:
                load_action_specs(yaml.safe_load(self.actions_override.read_text()))
            except (OSError, ValueError, yaml.YAMLError) as e:
                raise ServiceConfigError([f"actions file {self.actions_override}: {e}"]) from e
            cfg = dataclasses.replace(cfg, actions_file=self.actions_override)
        return cfg

    # -- metrics ----------------------------------------------------------------------------------

    def _init_metrics(self) -> None:
        r = self.registry = CollectorRegistry()
        self.m_records = Counter("sit_ingest_records", "Ingested records by status", ["status"],
                                 registry=r)  # fmt: skip
        self.m_batches = Counter("sit_ingest_batches", "Ingest requests by result", ["result"],
                                 registry=r)  # fmt: skip
        self.m_batch_s = Histogram("sit_ingest_batch_seconds", "Ingest request handling time",
                                   registry=r, buckets=(0.0005, 0.001, 0.002, 0.005, 0.01, 0.025,
                                                        0.05, 0.1, 0.25, 0.5, 1, 2.5))  # fmt: skip
        self.m_apply_s = Histogram("sit_engine_apply_seconds", "Engine time per input",
                                   ["kind"], registry=r,
                                   buckets=(1e-5, 5e-5, 1e-4, 5e-4, 1e-3, 5e-3, 0.01, 0.05, 0.1,
                                            0.5, 1, 5))  # fmt: skip
        self.m_queue = Gauge("sit_queue_depth", "Batches waiting for the engine", registry=r)
        self.m_queue_cap = Gauge("sit_queue_capacity", "Queue capacity in batches", registry=r)
        self.m_queue_cap.set(self.cfg.queue_batches)
        self.m_journal_bytes = Gauge("sit_journal_bytes", "Journal size on disk", registry=r)
        self.m_write_failed = Gauge(
            "sit_state_write_failed",
            "1 when the journal or the action audit log refuses appends after a write or fsync "
            "error it could not undo; readiness fails with it",
            ["file"], registry=r,
        )  # fmt: skip
        for f in ("journal", "audit"):
            self.m_write_failed.labels(f)
        self.m_journal_seq = Gauge("sit_journal_last_seq", "Last journal sequence number",
                                   registry=r)  # fmt: skip
        self.m_ckpt_s = Histogram("sit_checkpoint_seconds", "Checkpoint duration", registry=r,
                                  buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30))  # fmt: skip
        self.m_ckpt_ts = Gauge("sit_checkpoint_last_success_timestamp_seconds",
                               "Wall time of the last good checkpoint", registry=r)  # fmt: skip
        self.m_ckpt_fail = Counter("sit_checkpoint_failures", "Failed checkpoints", registry=r)
        self.m_ckpt_bytes = Gauge("sit_checkpoint_bytes", "Size of the last checkpoint",
                                  registry=r)  # fmt: skip
        self.m_recovered = Gauge("sit_recovery_replayed_records",
                                 "Journal records replayed at start-up", registry=r)  # fmt: skip
        self.m_recovery_s = Gauge("sit_recovery_seconds", "Start-up recovery time", registry=r)
        self.m_replay_failed = Gauge("sit_recovery_failed_records",
                                     "Journal records that failed on replay and were skipped",
                                     registry=r)  # fmt: skip
        self.m_refused = Counter("sit_inputs_refused", "Inputs refused before the journal "
                                 "(they would fail to apply)", ["kind"], registry=r)  # fmt: skip
        self.m_reload = Counter("sit_config_reloads", "Configuration reloads", ["result"],
                                registry=r)  # fmt: skip
        self.m_info = Gauge("sit_config_info", "Active configuration revisions",
                            ["revision", "slo_revision"], registry=r)  # fmt: skip
        self.m_lag = Gauge("sit_event_lag_seconds",
                           "Processing clock minus the newest event time seen", registry=r)  # fmt: skip
        self.m_actions = Counter("sit_actions", "Action controller outcomes", ["action", "result"],
                                 registry=r)  # fmt: skip
        self.m_queue_events = Gauge("sit_queue_events", "Lifecycle events waiting in the ingest "
                                    "queue (bounded by server.queue_events)", registry=r)  # fmt: skip
        self.m_drift = Gauge("sit_action_drift", "1 while a verified mitigation's target no longer "
                             "holds the value it set and its incident is still open",
                             ["action"], registry=r)  # fmt: skip
        self.m_kill = Gauge("sit_kill_switch_engaged", "1 when the kill switch is engaged",
                            registry=r)  # fmt: skip
        self.m_am = Counter("sit_alertmanager_pushes", "Alert pushes to Alertmanager", ["result"],
                            registry=r)  # fmt: skip
        self.m_backups = Counter("sit_backups", "State backups served", ["result"], registry=r)
        # Create the label sets the rules read now, at zero: a labelled series that first appears
        # at its first increment shows Prometheus no increase, so ConfigReloadFailed never fired
        # for the first bad reload (drill 12, AUDIT_V3 I50). Action series are created per
        # configured action in _init_controller.
        for status in ("accepted", "wrong_shard", *STATUSES):
            self.m_records.labels(status)
        for result in ("ok", "unauthorized", "unavailable", "bad_json", "too_large", "error",
                       "backpressure"):  # fmt: skip
            self.m_batches.labels(result)
        for result in ("ok", "invalid", "refused"):
            self.m_reload.labels(result)
        for c in (self.m_am, self.m_backups):
            for result in ("ok", "error"):
                c.labels(result)
        self.m_build = Gauge("sit_build_info", "Build information", ["version"], registry=r)
        from sit import __version__

        self.m_build.labels(__version__).set(1)
        self.m_tick_age = Gauge("sit_heartbeat_age_seconds", "Seconds since the engine loop ran",
                                registry=r)  # fmt: skip
        self.m_rotations = Counter("sit_outputs_rotations", "Rotations of the window-outputs file",
                                   registry=r)  # fmt: skip
        self.m_vol_free = Gauge("sit_state_volume_free_bytes",
                                "Free bytes on the state volume (journal, checkpoints, outputs)",
                                registry=r)  # fmt: skip
        self.m_vol_size = Gauge("sit_state_volume_size_bytes", "Size of the state volume",
                                registry=r)  # fmt: skip
        self.m_outputs_bytes = Gauge("sit_outputs_bytes", "Bytes of the window-outputs files "
                                     "(current and rotated)", registry=r)  # fmt: skip
        self.gc_timer = GCTimer(r, "sit")
        self.lag_probe = LoopLagProbe(r, "sit", 0.1, self.gc_timer)
        r.register(_EngineCollector(self))

    # -- start-up ------------------------------------------------------------------------------------

    def _fresh_engine(self) -> Engine:
        dets, srcs = detector_sources(self.cfg)
        eng = Engine(self.cfg.engine, self.cfg.slos, dets)
        eng.set_detectors(dets, srcs)
        return eng

    def recover(self) -> None:
        t0 = time.monotonic()
        d = self.cfg.storage_dir
        self.journal = Journal(d / "journal", fsync=self.cfg.fsync,
                               interval_ms=self.cfg.fsync_interval_ms).open()  # fmt: skip
        rec = recover(d / "checkpoints", self.journal, self._fresh_engine, self._replay_apply,
                      key=self.checkpoint_key,
                      allow_gap=os.environ.get("SIT_ALLOW_JOURNAL_GAP") == "1")  # fmt: skip
        self.engine = rec.engine
        self.last_checkpoint_seq = rec.checkpoint_seq
        self.m_recovered.set(rec.replayed)
        self.m_replay_failed.set(len(rec.failed_records))
        if self.engine.next_k is None:
            # a new state: start the clock from wall time before any event can arrive, so the
            # first event cannot set the window grid (an old or mis-scaled first timestamp used to
            # make every later tick fail: reviews 05 and 06)
            now = self._now()
            seq = self.journal.append("tick", {"now": now, "close": False})
            apply_record(self.engine, JournalRecord(seq, "tick", {"now": now, "close": False}))
        self.grace_until = time.monotonic() + self.cfg.startup_grace_s
        self.m_recovery_s.set(time.monotonic() - t0)
        if (self.engine.cfg != self.cfg.engine
                or (self.engine.slos.digest if self.engine.slos else None)
                != (self.cfg.slos.digest if self.cfg.slos else None)):  # fmt: skip
            changes = self.engine.reconfigure(self.cfg.engine, self.cfg.slos)
            self.journal.append("config", {"revision": self.cfg.revision,
                                           "changes": changes})  # fmt: skip
            log.info("configuration changed since the checkpoint",
                     extra={"fields": {"changes": changes}})  # fmt: skip
        det_changes = self.engine.set_detectors(*detector_sources(self.cfg))
        if det_changes:  # a detector configured since the checkpoint, or one that had failed
            self.journal.append("config", {"revision": self.cfg.revision, "changes": det_changes})
            log.info("detectors installed", extra={"fields": {"changes": det_changes}})
        self.m_info.labels(self.cfg.revision,
                           self.cfg.slos.revision if self.cfg.slos else "").set(1)  # fmt: skip
        log.info("recovered", extra={"fields": {
            "checkpoint": str(rec.checkpoint), "checkpoint_seq": rec.checkpoint_seq,
            "replayed": rec.replayed, "skipped": rec.skipped_checkpoints,
            "torn_bytes": self.journal.repaired_bytes, "seconds": time.monotonic() - t0}})  # fmt: skip
        self._init_controller()
        if self.cfg.outputs_file is not None:
            self._outputs = RotatingOutputs(self.cfg.outputs_file, self.cfg.outputs_max_bytes,
                                            self.cfg.outputs_keep)  # fmt: skip
            self._outputs.on_rotate = self.m_rotations.inc
        self._volume_metrics()
        # a backup interrupted by a crash leaves its temporary archive behind
        shutil.rmtree(d / ".backup-tmp", ignore_errors=True)
        self.ready = True

    def _replay_apply(self, engine: Engine, rec: JournalRecord) -> None:
        outs = apply_record(engine, rec)
        for o in outs:
            self._observe(o, live=False)

    def _init_controller(self) -> None:
        if self.cfg.actions_file is None:
            return
        import yaml

        specs = load_action_specs(yaml.safe_load(self.cfg.actions_file.read_text()))
        audit = AuditLog(self.cfg.storage_dir / "audit" / "actions.jsonl")
        kill = KillSwitch(self.cfg.kill_switch_file,
                          state_path=self.cfg.storage_dir / "actions" / "kill-switch.json")  # fmt: skip
        self.controller = ActionController(specs, build_executors(specs), audit, kill,
                                           report=self._action_report)  # fmt: skip
        for spec in specs:  # the outcomes ActionFailed counts, at zero (I50)
            for result in ACTION_FAILURE_RESULTS:
                self.m_actions.labels(spec.name, result)

    def _action_report(self, incident: str, phase: str, detail: Mapping[str, Any]) -> None:
        self.m_actions.labels(str(detail.get("action", "?")), phase).inc()
        data = {"op": "action_event", "incident": incident, "phase": phase,
                "detail": dict(detail), "t": self._now()}  # fmt: skip
        with contextlib.suppress(asyncio.QueueFull):
            self.queue.put_nowait(("op", data, None))

    # -- the engine loop ---------------------------------------------------------------------------

    @staticmethod
    def _now() -> float:
        return time.time()

    async def _consumer(self) -> None:
        assert self.engine is not None and self.journal is not None
        while True:
            kind, data, fut = await self.queue.get()
            self.heartbeat = time.monotonic()
            parsed = None
            if kind == "events":
                data, parsed = data  # the wire form (journaled) and the events parsed at intake
                self._queued_events -= len(data)
            try:
                if kind == "checkpoint":
                    await self._checkpoint()
                    result: Any = None
                else:
                    result = self._apply_input(kind, data, parsed)
                if fut is not None and not fut.done():
                    fut.set_result(result)
            except Exception as e:
                log.exception("engine input failed", extra={"fields": {"kind": kind}})
                if fut is not None and not fut.done():
                    fut.set_exception(e)
            finally:
                self.queue.task_done()
                self.m_queue.set(self.queue.qsize())
                self.m_queue_events.set(self._queued_events)
            if self._missed_tick is not None:
                # a tick the ticker could not enqueue (the queue was full) is applied right after
                # the current input, so the event-time clock never stops behind a backlog
                # (review 06, R6); applied here, not re-queued: the consumer must never wait
                # for room in its own queue
                tick, self._missed_tick = self._missed_tick, None
                try:
                    self._apply_input("tick", tick)
                except Exception:
                    log.exception("engine input failed", extra={"fields": {"kind": "tick"}})
            # ``Queue.get`` returns at once while items wait, so without this a backlog (a close, a
            # queued checkpoint, many batches) ran as one uninterrupted step and starved the
            # HTTP handlers, the ticker and the probes (review 04, M4 and R5)
            await asyncio.sleep(0)

    def _apply_input(self, kind: str, data: Any, parsed: list[Any] | None = None) -> int:
        """Validate, journal and apply one input (events, a tick or an operation); return its
        journal sequence number. ``parsed``: an events batch's events, parsed at intake from the
        wire form being journaled (they are not parsed again; replay parses the wire form)."""
        assert self.engine is not None and self.journal is not None
        if kind == "tick" and not isinstance(data, Mapping):
            # after a long outage, catch up in steps the engine accepts
            data = self.engine.advance_limit(float(data))
        if parsed is None:
            try:
                # only records that apply cleanly reach the journal, so replay cannot fail on one
                # (reviews 05 and 06); an events batch with ``parsed`` was checked at intake
                check_record(self.engine, kind, data)
            except Exception:
                self.m_refused.labels(kind).inc()
                raise
        seq = self.journal.append(kind, data)
        t0 = time.perf_counter()
        stats: dict[str, int] = {}
        outs = apply_record(self.engine, JournalRecord(seq, kind, data), stats, events=parsed)
        self.m_apply_s.labels(kind).observe(time.perf_counter() - t0)
        for status, n in stats.items():
            if n:
                self.m_records.labels(status).inc(n)
        for o in outs:
            self._observe(o, live=True)
        if outs and self._outputs is not None:
            self._outputs.flush()  # readers (exports, drills) see every closed window
        return seq

    def _prune_streams(self) -> None:
        """Forget the per-stream metrics of streams the engine retired (review 10, R3)."""
        if self.engine is None:
            return
        live = self.engine.streams
        if len(self.last_windows) <= len(live) and len(self.cum_requests) <= len(live):
            return
        for d in (self.last_windows, self.cum_requests):
            for name in [n for n in d if n not in live]:
                del d[name]
        for key in [k for k in self.cum_slo if k[0] not in live]:
            del self.cum_slo[key]

    def exported_streams(self, names: Any) -> list[str]:
        """The streams /metrics exports: the configured priority streams first (an ingest-token
        holder creating streams cannot push them out of the export), then the rest by name, at
        most ``metrics.max_streams``."""
        pri = [n for n in self.cfg.metrics_priority_streams if n in names]
        rest = sorted(set(names) - set(pri))
        return (pri + rest)[: self.cfg.metrics_max_streams]

    def _observe(self, o: Any, live: bool) -> None:
        if isinstance(o, WindowRecord):
            self._prune_streams()
            self.last_windows[o.stream] = o
            cum = self.cum_requests.setdefault(o.stream, dict.fromkeys(o.counts, 0))
            for k, v in o.counts.items():
                cum[k] = cum.get(k, 0) + v
            for slo, (good, bad, missing, _) in o.slo.items():
                for res, v in (("good", good), ("bad", bad), ("missing", missing)):
                    key = (o.stream, slo, res)
                    self.cum_slo[key] = self.cum_slo.get(key, 0) + v
        elif isinstance(o, AlertTransition) and o.to == "resolved":
            self._resolved_to_push.append(o)
        if not live:
            return
        if self._outputs is not None and isinstance(o, (WindowRecord, LabelRecord,
                                                         AlertTransition, Notification)):  # fmt: skip
            d = o.as_dict() if hasattr(o, "as_dict") else dict(o.__dict__)
            self._outputs.write(json.dumps({"type": type(o).__name__, **d}, default=str) + "\n")
        if isinstance(o, Notification) and self.cfg.incident_source == "internal":
            self._schedule_actions(o)

    def _schedule_actions(self, n: Notification) -> None:
        if self.controller is None or n.kind == "resolved" or self.engine is None:
            return
        inc = self.engine.incidents.current(tuple((k, v) for k, v in n.group if k != "severity"))
        if inc is None:
            return
        stream = dict(inc.key).get("stream", "")
        names = [a for a, _ in inc.alerts]
        self._spawn(self.controller.handle(inc.id, stream, inc.severity, names,
                                           incident_uid=f"{inc.id}@{inc.opened_at!r}"))  # fmt: skip

    def _spawn(self, coro: Any) -> None:
        task = asyncio.get_running_loop().create_task(coro)
        self._side_tasks.add(task)
        task.add_done_callback(self._side_tasks.discard)

    async def _ticker(self) -> None:
        while True:
            await asyncio.sleep(self.cfg.tick_s)
            if self.draining:
                continue
            # during the start-up grace the clock moves but no window closes (``startup_grace``)
            tick: Any = self._now()
            if time.monotonic() < self.grace_until:
                tick = {"now": tick, "close": False}
            try:
                self.queue.put_nowait(("tick", tick, None))
            except asyncio.QueueFull:
                self._missed_tick = tick  # the consumer re-queues it after its current input
            self.m_tick_age.set(time.monotonic() - self.heartbeat)
            if self.engine is not None:
                newest = max((s.last_event_t for s in self.engine.streams.values()),
                             default=-math.inf)  # fmt: skip
                if math.isfinite(newest):
                    self.m_lag.set(self._now() - newest)
            if self.controller is not None:
                self.m_kill.set(float(self.controller.kill.engaged()[0]))
                if self.engine is not None and time.monotonic() >= self._next_drift_check:
                    self._next_drift_check = time.monotonic() + 30.0
                    task = asyncio.get_running_loop().create_task(self._check_drift())
                    self._side_tasks.add(task)
                    task.add_done_callback(self._side_tasks.discard)

    async def _check_drift(self) -> None:
        assert self.controller is not None and self.engine is not None
        open_ids = [i.id for i in self.engine.incidents.open_incidents()]
        try:
            drift = await self.controller.check_drift(open_ids)
        except Exception:
            log.exception("drift check failed")
            return
        for action in self.controller.specs:
            self.m_drift.labels(action).set(1.0 if action in drift else 0.0)

    async def _checkpointer(self) -> None:
        while True:
            await asyncio.sleep(self.cfg.checkpoint_interval_s)
            fut: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
            await self.queue.put(("checkpoint", None, fut))
            with contextlib.suppress(Exception):
                await fut

    async def _checkpoint(self) -> None:
        assert self.engine is not None and self.journal is not None
        t0 = time.perf_counter()
        seq = self.journal.last_seq
        self.journal.sync()
        try:
            # pickling happens here, in the loop, so the state is consistent with ``seq``
            path = save_state(self.engine, self.cfg.storage_dir / "checkpoints", seq,
                              key=self.checkpoint_key, keep=self.cfg.keep_checkpoints)  # fmt: skip
        except Exception:
            self.m_ckpt_fail.inc()
            log.exception("checkpoint failed; the previous one is kept")
            return
        self.m_ckpt_s.observe(time.perf_counter() - t0)
        self.m_ckpt_ts.set(time.time())
        self.m_ckpt_bytes.set(path.stat().st_size)
        self.last_checkpoint_seq = seq
        from sit.ops.state import list_checkpoints, read_header

        oldest = list_checkpoints(self.cfg.storage_dir / "checkpoints")[0]
        removed = self.journal.compact(int(read_header(oldest)["seq"]))
        self.m_journal_bytes.set(self.journal.size_bytes())
        self.m_journal_seq.set(seq)
        self._volume_metrics()
        log.info("checkpoint", extra={"fields": {"seq": seq, "path": path.name,
                                                 "seconds": time.perf_counter() - t0,
                                                 "segments_removed": removed}})  # fmt: skip

    def _volume_metrics(self) -> None:
        """Free space on the state volume and the outputs' size (review 02, R5: the volume holds
        the journal, the checkpoints and the outputs; StateVolumeFillingUp projects it)."""
        with contextlib.suppress(OSError):
            st = os.statvfs(self.cfg.storage_dir)
            self.m_vol_free.set(st.f_bavail * st.f_frsize)
            self.m_vol_size.set(st.f_blocks * st.f_frsize)
        if isinstance(self._outputs, RotatingOutputs):
            total = 0
            for f in self._outputs.files():
                with contextlib.suppress(OSError):
                    total += f.stat().st_size
            self.m_outputs_bytes.set(total)

    async def _alert_pusher(self) -> None:
        if not self.cfg.alertmanager_url:
            return
        self._am_session = ClientSession(timeout=ClientTimeout(total=5))
        url = self.cfg.alertmanager_url.rstrip("/") + "/api/v2/alerts"
        while True:
            await asyncio.sleep(self.cfg.alertmanager_push_s)
            if self.engine is None:
                continue
            now = self._now()
            iso = _iso
            ends = iso(now + 4 * self.cfg.alertmanager_push_s)
            body = []
            for a in self.engine.alerts.firing():
                body.append({"labels": {"alertname": a.name, "severity": a.severity,
                                        "source": "sit-engine", **dict(a.labels)},
                             "annotations": {"summary": a.summary,
                                             "value": "" if a.value is None else f"{a.value:.6g}"},
                             "startsAt": iso(a.firing_since or now), "endsAt": ends})  # fmt: skip
            resolved, self._resolved_to_push = self._resolved_to_push, []
            for tr in resolved:
                body.append({"labels": {"alertname": tr.name, "severity": tr.severity,
                                        "source": "sit-engine", **dict(tr.labels)},
                             "endsAt": iso(now)})  # fmt: skip
            if not body:
                continue
            try:
                async with self._am_session.post(url, json=body) as r:
                    self.m_am.labels("ok" if r.status == 200 else f"http_{r.status}").inc()
            except Exception as e:
                self.m_am.labels("error").inc()
                log.warning("alertmanager push failed: %s", e)

    # -- HTTP --------------------------------------------------------------------------------------

    def _authorized(self, request: web.Request, token: bytes | None) -> bool:
        if token is None:
            return True
        got = request.headers.get("Authorization", "")
        if not got.startswith("Bearer "):
            return False
        return hmac.compare_digest(got[7:].strip().encode(), token)

    def _deny(self) -> web.Response:
        return web.json_response({"error": "unauthorized"}, status=401)

    async def h_events(self, request: web.Request) -> web.Response:
        t0 = time.perf_counter()
        if not self._authorized(request, self.ingest_token):
            self.m_batches.labels("unauthorized").inc()
            return self._deny()
        if self.draining or not self.ready:
            self.m_batches.labels("unavailable").inc()
            return web.json_response({"error": "not ready"}, status=503,
                                     headers={"Retry-After": "2"})  # fmt: skip
        if self.queue.full() or self._queued_events >= self.cfg.queue_events:
            # refused before the body is read or parsed: an overloaded monitor spends nothing on
            # records it cannot queue (review 04, R5 and V6)
            return self._backpressure()
        try:
            text = await request.text()
            if request.content_type == "application/x-ndjson":
                objs = [json.loads(line) for line in text.splitlines() if line.strip()]
            else:
                parsed = json.loads(text)
                objs = parsed if isinstance(parsed, list) else [parsed]
        except (json.JSONDecodeError, UnicodeDecodeError) as e:
            self.m_batches.labels("bad_json").inc()
            return web.json_response({"error": f"invalid JSON: {e}"}, status=400)
        if len(objs) > self.cfg.max_records_per_batch:
            self.m_batches.labels("too_large").inc()
            return web.json_response(
                {"error": f"at most {self.cfg.max_records_per_batch} records per batch"},
                status=413)  # fmt: skip
        if self._queued_events + len(objs) > self.cfg.queue_events:
            return self._backpressure()  # every record is at least one event: checked unparsed
        accepted: list[Any] = []
        parsed_events: list[Any] = []
        errors: list[dict[str, Any]] = []
        wrong_shard = 0
        for i, obj in enumerate(objs):
            try:
                evs = parse_record(obj)
            except EventError as e:
                errors.append({"index": i, "code": e.code, "detail": e.detail})
                self.m_records.labels(f"invalid_{e.code}").inc()
                continue
            if self.cfg.shard_count > 1 and shard_of(evs[0].stream,
                                                     self.cfg.shard_count) != self.cfg.shard_index:  # fmt: skip
                wrong_shard += 1
                self.m_records.labels("wrong_shard").inc()
                continue
            accepted.extend(ev.to_wire() for ev in evs)
            parsed_events.extend(evs)
        if accepted:
            fut: asyncio.Future[Any] | None = None
            if self.cfg.ack == "durable":
                fut = asyncio.get_running_loop().create_future()
            if self._queued_events + len(accepted) > self.cfg.queue_events:
                return self._backpressure()  # bounded in events, not only batches (review 06, R6)
            try:
                self.queue.put_nowait(("events", (accepted, parsed_events), fut))
            except asyncio.QueueFull:
                return self._backpressure()
            self._queued_events += len(accepted)
            self.m_queue.set(self.queue.qsize())
            if fut is not None:
                try:
                    await fut
                except Exception as e:
                    self.m_batches.labels("error").inc()
                    return web.json_response({"error": str(e)}, status=500)
        self.m_batches.labels("ok").inc()
        self.m_records.labels("accepted").inc(len(accepted))
        self.m_batch_s.observe(time.perf_counter() - t0)
        return web.json_response({"accepted": len(accepted), "rejected": len(errors),
                                  "wrong_shard": wrong_shard, "errors": errors[:50]},
                                 status=202 if self.cfg.ack == "queued" else 200)  # fmt: skip

    def _backpressure(self) -> web.Response:
        self.m_batches.labels("backpressure").inc()
        return web.json_response({"error": "queue full, retry later"}, status=429,
                                 headers={"Retry-After": "1"})  # fmt: skip

    async def h_alertmanager(self, request: web.Request) -> web.Response:
        if not self._authorized(request, self.webhook_token):
            return self._deny()
        limit = self.cfg.webhook_max_bytes
        if request.content_length is not None and request.content_length > limit:
            return web.json_response({"error": f"webhook body over {limit} bytes"}, status=413)
        body = await request.read()  # a chunked body: read within client_max_size, then checked
        if len(body) > limit:
            return web.json_response({"error": f"webhook body over {limit} bytes"}, status=413)
        try:
            payload = json.loads(body)
        except (json.JSONDecodeError, UnicodeDecodeError):
            return web.json_response({"error": "invalid JSON"}, status=400)
        if not isinstance(payload, dict):
            return web.json_response({"error": "expected an object"}, status=400)
        try:
            notification_from_alertmanager(payload, self._now())  # refuse it here, not on replay
        except (RecordError, TypeError, ValueError, AttributeError) as e:
            self.m_refused.labels("am").inc()
            return web.json_response({"error": str(e)}, status=400)
        fut: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        try:
            self.queue.put_nowait(("am", {"payload": payload, "t": self._now()}, fut))
        except asyncio.QueueFull:
            return web.json_response({"error": "queue full"}, status=429)
        try:
            await fut
        except Exception as e:
            return web.json_response({"error": str(e)}, status=400)
        if self.cfg.incident_source == "alertmanager" and payload.get("status") == "firing":
            await self._actions_from_am(payload)
        return web.json_response({"ok": True})

    async def _actions_from_am(self, payload: Mapping[str, Any]) -> None:
        if self.controller is None or self.engine is None:
            return
        group = {k: v for k, v in (payload.get("groupLabels") or {}).items() if k != "severity"}
        inc = self.engine.incidents.current(tuple(sorted(group.items())))
        if inc is not None:
            names = [a for a, _ in inc.alerts]
            self._spawn(self.controller.handle(inc.id, dict(inc.key).get("stream", ""),
                                               inc.severity, names,
                                               incident_uid=f"{inc.id}@{inc.opened_at!r}"))  # fmt: skip

    def write_failures(self) -> dict[str, str]:
        """Which state files refuse appends, and why (final review 05, round 2)."""
        out: dict[str, str] = {}
        if self.journal is not None and self.journal.failed:
            out["journal"] = self.journal.failed
        audit = getattr(self.controller, "audit", None)
        if audit is not None and getattr(audit, "failed", None):
            out["audit"] = audit.failed
        return out

    async def h_metrics(self, request: web.Request) -> web.Response:
        if self.journal is not None:
            self.m_journal_bytes.set(self.journal.size_bytes())
        failed = self.write_failures()
        for f in ("journal", "audit"):
            self.m_write_failed.labels(f).set(1 if f in failed else 0)
        return web.Response(body=generate_latest(self.registry),
                            headers={"Content-Type": "text/plain; version=0.0.4; charset=utf-8"})  # fmt: skip

    async def h_healthz(self, request: web.Request) -> web.Response:
        age = time.monotonic() - self.heartbeat
        ok = age < max(10.0, 5 * self.cfg.tick_s)
        return web.json_response({"ok": ok, "heartbeat_age_s": round(age, 3)},
                                 status=200 if ok else 503)  # fmt: skip

    async def h_readyz(self, request: web.Request) -> web.Response:
        full = self.queue.qsize() >= 0.9 * self.cfg.queue_batches
        failed = self.write_failures()  # it would refuse every input: senders should keep them
        ok = self.ready and not self.draining and not full and not failed
        return web.json_response({"ready": ok, "recovered": self.ready, "draining": self.draining,
                                  "queue": self.queue.qsize(), "write_failed": failed},
                                 status=200 if ok else 503)  # fmt: skip

    async def h_status(self, request: web.Request) -> web.Response:
        if not self._authorized(request, self.operator_token):
            return self._deny()
        assert self.engine is not None
        st = self.engine.stats()
        st["config_revision"] = self.cfg.revision
        st["slo_revision"] = self.cfg.slos.revision if self.cfg.slos else None
        st["journal_last_seq"] = self.journal.last_seq if self.journal else None
        st["last_checkpoint_seq"] = self.last_checkpoint_seq
        st["alerts"] = [a.as_dict() for a in self.engine.alerts.firing()]
        st["actions"] = self.controller.status() if self.controller else None
        return web.json_response(st, dumps=lambda o: json.dumps(o, default=str))

    async def h_streams(self, request: web.Request) -> web.Response:
        if not self._authorized(request, self.operator_token):
            return self._deny()
        out = {name: w.as_dict() for name, w in sorted(self.last_windows.items())}
        return web.json_response(out, dumps=lambda o: json.dumps(o, default=str))

    async def h_incidents(self, request: web.Request) -> web.Response:
        if not self._authorized(request, self.operator_token):
            return self._deny()
        assert self.engine is not None
        return web.json_response([i.summary() for i in self.engine.incidents.incidents.values()],
                                 dumps=lambda o: json.dumps(o, default=str))  # fmt: skip

    async def h_incident(self, request: web.Request) -> web.Response:
        if not self._authorized(request, self.operator_token):
            return self._deny()
        assert self.engine is not None
        inc = self.engine.incidents.incidents.get(request.match_info["id"])
        if inc is None:
            return web.json_response({"error": "not found"}, status=404)
        return web.json_response(inc.full(), dumps=lambda o: json.dumps(o, default=str))

    async def h_incident_op(self, request: web.Request) -> web.Response:
        if not self._authorized(request, self.operator_token) or self.operator_token is None:
            return self._deny()
        op = request.match_info["op"]
        if op not in ("ack", "note", "resolve", "classify"):
            return web.json_response({"error": "unknown operation"}, status=404)
        body = await request.json() if request.can_read_body else {}
        data = {"op": op, "incident": request.match_info["id"], "t": self._now(),
                "actor": str(body.get("actor", "operator"))[:64]}  # fmt: skip
        if op == "note":
            data["text"] = str(body.get("text", ""))
        if op == "resolve":
            data["reason"] = str(body.get("reason", ""))
        if op == "classify":
            data["classification"] = str(body.get("classification", ""))
        fut: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        await self.queue.put(("op", data, fut))
        try:
            await fut
        except Exception as e:
            return web.json_response({"error": str(e)}, status=400)
        return web.json_response({"ok": True})

    async def h_kill(self, request: web.Request) -> web.Response:
        if not self._authorized(request, self.operator_token) or self.operator_token is None:
            return self._deny()
        if self.controller is None:
            return web.json_response({"error": "no action controller configured"}, status=404)
        body = await request.json()
        engage = bool(body.get("engaged", True))
        reason = str(body.get("reason", ""))[:200]
        try:
            self.controller.kill.set_api(engage, reason)  # saved: survives a restart
        except OSError as e:
            return web.json_response({"error": f"kill switch not saved: {e}",
                                      **self.controller.status()}, status=500)  # fmt: skip
        self.controller.audit.append({"event": "kill_switch", "engaged": engage, "reason": reason,
                                      "actor": str(body.get("actor", "operator"))[:64]})  # fmt: skip
        return web.json_response(self.controller.status())

    async def h_approve(self, request: web.Request) -> web.Response:
        if not self._authorized(request, self.operator_token) or self.operator_token is None:
            return self._deny()
        if self.controller is None:
            return web.json_response({"error": "no action controller configured"}, status=404)
        body = await request.json()
        ok, why = self.controller.approve(str(body["key"]), str(body.get("actor", "operator"))[:64])
        if not ok:
            return web.json_response({"error": why}, status=409)
        return web.json_response({"ok": True})

    async def h_audit(self, request: web.Request) -> web.Response:
        if not self._authorized(request, self.operator_token):
            return self._deny()
        if self.controller is None:
            return web.json_response([])
        n = min(int(request.query.get("n", "100")), 1000)
        return web.json_response(self.controller.audit.records()[-n:])

    async def h_backup(self, request: web.Request) -> web.StreamResponse:
        """A consistent backup of the state (``sit/ops/backup.py``): a fresh checkpoint, then a
        snapshot of the files taken in the event loop (nothing changes under it), archived in a
        worker thread into a temporary file on the state volume and streamed to the client. The
        loop never holds the state's files in memory or compresses them (review 02, defect 3)."""
        if not self._authorized(request, self.operator_token) or self.operator_token is None:
            return self._deny()
        from sit.ops.backup import BackupError, snapshot, write_archive

        fut: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        await self.queue.put(("checkpoint", None, fut))
        await fut
        assert self.journal is not None
        tmpdir = self.cfg.storage_dir / ".backup-tmp"
        tmp: Path | None = None
        try:
            # no await between reading last_seq and opening the files: a consistent snapshot
            snap = snapshot(self.cfg.storage_dir, request.query.get("outputs") == "1",
                            self.cfg.outputs_file)  # fmt: skip
            meta = {"config_revision": self.cfg.revision,
                    "slo_revision": self.cfg.slos.revision if self.cfg.slos else None,
                    "journal_last_seq": self.journal.last_seq}  # fmt: skip
            try:
                tmpdir.mkdir(parents=True, exist_ok=True)
                fd, name = tempfile.mkstemp(dir=tmpdir, suffix=".tar.gz")
                tmp = Path(name)
                with os.fdopen(fd, "wb") as out:
                    await asyncio.to_thread(write_archive, snap, out, meta)
            finally:
                snap.close()
            size = tmp.stat().st_size
        except (BackupError, OSError) as e:
            if tmp is not None:
                with contextlib.suppress(OSError):
                    tmp.unlink()
            self.m_backups.labels("error").inc()
            log.error("backup failed", extra={"fields": {"error": str(e)}})
            return web.json_response({"error": str(e)}, status=500)
        try:
            resp = web.StreamResponse(headers={
                "Content-Type": "application/gzip",
                "Content-Disposition": 'attachment; filename="sit-backup.tar.gz"'})  # fmt: skip
            resp.content_length = size
            await resp.prepare(request)
            with open(tmp, "rb") as f:
                while chunk := f.read(1 << 20):
                    await resp.write(chunk)
            await resp.write_eof()
        finally:
            with contextlib.suppress(OSError):
                tmp.unlink()
        self.m_backups.labels("ok").inc()
        log.info("backup served", extra={"fields": {"bytes": size}})
        return resp

    async def h_reload(self, request: web.Request) -> web.Response:
        if not self._authorized(request, self.operator_token) or self.operator_token is None:
            return self._deny()
        ok, detail = await self.reload()
        return web.json_response(detail, status=200 if ok else 422)

    async def reload(self) -> tuple[bool, dict[str, Any]]:
        """Reload the service configuration, the SLOs and the action policy. Everything is
        validated first; nothing changes unless all of it is valid."""
        try:
            new = self._load()
            specs = None
            if new.actions_file is not None:
                import yaml

                try:
                    specs = load_action_specs(yaml.safe_load(new.actions_file.read_text()))
                except (OSError, ValueError, yaml.YAMLError) as e:
                    raise ServiceConfigError([f"actions file {new.actions_file}: {e}"]) from e
        except ServiceConfigError as e:
            self.m_reload.labels("invalid").inc()
            log.error("configuration reload refused", extra={"fields": {"problems": e.problems}})
            return False, {"error": "invalid configuration", "problems": e.problems}
        assert self.engine is not None and self.journal is not None
        try:
            dets = detector_sources(new)
        except Exception as e:  # an unreadable or invalid bundle refuses the whole reload
            self.m_reload.labels("invalid").inc()
            return False, {"error": "invalid detector bundle", "problems": [str(e)]}
        try:
            changes = self.engine.reconfigure(new.engine, new.slos)
        except Exception as e:
            self.m_reload.labels("refused").inc()
            return False, {"error": str(e)}
        changes += self.engine.set_detectors(*dets)
        if specs is not None:
            if self.controller is None:
                self.cfg = new
                self._init_controller()
                changes.append("action policy loaded")
            else:
                changes += [f"actions: {c}" for c in
                            await self.controller.update_policy(specs, build_executors(specs))]  # fmt: skip
                for spec in specs:  # a new action's failure series exist from now on (I50)
                    for result in ACTION_FAILURE_RESULTS:
                        self.m_actions.labels(spec.name, result)
        elif self.controller is not None:
            changes.append("actions_file removed: the running action policy stays until restart")
        self.journal.append("config", {"revision": new.revision, "changes": changes})
        self.cfg = new
        self.m_info.clear()
        self.m_info.labels(new.revision, new.slos.revision if new.slos else "").set(1)
        self.m_reload.labels("ok").inc()
        log.info("configuration reloaded", extra={"fields": {"changes": changes}})
        return True, {"ok": True, "changes": changes}

    def app(self) -> web.Application:
        a = web.Application(client_max_size=self.cfg.max_body_bytes)
        a.add_routes([
            web.post("/v1/events", self.h_events),
            web.post("/v1/alertmanager", self.h_alertmanager),
            web.get("/metrics", self.h_metrics),
            web.get("/healthz", self.h_healthz),
            web.get("/readyz", self.h_readyz),
            web.get("/v1/status", self.h_status),
            web.get("/v1/streams", self.h_streams),
            web.get("/v1/incidents", self.h_incidents),
            web.get("/v1/incidents/{id}", self.h_incident),
            web.post("/v1/incidents/{id}/{op}", self.h_incident_op),
            web.post("/v1/actions/kill-switch", self.h_kill),
            web.post("/v1/actions/approve", self.h_approve),
            web.get("/v1/audit", self.h_audit),
            web.post("/v1/config/reload", self.h_reload),
            web.get("/v1/backup", self.h_backup),
        ])  # fmt: skip
        return a

    # -- lifecycle ---------------------------------------------------------------------------------

    async def start_background(self) -> None:
        loop = asyncio.get_running_loop()
        self.gc_timer.install()
        self._tasks += [loop.create_task(self._consumer()), loop.create_task(self._ticker()),
                        loop.create_task(self._checkpointer()),
                        loop.create_task(self._alert_pusher()),
                        loop.create_task(self._syncer()),
                        loop.create_task(self.lag_probe.run())]  # fmt: skip

    async def _syncer(self) -> None:
        """Under ``fsync: interval``, sync the journal on a timer at half the interval, so an
        acknowledged input reaches the disk within about the interval even when no further
        append comes (before, it waited for the next append: final review 06)."""
        if self.cfg.fsync != "interval":
            return
        period = max(0.01, self.cfg.fsync_interval_ms / 2000.0)
        while True:
            await asyncio.sleep(period)
            if self.journal is not None:
                try:
                    self.journal.sync_if_due()
                except Exception:
                    log.exception("journal sync failed; the journal now refuses appends")

    async def shutdown(self) -> None:
        self.draining = True
        log.info("draining")
        try:
            await asyncio.wait_for(self.queue.join(), self.cfg.drain_timeout_s)
        except asyncio.TimeoutError:  # not the builtin TimeoutError on Python 3.10
            log.error("drain timed out with %d batches queued", self.queue.qsize())
        if self._side_tasks:  # let running actions finish (they are bounded by their timeouts)
            await asyncio.wait(self._side_tasks, timeout=self.cfg.drain_timeout_s)
        for t in self._tasks:
            t.cancel()
        with contextlib.suppress(Exception):
            await asyncio.gather(*self._tasks, return_exceptions=True)
        if self.engine is not None and self.journal is not None:
            with contextlib.suppress(Exception):
                await self._checkpoint()
            self.journal.close()
        if self._outputs is not None:
            self._outputs.close()
        if self._am_session is not None:
            await self._am_session.close()
        self.gc_timer.uninstall()
        log.info("stopped")


def _iso(t: float) -> str:
    from datetime import datetime, timezone

    return datetime.fromtimestamp(t, timezone.utc).isoformat().replace("+00:00", "Z")


async def _serve(config: str, actions_file: str | None = None) -> int:
    svc = MonitorService(config, actions_file)
    svc.recover()
    runner = web.AppRunner(svc.app(), access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, svc.cfg.listen_host, svc.cfg.listen_port)
    await site.start()
    await svc.start_background()
    log.info("serving", extra={"fields": {"listen": f"{svc.cfg.listen_host}:{svc.cfg.listen_port}",
                                          "revision": svc.cfg.revision, "pid": os.getpid()}})  # fmt: skip
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    loop.add_signal_handler(signal.SIGTERM, stop.set)
    loop.add_signal_handler(signal.SIGINT, stop.set)

    pending: set[asyncio.Task[Any]] = set()

    def _hup() -> None:
        task = loop.create_task(svc.reload())
        pending.add(task)
        task.add_done_callback(pending.discard)

    loop.add_signal_handler(signal.SIGHUP, _hup)
    await stop.wait()
    await svc.shutdown()
    await runner.cleanup()
    return 0


def main(config: str, log_level: str = "INFO", actions_file: str | None = None) -> int:
    setup_logging(log_level)
    return asyncio.run(_serve(config, actions_file))
