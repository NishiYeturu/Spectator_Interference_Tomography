"""Validated monitor configuration: every parameter the guarantee and the labels depend on.

    cfg = MonitorConfig(width_s=15, slo_s=1.6, horizon=4, n_min=20, alpha=0.05)
    cfg.validate()                        # raises ConfigError listing every problem at once
    MonitorConfig.from_json(text)         # strict: unknown keys are errors, not ignored

The rules mirror ``docs/GUARANTEE.md``: ``alpha`` strictly between 0 and 1; a horizon of at least
one window; ``n_min`` at least 1; a positive window width and SLO; ``eta_frac`` in (0, 1]; a
non-negative range margin; tracked quantile levels strictly increasing inside (0, 1), and they
must include the p95 that defines a breach and both levels of the spread. ``label_delay`` must
be at least the horizon: the label of a window is only known after its horizon has been
observed, so a shorter delay would use the future (Proposition 2 covers longer delays).
"""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass, field, fields
from itertools import pairwise

DEFAULT_LEVELS = (0.5, 0.75, 0.9, 0.95, 0.99)


class ConfigError(ValueError):
    """One or more configuration values are invalid; ``problems`` lists them all."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


@dataclass(frozen=True)
class MonitorConfig:
    width_s: float
    slo_s: float
    horizon: int = 4
    n_min: int = 20
    alpha: float = 0.05
    eta_frac: float = 0.02
    margin: float = 0.5
    p_level: float = 0.95
    spread: tuple[float, float] = (0.75, 0.9)
    levels: tuple[float, ...] = field(default=DEFAULT_LEVELS)
    label_delay: int | None = None  #: windows until a label is known; defaults to the horizon

    def problems(self) -> list[str]:
        out = []

        def finite(name: str, v: float) -> bool:
            if not isinstance(v, (int, float)) or not math.isfinite(v):
                out.append(f"{name} must be a finite number, got {v!r}")
                return False
            return True

        if finite("width_s", self.width_s) and self.width_s <= 0:
            out.append("width_s must be positive")
        if finite("slo_s", self.slo_s) and self.slo_s <= 0:
            out.append("slo_s must be positive")
        if finite("alpha", self.alpha) and not 0 < self.alpha < 1:
            out.append("alpha must be strictly between 0 and 1")
        if finite("eta_frac", self.eta_frac) and not 0 < self.eta_frac <= 1:
            out.append("eta_frac must be in (0, 1]")
        if finite("margin", self.margin) and self.margin < 0:
            out.append("margin must be non-negative")
        for name in ("horizon", "n_min"):
            v = getattr(self, name)
            if not isinstance(v, int) or isinstance(v, bool) or v < 1:
                out.append(f"{name} must be an integer of at least 1, got {v!r}")
        lv = tuple(self.levels)
        if not lv or any(not (0 < p < 1) for p in lv) or any(b <= a for a, b in pairwise(lv)):
            out.append("levels must be strictly increasing and inside (0, 1)")
        lo, hi = self.spread
        if not lo < hi:
            out.append("spread levels must satisfy lo < hi")
        for p in (self.p_level, lo, hi):
            if p not in lv:
                out.append(f"level {p} is used but not tracked (levels={lv})")
        if self.label_delay is not None and (
            not isinstance(self.label_delay, int) or self.label_delay < self.horizon
        ):
            out.append("label_delay must be an integer of at least the horizon (labels need it)")
        return out

    def validate(self) -> MonitorConfig:
        p = self.problems()
        if p:
            raise ConfigError(p)
        return self

    def to_json(self) -> str:
        return json.dumps(asdict(self), sort_keys=True)

    @classmethod
    def from_json(cls, text: str) -> MonitorConfig:
        raw = json.loads(text)
        known = {f.name for f in fields(cls)}
        unknown = sorted(set(raw) - known)
        if unknown:
            raise ConfigError([f"unknown key {k!r}" for k in unknown])
        for k in ("spread", "levels"):
            if k in raw:
                raw[k] = tuple(raw[k])
        try:
            cfg = cls(**raw)
        except TypeError as e:  # missing required keys
            raise ConfigError([str(e)]) from e
        return cfg.validate()
