"""The battery: what it is (`BatterySpec`), where it stands (`BatteryState`), and how stored
energy moves with power at the point of interconnection.

Power is positive when discharging to the grid, in MW at the point of interconnection. Energy
is in MWh. Stored energy is measured inside the battery, so charging stores less than was
bought and discharging draws more than was sold.
"""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass, fields
from datetime import datetime
from typing import Any, Self

from battery_sim.intervals import require_utc

# Stored energy within this distance of a bound is on the bound. Floating-point arithmetic
# leaves a battery driven exactly to a limit a rounding error to either side of it; anything
# further out is a violation and is never absorbed.
TOLERANCE_MWH = 1e-9


def _floats(obj: object, names: tuple[str, ...]) -> None:
    """Store each named field as a finite float (frozen dataclasses: via object.__setattr__)."""
    for name in names:
        value = getattr(obj, name)
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise ValueError(f"{name} must be a number, got {value!r}")
        if not math.isfinite(value):
            raise ValueError(f"{name} must be finite, got {value!r}")
        object.__setattr__(obj, name, float(value))


def _from_dict[T](cls: type[T], data: dict[str, Any]) -> T:
    known = {f.name for f in fields(cls)}  # type: ignore[arg-type]
    if set(data) != known:
        raise ValueError(f"{cls.__name__} needs exactly {sorted(known)}, got {sorted(data)}")
    return cls(**data)


@dataclass(frozen=True, slots=True, kw_only=True)
class BatterySpec:
    """A battery's limits. Validated on construction and immutable."""

    p_discharge_max_mw: float
    p_charge_max_mw: float
    e_max_mwh: float
    soc_min_mwh: float
    soc_max_mwh: float
    eta_charge: float
    eta_discharge: float
    throughput_cost_per_mwh: float

    def __post_init__(self) -> None:
        _floats(self, tuple(f.name for f in fields(self)))
        if self.p_discharge_max_mw <= 0 or self.p_charge_max_mw <= 0:
            raise ValueError("p_discharge_max_mw and p_charge_max_mw must be positive")
        if self.e_max_mwh <= 0:
            raise ValueError("e_max_mwh must be positive")
        if not 0 <= self.soc_min_mwh < self.soc_max_mwh <= self.e_max_mwh:
            raise ValueError("need 0 <= soc_min_mwh < soc_max_mwh <= e_max_mwh")
        if not (0 < self.eta_charge <= 1 and 0 < self.eta_discharge <= 1):
            raise ValueError("eta_charge and eta_discharge must be in (0, 1]")
        if self.throughput_cost_per_mwh < 0:
            raise ValueError("throughput_cost_per_mwh must not be negative")

    @property
    def usable_mwh(self) -> float:
        return self.soc_max_mwh - self.soc_min_mwh

    def soc_after(self, soc_mwh: float, p_mw: float, hours: float) -> float:
        """Stored energy after holding net grid power `p_mw` for `hours`. No bound is applied."""
        if p_mw > 0:
            return soc_mwh - p_mw * hours / self.eta_discharge
        return soc_mwh - p_mw * hours * self.eta_charge

    def power_bounds(self, soc_mwh: float, hours: float) -> tuple[float, float]:
        """The most the battery can charge and discharge (both in MW, both non-negative) for
        `hours` from `soc_mwh`: the power limits, and the energy the bounds leave room for."""
        charge = (self.soc_max_mwh - soc_mwh) / (hours * self.eta_charge)
        discharge = (soc_mwh - self.soc_min_mwh) * self.eta_discharge / hours
        return (
            max(0.0, min(self.p_charge_max_mw, charge)),
            max(0.0, min(self.p_discharge_max_mw, discharge)),
        )

    def to_dict(self) -> dict[str, float]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        return _from_dict(cls, data)

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=True)

    @classmethod
    def from_json(cls, text: str) -> Self:
        return cls.from_dict(json.loads(text))


@dataclass(frozen=True, slots=True, kw_only=True)
class BatteryState:
    """Everything a run needs to continue: saved between any two intervals and loaded again,
    it gives the same results as a run that never stopped."""

    t: datetime
    soc_mwh: float
    charged_mwh: float = 0.0  # cumulative, bought at the point of interconnection
    discharged_mwh: float = 0.0  # cumulative, sold at the point of interconnection

    def __post_init__(self) -> None:
        require_utc(self.t, "a state's time")
        _floats(self, ("soc_mwh", "charged_mwh", "discharged_mwh"))
        if self.soc_mwh < 0 or self.charged_mwh < 0 or self.discharged_mwh < 0:
            raise ValueError("soc_mwh, charged_mwh and discharged_mwh must not be negative")

    def to_dict(self) -> dict[str, Any]:
        return {**asdict(self), "t": self.t.isoformat()}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        if not isinstance(data.get("t"), str):
            raise ValueError("a state's t must be an ISO 8601 string")
        return _from_dict(cls, {**data, "t": datetime.fromisoformat(data["t"])})

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=True)

    @classmethod
    def from_json(cls, text: str) -> Self:
        return cls.from_dict(json.loads(text))
