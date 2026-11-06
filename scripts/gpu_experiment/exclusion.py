"""The protocol's operational exclusion rule, defined once for the loader and the campaign index.

``experiments/data.py`` (the registered analysis) and ``campaign_index.py`` (the GPU campaign's
bookkeeping) both decide whether a run is excluded; before review C (finding 14) each had its own
copy of the rule, and they disagreed on requests marked ``ok`` that never produced a token. Both
now use this module. It uses the standard library only, because the index runs on hosts without
the analysis dependencies, and it never reads a latency, so the index can be refreshed during a
campaign without reading held-out outcomes.

The rule (docs/PROTOCOL.md section 3.1; docs/PROTOCOL_GPU_PILOT.md section 6): a run is excluded,
and re-run with the same seed, when its manifest says it was interrupted, failed, lost its server
during the run or did not deliver its planned treatment, when it has no ``requests.csv``, or when
more than 5% of its requests ended in non-timeout errors.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

MAX_ERROR_SHARE = 0.05  #: protocol section 3.1: exclude runs with more non-timeout errors


def manifest_exclusion(man: Mapping[str, Any]) -> tuple[str, str] | None:
    """``(index status, reason)`` when the manifest alone excludes the run, else None.

    Checked before anything else is read: a run that failed before its load started has a
    manifest but no ``requests.csv`` (review C, finding 1)."""
    if man.get("interrupted"):  # stopped by a signal or a load-generator fault
        return ("interrupted", f"run interrupted ({man.get('interrupted')})")
    if man.get("failed"):
        return ("failed", f"run failed ({man.get('failed')})")
    if man.get("server_exited_early"):
        return ("complete", f"server exited during the run (code {man.get('server_returncode')})")
    if man.get("treatment_not_realized"):  # the sends missed the plan (fidelity.py)
        return ("not realized", f"planned treatment not realized ({man['treatment_not_realized']})")
    return None


def finite(value: object) -> bool:
    """Whether a time read from ``requests.csv`` (a float, or its text; empty means missing) is
    a finite number."""
    if isinstance(value, str):
        try:
            value = float(value)
        except ValueError:
            return False
    try:
        return math.isfinite(value)  # type: ignore[arg-type]
    except TypeError:
        return False


def is_error(status: str, t_first: object) -> bool:
    """A request that ended in a non-timeout error: anything but a timeout, or an ``ok`` request
    that produced a first token. An ``ok`` stream without any text (an engine that stops at once
    despite ``min_tokens``/``ignore_eos``) is an error, not a measurement."""
    if status == "timeout":
        return False
    return not (status == "ok" and finite(t_first))


def error_exclusion(n_errors: int, n_requests: int) -> str | None:
    """The reason the error share excludes the run, or None."""
    share = n_errors / max(n_requests, 1)
    if share > MAX_ERROR_SHARE:
        return f"{share:.1%} of requests ended in non-timeout errors"
    return None
