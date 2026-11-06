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

import contextlib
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
            # bool is an int, but True is not a width or an SLO (review C22)
            if not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v):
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

        def number(v: object) -> bool:
            return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)

        try:
            lv = tuple(self.levels)
        except TypeError:
            lv = ()
        if not lv or not all(number(p) for p in lv):
            out.append(f"levels must be a non-empty sequence of numbers, got {self.levels!r}")
            lv = ()
        elif any(not (0 < p < 1) for p in lv) or any(b <= a for a, b in pairwise(lv)):
            out.append("levels must be strictly increasing and inside (0, 1)")
        pair: tuple[object, ...] = ()
        with contextlib.suppress(TypeError):
            pair = tuple(self.spread)
        lo: float | None = None
        hi: float | None = None
        if len(pair) != 2:
            out.append(f"spread must be a pair of levels, got {self.spread!r}")
        elif not (number(pair[0]) and number(pair[1])):
            out.append(f"spread levels must be numbers, got {self.spread!r}")
        else:
            lo, hi = float(pair[0]), float(pair[1])  # type: ignore[arg-type]
            if not lo < hi:
                out.append("spread levels must satisfy lo < hi")
        if not number(self.p_level):
            out.append(f"p_level must be a number, got {self.p_level!r}")
        if lv:
            for p in (self.p_level, lo, hi):
                if p is not None and number(p) and p not in lv:
                    out.append(f"level {p} is used but not tracked (levels={lv})")
        if self.label_delay is not None and (
            not isinstance(self.label_delay, int)
            or isinstance(self.label_delay, bool)
            or not isinstance(self.horizon, int)
            or self.label_delay < self.horizon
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
        try:
            raw = json.loads(text)
        except json.JSONDecodeError as e:
            raise ConfigError([f"not JSON: {e}"]) from e
        if not isinstance(raw, dict):
            raise ConfigError(["a configuration must be a JSON object"])
        known = {f.name for f in fields(cls)}
        unknown = sorted(set(raw) - known)
        if unknown:
            raise ConfigError([f"unknown key {k!r}" for k in unknown])
        for k in ("spread", "levels"):
            if k in raw and isinstance(raw[k], list):
                raw[k] = tuple(raw[k])
        try:
            cfg = cls(**raw)
        except TypeError as e:  # missing required keys
            raise ConfigError([str(e)]) from e
        return cfg.validate()
