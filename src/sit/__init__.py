"""SIT: calibrated early warning of tail-latency SLO breaches.

SIT watches per-window latency distributions of a shared inference service and raises an alert
when a p95 SLO breach is likely within a short horizon. Alarm thresholds are calibrated so the
false-alarm rate on breach-free windows is controlled at a user-chosen level; see
``docs/GUARANTEE.md`` for the exact statement and its assumptions.

The public API::

    from sit import Detector, SITForecast, FeatureConfig, DelayedQuantileTracker
    from sit import StreamingWindower, windows_from_requests
"""

from __future__ import annotations

from sit.calibrate import (
    Calibrator,
    DelayedQuantileTracker,
    FixedThreshold,
    PACThreshold,
    SplitConformal,
    tracking_bound,
)
from sit.detector import Decision, Detector
from sit.features import FeatureConfig
from sit.labels import Episode, WindowClass, breach_indicator, episodes, window_classes
from sit.metrics import RunMetrics, evaluate_alarms, wilson_interval
from sit.models import ScoreModel, SITForecast, SpreadEWMA
from sit.sketch import DDSketch
from sit.windows import StreamingWindower, WindowSeries, WindowSummary, windows_from_requests

__all__ = [
    "Calibrator",
    "DDSketch",
    "Decision",
    "DelayedQuantileTracker",
    "Detector",
    "Episode",
    "FeatureConfig",
    "FixedThreshold",
    "PACThreshold",
    "RunMetrics",
    "SITForecast",
    "ScoreModel",
    "SplitConformal",
    "SpreadEWMA",
    "StreamingWindower",
    "WindowClass",
    "WindowSeries",
    "WindowSummary",
    "__version__",
    "breach_indicator",
    "episodes",
    "evaluate_alarms",
    "tracking_bound",
    "wilson_interval",
    "window_classes",
    "windows_from_requests",
]

__version__ = "0.1.0.dev0"
