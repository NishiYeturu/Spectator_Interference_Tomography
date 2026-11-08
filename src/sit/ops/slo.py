"""Service-level objectives: validated, version-controlled configuration and request classification.

An SLO file (YAML or JSON, ``deploy/config/slo.yaml``) declares what "good service" means::

    apiVersion: sit/v1
    kind: SLOConfig
    revision: "2026-11-07.1"
    slos:
      - name: availability
        streams: ["chat/*"]
        sli: {type: availability, exclude_outcomes: [client_error, cancelled], missing: exclude}
        objective: 0.995
        period: 28d
        tier: critical
        owner: {team: sit-oncall}
        runbook: docs/operations/RUNBOOKS.md#availability-burn
      - name: ttft
        streams: ["chat/*"]
        sli: {type: latency, metric: ttft, threshold: 2s}
        objective: 0.95

``load_slo_config`` checks the whole file and raises :class:`SLOConfigError` listing *every*
problem, so a bad file is rejected before it can replace a good one (``sit validate``).

**Request classification** (``docs/platform/SEMANTICS.md`` section 3). Each SLO sorts every
finished request into ``good``, ``bad``, ``excluded`` or ``missing``:

* *availability*: excluded if its outcome is listed in ``exclude_outcomes`` (default: client
  errors and client cancellations, the documented non-service outcomes); good if it completed;
  bad otherwise, so server errors, timeouts and admission rejections all spend the budget.
  Failed requests are never silently dropped: they are bad unless listed.
* *latency* (``metric`` ``e2e``, ``ttft`` or ``queue``): requests that completed are good when the
  metric is at most ``threshold``; timeouts are bad (``timeouts: bad``, the default) because a
  request that never finished was not fast; other failures are excluded here because availability
  counts them. A completed request whose metric cannot be computed (no first-token event, no
  arrival event) is *missing*, never good.
* *missing* requests (and requests whose terminal event never arrived) follow ``missing``:
  ``exclude`` (default) leaves them out of the ratio and reports them as telemetry loss, ``bad``
  counts them against the budget (the conservative bound). Both views are exported.

**Window p95 versus request SLOs.** The paper's breach ("a window whose p95 exceeds the SLO") is a
window-level event. For a latency SLO with threshold ``T`` and objective 0.95 it is exactly the
event "more than 5% of the window's requests were slower than ``T``" when the p95 is the order
statistic of rank ``ceil(0.95 n)`` over the SLO's requests (:func:`window_breach_is_burn_above_one`),
i.e. a window burn rate above 1. The engine's window p95 is **not** that statistic: it is the
sketch's estimate (1% relative error) of the order statistic of rank ``floor(0.95 (n - 1)) + 1``,
which is lower for most ``n``, over *completed* requests only, while the latency SLO also counts
timeouts as bad. So ``TailLatencyBreach`` and the window burn rate can disagree near the
threshold and in windows with timeouts (reviews 06 and 07; docs/platform/SEMANTICS.md, section 2).
A request SLO aggregates over the period instead; the two are related, not equal.
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from fractions import Fraction
from functools import cached_property
from pathlib import Path
from typing import Any

from sit.ops.events import Outcome

__all__ = [
    "DEFAULT_BURN_RULES",
    "BurnRule",
    "Classification",
    "LatencyMetric",
    "SLOConfig",
    "SLOConfigError",
    "SLOSpec",
    "load_slo_config",
    "parse_duration",
    "window_breach_is_burn_above_one",
]

SCHEMA_VERSION = "sit/v1"
TIERS = ("critical", "standard", "best_effort")
SEVERITIES = ("page", "ticket")
LatencyMetric = str  # "e2e" | "ttft" | "queue"
_METRICS = ("e2e", "ttft", "queue")
_DURATION = re.compile(r"^(\d+(?:\.\d+)?)(ms|s|m|h|d|w)$")
_UNIT = {"ms": 0.001, "s": 1.0, "m": 60.0, "h": 3600.0, "d": 86400.0, "w": 604800.0}
_NAME = re.compile(r"^[a-z][a-z0-9_\-]{0,62}$")


class SLOConfigError(ValueError):
    """The configuration is invalid; ``problems`` lists every problem found."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


def parse_duration(v: Any) -> float:
    """``"5m"`` -> 300.0. Numbers are seconds. Raises ``ValueError`` on anything else."""
    if isinstance(v, bool):
        raise ValueError(f"not a duration: {v!r}")
    if isinstance(v, (int, float)):
        if not (math.isfinite(v) and v > 0):
            raise ValueError(f"a duration must be positive and finite, got {v!r}")
        return float(v)
    if isinstance(v, str):
        m = _DURATION.match(v.strip())
        if m:
            secs = float(m[1]) * _UNIT[m[2]]
            if secs > 0:
                return secs
    raise ValueError(f"not a duration: {v!r} (use e.g. 30s, 5m, 1h, 28d)")


def _fmt_duration(s: float) -> str:
    for unit in ("d", "h", "m", "s"):
        if s >= _UNIT[unit] and (s / _UNIT[unit]).is_integer():
            return f"{int(s / _UNIT[unit])}{unit}"
    return f"{s}s"


@dataclass(frozen=True)
class BurnRule:
    """Multiwindow burn-rate rule (SRE Workbook, "Alerting on SLOs", recommendation 6): fire when
    the burn rate over *both* the long and the short window exceeds ``burn_rate``."""

    long_s: float
    short_s: float
    burn_rate: float
    severity: str

    @cached_property
    def name(self) -> str:
        # cached: read for every rule of every SLO of every stream at every window close (8% of
        # the engine's time before it was cached; docs/platform/BENCHMARKS.md, profile). A
        # cached_property is computed on first use, so engines restored from checkpoints written
        # before the cache existed work unchanged.
        return f"{_fmt_duration(self.long_s)}-{_fmt_duration(self.short_s)}"


#: The workbook's recommended parameters for a 30-day SLO (2%, 5%, 10% and 10% of the budget).
DEFAULT_BURN_RULES = (
    BurnRule(3600.0, 300.0, 14.4, "page"),
    BurnRule(6 * 3600.0, 1800.0, 6.0, "page"),
    BurnRule(86400.0, 7200.0, 3.0, "ticket"),
    BurnRule(3 * 86400.0, 6 * 3600.0, 1.0, "ticket"),
)


class Classification:
    GOOD = 0
    BAD = 1
    EXCLUDED = 2
    MISSING = 3


@dataclass(frozen=True)
class SLOSpec:
    name: str
    streams: tuple[str, ...]
    sli_type: str  #: "availability" or "latency"
    objective: float
    period_s: float = 28 * 86400.0
    metric: str | None = None  #: latency SLOs: "e2e", "ttft" or "queue"
    threshold_s: float | None = None
    exclude_outcomes: frozenset[Outcome] = frozenset({Outcome.CLIENT_ERROR, Outcome.CANCELLED})
    timeouts_bad: bool = True
    missing: str = "exclude"  #: "exclude" or "bad"
    tier: str = "standard"
    owner: Mapping[str, str] = field(default_factory=dict)
    runbook: str = ""
    dashboard: str = ""
    description: str = ""
    rules: tuple[BurnRule, ...] = DEFAULT_BURN_RULES
    min_events: int = 20

    @property
    def budget(self) -> float:
        """The error budget as a fraction of valid events."""
        return 1.0 - self.objective

    def applies_to(self, stream: str) -> bool:
        return any(fnmatch.fnmatchcase(stream, pat) for pat in self.streams)

    def classify(self, outcome: Outcome, e2e: float | None, ttft: float | None,
                 queue: float | None, ttft_applicable: bool = True) -> int:  # fmt: skip
        """Sort one finished request (see the module documentation). Times in seconds.

        ``ttft_applicable`` is False for a request the producer marked as not streaming: a TTFT
        SLO leaves it out (it has no first token to measure)."""
        if outcome is Outcome.MISSING:
            return Classification.MISSING
        if self.sli_type == "availability":
            if outcome in self.exclude_outcomes:
                return Classification.EXCLUDED
            return Classification.GOOD if outcome is Outcome.OK else Classification.BAD
        # latency SLI
        if self.metric == "ttft" and not ttft_applicable:
            return Classification.EXCLUDED
        if outcome is Outcome.TIMEOUT:
            return Classification.BAD if self.timeouts_bad else Classification.EXCLUDED
        if outcome is not Outcome.OK:
            return Classification.EXCLUDED
        value = {"e2e": e2e, "ttft": ttft, "queue": queue}[self.metric or "e2e"]
        if value is None:
            return Classification.MISSING
        assert self.threshold_s is not None
        return Classification.GOOD if value <= self.threshold_s else Classification.BAD

    def counts_missing_as_bad(self) -> bool:
        return self.missing == "bad"


@dataclass(frozen=True)
class SLOConfig:
    revision: str
    slos: tuple[SLOSpec, ...]
    digest: str  #: SHA-256 of the canonical JSON of the parsed file (identifies the version)

    def for_stream(self, stream: str) -> tuple[SLOSpec, ...]:
        return tuple(s for s in self.slos if s.applies_to(stream))

    def by_name(self, name: str) -> SLOSpec:
        for s in self.slos:
            if s.name == name:
                return s
        raise KeyError(name)


def _parse_rules(
    raw: Any, where: str, period_s: float, problems: list[str]
) -> tuple[BurnRule, ...]:
    if raw is None:
        return DEFAULT_BURN_RULES
    if not isinstance(raw, list) or not raw:
        problems.append(f"{where}.alerting.rules must be a non-empty list")
        return ()
    out = []
    for i, r in enumerate(raw):
        w = f"{where}.alerting.rules[{i}]"
        if not isinstance(r, Mapping):
            problems.append(f"{w} must be a mapping")
            continue
        unknown = set(r) - {"long", "short", "burn_rate", "severity"}
        if unknown:
            problems.append(f"{w} has unknown key(s) {sorted(unknown)}")
        try:
            long_s, short_s = parse_duration(r.get("long")), parse_duration(r.get("short"))
        except ValueError as e:
            problems.append(f"{w}: {e}")
            continue
        br = r.get("burn_rate")
        if (
            isinstance(br, bool)
            or not isinstance(br, (int, float))
            or not (math.isfinite(br) and br > 0)
        ):
            problems.append(f"{w}.burn_rate must be a positive number")
            continue
        sev = r.get("severity")
        if sev not in SEVERITIES:
            problems.append(f"{w}.severity must be one of {SEVERITIES}")
            continue
        if not short_s < long_s:
            problems.append(f"{w}: the short window must be shorter than the long window")
        if long_s > period_s:
            problems.append(f"{w}: the long window exceeds the SLO period")
        out.append(BurnRule(long_s, short_s, float(br), str(sev)))
    return tuple(out)


_SLO_KEYS = {"name", "description", "streams", "sli", "objective", "period", "tier", "owner",
             "runbook", "dashboard", "alerting"}  # fmt: skip
_SLI_KEYS = {"type", "metric", "threshold", "exclude_outcomes", "timeouts", "missing"}


def _parse_slo(raw: Any, i: int, problems: list[str]) -> SLOSpec | None:
    where = f"slos[{i}]"
    if not isinstance(raw, Mapping):
        problems.append(f"{where} must be a mapping")
        return None
    n0 = len(problems)
    unknown = set(raw) - _SLO_KEYS
    if unknown:
        problems.append(f"{where} has unknown key(s) {sorted(unknown)}")
    name = raw.get("name")
    if not isinstance(name, str) or not _NAME.match(name):
        problems.append(f"{where}.name must match {_NAME.pattern}")
        name = f"slo{i}"
    where = f"slo {name!r}"
    streams = raw.get("streams", ["*"])
    if (
        not isinstance(streams, list)
        or not streams
        or not all(isinstance(s, str) and s for s in streams)
    ):
        problems.append(f"{where}.streams must be a non-empty list of glob patterns")
        streams = ["*"]
    obj = raw.get("objective")
    if isinstance(obj, bool) or not isinstance(obj, (int, float)) or not 0 < obj < 1:
        problems.append(f"{where}.objective must be strictly between 0 and 1 (e.g. 0.995)")
        obj = 0.99
    try:
        period_s = parse_duration(raw.get("period", "28d"))
    except ValueError as e:
        problems.append(f"{where}.period: {e}")
        period_s = 28 * 86400.0
    tier = raw.get("tier", "standard")
    if tier not in TIERS:
        problems.append(f"{where}.tier must be one of {TIERS}")
    owner = raw.get("owner", {})
    if not isinstance(owner, Mapping) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in owner.items()
    ):
        problems.append(f"{where}.owner must map strings to strings")
        owner = {}
    sli = raw.get("sli")
    if not isinstance(sli, Mapping):
        problems.append(f"{where}.sli must be a mapping with a 'type'")
        return None
    unknown = set(sli) - _SLI_KEYS
    if unknown:
        problems.append(f"{where}.sli has unknown key(s) {sorted(unknown)}")
    stype = sli.get("type")
    metric: str | None = None
    threshold: float | None = None
    if stype == "availability":
        if "metric" in sli or "threshold" in sli:
            problems.append(f"{where}: an availability SLI takes no metric or threshold")
    elif stype == "latency":
        metric = sli.get("metric", "e2e")
        if metric not in _METRICS:
            problems.append(f"{where}.sli.metric must be one of {_METRICS}")
        try:
            threshold = parse_duration(sli.get("threshold"))
        except ValueError as e:
            problems.append(f"{where}.sli.threshold: {e}")
    else:
        problems.append(f"{where}.sli.type must be 'availability' or 'latency'")
    excl_raw = sli.get("exclude_outcomes", ["client_error", "cancelled"])
    excl: set[Outcome] = set()
    if not isinstance(excl_raw, list):
        problems.append(f"{where}.sli.exclude_outcomes must be a list")
    else:
        for o in excl_raw:
            if o in ("ok", "missing") or o not in {x.value for x in Outcome}:
                problems.append(
                    f"{where}.sli.exclude_outcomes: {o!r} cannot be excluded (allowed: "
                    "error, client_error, timeout, cancelled, rejected)"
                )
            else:
                excl.add(Outcome(o))
        if Outcome.ERROR in excl:
            problems.append(
                f"{where}: excluding server errors hides failures; only documented non-service "
                "outcomes (client_error, cancelled) may be excluded from availability"
            )
    timeouts = sli.get("timeouts", "bad")
    if timeouts not in ("bad", "exclude"):
        problems.append(f"{where}.sli.timeouts must be 'bad' or 'exclude'")
    missing = sli.get("missing", "exclude")
    if missing not in ("exclude", "bad"):
        problems.append(f"{where}.sli.missing must be 'exclude' or 'bad'")
    alerting = raw.get("alerting", {}) or {}
    if not isinstance(alerting, Mapping):
        problems.append(f"{where}.alerting must be a mapping")
        alerting = {}
    min_events = alerting.get("min_events", 20)
    if isinstance(min_events, bool) or not isinstance(min_events, int) or min_events < 1:
        problems.append(f"{where}.alerting.min_events must be a positive integer")
        min_events = 20
    rules = _parse_rules(alerting.get("rules"), where, period_s, problems)
    if len(problems) > n0:
        return None
    return SLOSpec(
        name=name, streams=tuple(streams), sli_type=str(stype), objective=float(obj),
        period_s=period_s, metric=metric, threshold_s=threshold,
        exclude_outcomes=frozenset(excl), timeouts_bad=timeouts == "bad", missing=str(missing),
        tier=str(tier), owner=dict(owner), runbook=str(raw.get("runbook", "")),
        dashboard=str(raw.get("dashboard", "")), description=str(raw.get("description", "")),
        rules=rules, min_events=min_events,
    )  # fmt: skip


def parse_slo_config(doc: Any) -> SLOConfig:
    """Validate a parsed document (a mapping). Raises :class:`SLOConfigError` with every problem."""
    problems: list[str] = []
    if not isinstance(doc, Mapping):
        raise SLOConfigError(["the SLO configuration must be a mapping"])
    unknown = set(doc) - {"apiVersion", "kind", "revision", "slos"}
    if unknown:
        problems.append(f"unknown top-level key(s) {sorted(unknown)}")
    if doc.get("apiVersion") != SCHEMA_VERSION:
        problems.append(f"apiVersion must be {SCHEMA_VERSION!r}")
    if doc.get("kind") != "SLOConfig":
        problems.append("kind must be 'SLOConfig'")
    revision = doc.get("revision")
    if not isinstance(revision, str) or not revision:
        problems.append("revision must be a non-empty string (bump it on every change)")
        revision = ""
    raw = doc.get("slos")
    if not isinstance(raw, list) or not raw:
        problems.append("slos must be a non-empty list")
        raw = []
    specs = [s for i, r in enumerate(raw) if (s := _parse_slo(r, i, problems)) is not None]
    names = [s.name for s in specs]
    dup = sorted({n for n in names if names.count(n) > 1})
    if dup:
        problems.append(f"duplicate SLO name(s) {dup}")
    if problems:
        raise SLOConfigError(problems)
    digest = hashlib.sha256(json.dumps(doc, sort_keys=True, default=str).encode()).hexdigest()
    return SLOConfig(revision=str(revision), slos=tuple(specs), digest=digest)


def load_slo_config(path: str | Path) -> SLOConfig:
    """Read and validate an SLO file (YAML or JSON)."""
    import yaml  # an optional dependency of the service extra

    text = Path(path).read_text()
    try:
        doc = yaml.safe_load(text)
    except yaml.YAMLError as e:
        raise SLOConfigError([f"not valid YAML: {e}"]) from e
    return parse_slo_config(doc)


def window_breach_is_burn_above_one(latencies: Sequence[float], threshold: float,
                                    objective: float = 0.95) -> tuple[bool, bool]:  # fmt: skip
    """Both sides of the window-p95 / burn-rate identity, for testing it.

    Left: the order statistic of rank ``ceil(objective * n)`` exceeds ``threshold``. Right: the
    share of requests slower than ``threshold`` exceeds ``1 - objective`` (window burn rate > 1).
    They are equal for every sample
    (``tests/test_ops_units.py::test_window_p95_breach_is_exactly_a_window_burn_rate_above_one``)."""
    xs = sorted(latencies)
    n = len(xs)
    if n == 0:
        return False, False
    o = Fraction(repr(objective))
    k = math.ceil(o * n)  # exact rank: no floating-point rounding
    left = xs[k - 1] > threshold
    slow = sum(1 for x in xs if x > threshold)
    # computed independently of k (an earlier version reused k on this side, so the test of the
    # identity could not fail: review 07): slow / n > 1 - objective, in exact fractions
    right = Fraction(slow, n) > 1 - o
    return left, right
