"""SIT operations platform: a streaming SLO monitor with incident workflow and bounded actions.

Modules: :mod:`~sit.ops.events` (lifecycle events), :mod:`~sit.ops.engine` (the streaming
engine), :mod:`~sit.ops.slo` (SLO configuration), :mod:`~sit.ops.alerting` (alert policy),
:mod:`~sit.ops.incidents` (incident workflow), :mod:`~sit.ops.actions` (bounded mitigation),
:mod:`~sit.ops.journal` (write-ahead journal), :mod:`~sit.ops.state` (checkpoints) and
:mod:`~sit.ops.service` (the HTTP service). Design and semantics: ``docs/platform/``.
"""
