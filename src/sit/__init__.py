"""SIT: calibrated early warning of tail-latency SLO breaches.

SIT watches per-window latency distributions of a shared inference service and raises an alert
when a p95 SLO breach is likely within a short horizon. Alarm thresholds are calibrated so the
false-alarm rate on breach-free windows is controlled at a user-chosen level; see
``docs/GUARANTEE.md`` for the exact statement and its assumptions.
"""

from __future__ import annotations

__all__ = ["__version__"]

__version__ = "0.1.0.dev0"
