# Semantics of the streaming engine

This is the contract of `sit.ops` (the monitor): what each input means, when a request counts,
in which window, and how each number on the dashboards is computed. Every rule here is
implemented in the module named and tested in the test named; when the code and this page
disagree, that is a bug.

## 1. Requests and their lifecycle (`sit/ops/events.py`, `sit/ops/request.py`)

The measurement point (normally the gateway, `sit/ops/gateway.py`) reports lifecycle events.
A request moves through phases; the last five are terminal:

| Phase | Meaning at the gateway |
|---|---|
| `arrived` | the request reached the gateway |
| `admitted` | admission control let it in (it may still wait for a slot) |
| `started` | the gateway handed it to an inference backend |
| `first_token` | the gateway received from the model server the first streamed event carrying generated output (text, content, reasoning or a tool call); it is forwarded to the client at once |
| `completed` | the response finished successfully (`output_tokens` attached): for a stream, it ended with a finish reason or `[DONE]` and carried no error event |
| `failed` | an error: `error_class: server` (5xx, a broken connection, a stream that ended without a finish reason or `[DONE]`, or one that carried the server's error event; the client's stream then ends with an error event) or `client` (4xx) |
| `timed_out` | the first-token deadline (`--first-token-timeout`, 30 s from arrival, the admission wait and the wait for the server's response headers included; chunks without generated output do not extend it) or the total deadline (120 s from arrival) expired; with nothing sent yet the client gets HTTP 504, otherwise its stream ends with an error event |
| `cancelled` | the client went away before the response finished (also while it waited for admission: the request is then never forwarded) |
| `rejected` | admission control refused it (HTTP 429, load shedding) |

Every time of a request after its arrival is the arrival's wall-clock time plus the elapsed
time on the gateway's monotonic clock, so a step of the system clock during a request cannot
distort its intervals. `output_tokens` is the model server's `usage.completion_tokens` when the
stream reports it, otherwise the number of streamed events that carried output.

Two states are **derived** by the monitor, never reported: *telemetry missing* (no terminal
event arrived within `request_timeout` of the request's first event) and *label available*
(a window's delayed early-warning label is known once its horizon has passed, section 7).

Rules for applying events to a request (tests: `tests/test_ops_units.py::test_record_rules`,
`::test_consistent_events_in_any_order_give_the_same_record`):

* The first event of a phase sets that phase's time. The same event again is a **duplicate**
  and changes nothing; the same phase with another time is a **conflict**: the first stays.
* Phase times must not decrease along the lifecycle among the phases known so far; an event
  that would break this is refused as **out of order** (`order`), so one bad clock cannot
  produce a negative latency.
* The first terminal event decides the outcome. Any other terminal event is a conflict.
* Consistent events give the same request whatever order they arrive in.

Derived latencies: `e2e = terminal - arrived`, `ttft = first_token - arrived`,
`queue = started - arrived`. A latency whose phases are missing is *missing*, never zero.

## 2. Outcomes and what the SLIs count (`sit/ops/slo.py`)

| Outcome | From | Availability SLI | Latency and TTFT SLIs |
|---|---|---|---|
| `ok` | `completed` | good | good if the metric is within the threshold, bad otherwise |
| `error` | `failed` (server) | **bad** | excluded (availability counts it) |
| `client_error` | `failed` (client) | excluded: a documented non-service error | excluded |
| `timeout` | `timed_out` | **bad** | **bad** (`timeouts: bad`, the default): it was not fast |
| `cancelled` | `cancelled` | excluded by default (the client left) | excluded |
| `rejected` | `rejected` | **bad**: the service refused to serve | excluded |
| `missing` | derived | `missing` (see below) | `missing` |

Only `client_error` and `cancelled` may be excluded from availability, and the configuration
validator refuses an attempt to exclude server errors ("excluding server errors hides
failures"). Failed requests are therefore never silently dropped from reliability metrics, with
two exceptions the gateway refuses before it routes a request, so before any lifecycle event or
`sit_gateway_requests_total` count: a 503 when the request bodies held by queued requests exceed
their bound, and a 503 when every backend's routing weight is zero (final review 05). Both reach
the client and the gateway's log, not the SLOs.

**Missing data.** A request whose terminal event never arrived, or a completed request whose
latency metric cannot be computed (no `first_token` for a streaming request, no `arrived`), is
*missing*. Each SLO says what missing means: `missing: exclude` (the default) leaves it out of
the ratio and reports it, `missing: bad` counts it against the budget (the conservative bound).
Missing requests appear in `sit_slo_events_total{result="missing"}`, in
`sit_window_telemetry_missing` and in the `TelemetryLoss` alert. **A missing TTFT is never
treated as a fast request.**

TTFT applies to streaming requests that produced output. A request marked
`streaming: false`, or a completion with zero output tokens (the model stopped at once), has no
first token: it is *excluded* from the TTFT SLO, not missing. (This rule came from the first run
with a real model, where a degenerate prompt produced zero-token completions that were wrongly
reported as telemetry loss; regression test
`tests/test_ops_engine.py::test_a_completion_without_output_tokens_has_no_ttft_to_miss`.)

**Window p95 and request SLOs.** The paper's breach event ("the window's p95 exceeds the SLO")
is a property of one window. For a latency SLO with threshold `T` and objective `0.95`, it is
*exactly* the event "more than 5% of the window's requests were slower than `T`" when the p95
is the order statistic of rank `ceil(0.95 n)`, i.e. a window burn rate above 1
(`window_breach_is_burn_above_one`, property-tested for every sample in
`tests/test_ops_units.py`, both sides computed independently in exact fractions). **The engine
does not compute that statistic**, so its window breach is not exactly a window burn above 1
(reviews 06 and 07): its window p95 is the sketch's estimate, within 1% relative error, of the
order statistic of rank `floor(0.95 (n - 1)) + 1` (lower than `ceil(0.95 n)` for most `n`), and
it covers completed requests only, while the latency SLO also counts timeouts as bad. The two
disagree near the threshold and in windows with timeouts; in overload, a window whose timeouts
spend the budget can still be labelled normal, which raises the detector's threshold. Computing
the breach from the exact count of the SLO's slow requests would remove the difference; it is
not done yet, because the detector's labels follow the paper's sketch-based window p95. A request-based SLO aggregates the same good/bad
classification over the whole period instead of thresholding each window: a few bad windows can
spend little budget, and many slightly-bad windows can spend all of it.

## 3. Windows, time and lateness (`sit/ops/engine.py`)

* Windows are tumbling, `[t0 + k·w, t0 + (k+1)·w)`, shared by all streams (`w = engine.window`).
* Two clocks: **event time** (the producer's timestamps) and **processing time** (the
  monitor's clock, passed to `advance(now)` by the service once per `server.tick`). Producers of
  one stream must share a clock (NTP); events more than `max_future` ahead of the processing
  clock are refused as `future`.
* The **watermark** is `now - allowed_lateness`. Window `k` closes, for every stream at once and
  in order, when the watermark passes its end: the earliest moment it can be emitted is
  `end + allowed_lateness`.
* A request belongs to the window of its **terminal** event (what a metrics pipeline sees when
  the request finishes). A terminal event whose window has closed is **late**: counted
  (`sit_ingest_records_total{status="late"}`) and dropped, and the request is retired (its id kept
  for deduplication), so it is not also reported `missing` when its timeout passes; until
  2026-11-07 it was (final review 06; `test_a_late_terminal_event_is_late_and_not_also_missing`).
  Closed windows never change (`test_late_events_never_touch_closed_windows`).
* Non-terminal events are never late in themselves (a long request may have arrived many
  windows ago). An unknown request whose `request_timeout` has already passed is late, because
  it could only become a phantom "missing" request.
* Nothing is aggregated until a window closes, so duplicates and reordering within the lateness
  bound cannot change a window (`test_exact_duplicates_change_no_window`,
  `test_order_within_a_delivery_batch_does_not_matter`).
* Requests with no terminal event are finalised as `missing` in the window in which
  `earliest event + request_timeout` falls (never a window that had already closed when that
  event arrived). The earliest event, not the first one delivered: keyed on delivery, the
  window depended on the order in which events arrived (review 05, M8;
  `test_a_missing_request_expires_in_the_same_window_whatever_the_delivery_order`). Set `request_timeout` above the gateway's total timeout
  so that every request normally gets a real terminal event first.
* The clock never moves back; an `advance` whose clock jump would close more than
  `max_close_per_advance` windows (a clock in the wrong unit) is refused with nothing changed.
  The service never journals such a tick: after a long outage it ticks to the latest time the
  engine accepts (`advance_limit`) and catches up over successive ticks; windows that lag behind
  a clock the start-up grace has already moved close in steps of `max_close_per_advance` (until
  2026-11-07 they were refused and no window closed again: final review 06,
  `test_windows_behind_a_grace_moved_clock_close_in_steps`). One case remains: after an outage
  longer than `max_close_per_advance` windows (about 69 days at the default), the grace tick
  itself is refused, the clock stays where it was and new events are refused as `future` until a
  catch-up tick moves it (final review 06, round 2); only lowering the bound by a reload or
  restoring an old backup brings it within reach. A new state starts its clock from wall time
  before any event arrives, so a first event cannot set the window grid.
* After a restart the service holds its windows open for a fixed `server.startup_grace` (60 s):
  the clock moves, so new events are not refused as future, but no window closes for that time,
  so telemetry the gateways buffered during the outage counts if it arrives within it. Telemetry
  that arrives later is late, however long the gateways buffered it.

## 4. Deduplication and delivery guarantees

Each `(stream, request id, phase)` is applied at most once while the request is open and for
`dedup_retention` after its window closes. The configuration requires
`dedup_retention >= max(allowed_lateness, request_timeout)`; under that rule an *exact*
duplicate delivered at any later time is either recognised or late, so **duplicates cannot be
double-counted** (`test_each_request_is_counted_at_most_once`). A producer that re-stamps a
retried event with a new time after the retention period could be counted twice; the gateway
never does this (its retries resend identical records).

End to end: with `server.ack: durable` a batch is acknowledged only after its journal record is
written (`sit/ops/journal.py`), so an acknowledged batch survives a crash of the monitor
(`fsync: always` also survives the machine; with `interval` a machine crash loses the records
appended in the last `fsync_interval` before it, plus however long the event loop was delayed:
the service's timer runs every half interval and syncs once the oldest unsynced record is half an
interval old, so no record waits longer than one interval; stalls of up to 0.67 s were measured
at the stream bound, I40. Before 2026-11-07 nothing synced until the next append, so after a
pause in traffic the exposure was unbounded (final review 06), and then a record appended just
after a sync could wait one and a half intervals (final review 06, round 2;
`test_an_interval_journal_on_its_timer_syncs_every_record_within_one_interval`,
`test_the_service_syncs_an_interval_journal_on_its_own_timer`). A write that fails (a full
volume) is truncated away and its batch refused; a failed fsync inside an append removes that
record too, so a refused batch is not replayed after a restart; if a truncation or an fsync fails,
or a new segment cannot be created, the journal refuses every append until the monitor restarts:
readiness fails, `sit_state_write_failed{file="journal"}` is 1 and `StateWriteFailed` pages, and
the batches are refused, not lost (`test_a_failed_fsync_in_an_append_removes_the_refused_record`,
`test_a_journal_that_cannot_create_a_segment_refuses_appends_and_closes`). The gateway's emitter retries unacknowledged batches. The combination is
**at-least-once delivery with idempotent application**: every acknowledged event affects the
state exactly once within the rules above. This is not a general exactly-once guarantee: the
gateway drops the oldest buffered records when its buffer is full (counted as
`sit_gateway_telemetry_records_total{fate="dropped"}`), and a process crash of the gateway loses
its unsent buffer; both show up as missing telemetry, never as good requests.

## 5. What each window reports

Per stream and window (`WindowRecord`): outcome counts; DDSketch quantiles (relative accuracy
`sketch_eps`, default 1%) of `e2e`, `ttft` and `queue` over successful requests; per-SLO
`(good, bad, missing, excluded)`; burn rates for every alerting lookback and the share of the
period's budget consumed; output tokens and goodput (requests and tokens of successful requests
that met every latency SLO); concurrency (`inflight`) and queue depth (`queued`, arrived but not
started) at the window end; requests with missing TTFT or arrival; whether the window is
*determined* (at least `n_min` requests, so its quantile is meaningful) and in *breach* (its
p95 above `alerts.window_slo`); and, with a detector, the SIT score, threshold and alarm.

Undetermined windows (fewer than `n_min` requests) are never in breach and never labelled
normal; they are counted in `sit_window_requests` and reported by the integrity view.

## 6. Burn rates and error budgets (`sit/ops/rolling.py`)

For an SLO with objective `o`, the budget is `1 - o`. Over a lookback `L` (a whole number of
windows), `burn(L) = (bad_L / valid_L) / (1 - o)`; a burn of 1 spends the budget exactly at the
rate that exhausts it at the end of the period. Counts are integers in a ring buffer with exact
running sums (`test_rolling_counts_equal_brute_force`). A young series uses the data it has, as
Prometheus's `rate` does. The period budget is accumulated in one-hour buckets (between
`period` and `period + 1 h` of history; documented approximation).

Alerts follow the SRE Workbook's multiwindow, multi-burn-rate recommendation
(<https://sre.google/workbook/alerting-on-slos/>): page when both 1 h and 5 min burn above
14.4, or both 6 h and 30 min above 6; ticket when both 1 d and 2 h burn above 3, or both 3 d and
6 h above 1. A rule fires only with at least `min_events` valid requests in its long window
(the workbook's low-traffic concern). The same rules run in Prometheus over the gateway's
metrics (`deploy/prometheus/rules`, generated, promtool-tested), so the conventional alerts do
not depend on the monitor.

## 7. The SIT detector and delayed labels

A stream matching a `detectors` entry gets the paper's detector (`sit.detector.Detector`,
unchanged: score model, calibrated threshold, delayed feedback). Each closed window becomes a
`WindowSummary` of the configured latency metric; the detector scores it and alarms when the
score exceeds its tracked threshold. A window's label becomes available when the next `horizon`
windows have closed: `in_breach`, `breach_ahead` (a breach within the horizon), `normal` (it and
its whole horizon were determined and calm) or `undetermined`. Only `normal` labels update the
calibrator, exactly as in the paper. The engine emits each label as a `LabelRecord`, and the
test `test_labels_refer_to_the_right_window_and_match_the_detector` checks that every label names
the window `horizon` windows back and that the count of `normal` labels equals the detector's
own feedback count. No future window influences an earlier alarm
(`test_no_future_input_changes_an_earlier_output`).

If a detector update fails, the detector's state is undefined: the engine drops it for that
stream, raises `DetectorFailed` (stays firing) and keeps monitoring the stream's SLOs
(`test_a_failing_detector_degrades_visibly`).

The configured detectors are installed again at every start and every configuration reload
(`Engine.set_detectors`): a stream whose detector came from the same bundle (file name and
SHA-256) keeps it with its state; a stream with no detector, a failed one or one from another
bundle gets a fresh copy of the configured detector (its threshold tracking and pending labels
start again, and `DetectorFailed` clears); a detector no entry configures any more is removed.
Each change is journaled as a `config` record and listed in the reload's answer
(`test_detectors_are_installed_on_a_running_engine`,
`test_a_reload_attaches_a_new_detector_to_existing_streams`). Like every reconfiguration, the
change takes effect where it happens and is not replayed at that point: recovering from a
checkpoint older than a reload replays the later inputs under the configuration current at the
recovery (section 8).

## 8. Determinism, checkpoints and recovery (`sit/ops/journal.py`, `sit/ops/state.py`)

The engine's outputs are a pure function of its input sequence (event batches and clock ticks).
The service journals every input before applying it; a checkpoint records the whole engine and
the last journal sequence number it includes. Recovery loads the newest loadable checkpoint and
replays the journal after it; the result equals never having stopped
(`tests/test_ops_storage.py::test_recovery_equals_never_stopping`, and for checkpoints taken at
any point `test_checkpoint_anywhere_then_continue_is_exact`), with the exception in section 7: a
reconfiguration takes effect where it happens and is not replayed there, so recovering from a
checkpoint older than a reload replays the later inputs under the configuration current at the
recovery (review 05, R1, open). A torn record at the end of the
journal (a crash mid-write) is truncated; damage anywhere else stops recovery with an error
rather than silently skipping inputs. Checkpoints carry a state-schema version; a checkpoint of
another schema is refused, and the upgrade path is to replay the journal into a fresh engine.

## 9. Incidents (`sit/ops/incidents.py`)

One incident per notification group, keyed by the group's labels without `severity` (so a
ticket and a page for the same stream are one incident, at the highest severity seen). With
`incidents.source: alertmanager` the groups are Alertmanager's (`group_by: [stream]` in the
generated configuration), so Prometheus's alerts and the engine's own alerts for a stream land
in one incident. States: `open`, `acknowledged`, `mitigating` (an action started), `monitoring`
(an action finished), `resolved`. The policy resolves an incident once every alert in it has been
clear for `resolve_after`; a page not acknowledged within `ack_timeout` is marked escalated, once.

**Reopening.** An incident the *policy* resolved is reopened if an alert of its group fires again
within `reopen_window` (a flapping alert stays one incident). An incident an *operator* resolved
is never reopened: a later alert opens a new incident. This matters for automation, because the
action controller executes each action at most once per incident (its idempotency key is derived
from the incident and the action): a reopened incident does not re-run a remediation, a new
incident may (test: `tests/test_ops_units.py::test_incident_opens_reopens_escalates_and_resolves`).

Every change is appended to the incident's timeline with two times: `t`, when it happened on the
event-time clock (a window end or a notification's time), and `at`, when the monitor decided it.
