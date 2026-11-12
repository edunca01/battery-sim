"""ERCOT's real-time market after real-time co-optimization (RTC+B, live 2025-12-05): energy
and five ancillary services awarded together, in real time.

Every rule here is cited in `docs/MODEL.md` to ERCOT's Nodal Protocols. A day-ahead position
is financial: it changes no real-time award, and real time pays only the difference from it.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field

from battery_sim.battery import TOLERANCE_MWH, BatterySpec, BatteryState
from battery_sim.ledger import Line
from battery_sim.market import Violation
from battery_sim.markets.energy_only import energy_line, within_power_bounds
from battery_sim.offers import Awards, Offers, Prices, clear_energy, clear_reserves

REGUP, REGDN, RRS, ECRS, NSPIN = "REGUP", "REGDN", "RRS", "ECRS", "NSPIN"

# Capacity held to discharge more, and to charge more. The order is the order awards are kept
# in under `curtail`: the shortest duration first.
UP = (REGUP, RRS, ECRS, NSPIN)
DOWN = (REGDN,)
PRODUCTS = (*UP, *DOWN)

# Hours an award must be sustainable from stored energy: the qualification durations of Nodal
# Protocols 8.1.1.2.1.1(5), 8.1.1.2.1.2(10), 8.1.1.2.1.7(3) and 8.1.1.2.1.3(8).
QUALIFICATION_HOURS: Mapping[str, float] = {
    REGUP: 0.5,
    REGDN: 0.5,
    RRS: 0.5,
    ECRS: 1.0,
    NSPIN: 4.0,
}

CAPACITY = "capacity"
DEPLOYMENT = "deployment"

_TOLERANCE_MW = 1e-9


@dataclass(frozen=True, slots=True)
class ErcotRtcb:
    """Real-time energy and ancillary services for a price-taker.

    `duration_hours` is how long each service's award must be sustainable from stored energy.
    It defaults to the durations a battery is qualified against; the durations the dispatch
    engine itself applies are not printed in the Protocols, so they can be given here.
    """

    duration_hours: Mapping[str, float] = field(default_factory=lambda: dict(QUALIFICATION_HOURS))

    def __post_init__(self) -> None:
        object.__setattr__(self, "duration_hours", dict(self.duration_hours))
        if set(self.duration_hours) != set(PRODUCTS):
            raise ValueError(f"duration_hours needs exactly {sorted(PRODUCTS)}")
        for product, hours in self.duration_hours.items():
            if not (math.isfinite(hours) and hours > 0):
                raise ValueError(f"the duration of {product} must be positive, got {hours!r}")

    def clear(self, offers: Offers, prices: Prices) -> Awards:
        return Awards(
            energy_mw=clear_energy(offers, prices.energy),
            reserves=clear_reserves(offers, prices, PRODUCTS),
        )

    def power(self, awards: Awards, prices: Prices) -> float:
        return awards.energy_mw + math.fsum(
            _direction(product) * mw * prices.deployment.get(product, 0.0)
            for product, mw in awards.reserves.items()
        )

    def _sustained(self, awards: Awards, products: tuple[str, ...], hours: float) -> float:
        """MWh at the grid that holding `products` commits: each award for its duration, or
        for the interval when that is longer."""
        return math.fsum(
            awards.reserves.get(p, 0.0) * max(self.duration_hours[p], hours) for p in products
        )

    def violations(
        self, spec: BatterySpec, state: BatteryState, awards: Awards, hours: float
    ) -> tuple[Violation, ...]:
        p = awards.energy_mw
        up = p + math.fsum(awards.reserves.get(k, 0.0) for k in UP)
        down = -p + math.fsum(awards.reserves.get(k, 0.0) for k in DOWN)
        drawn = (max(p, 0.0) * hours + self._sustained(awards, UP, hours)) / spec.eta_discharge
        stored = (max(-p, 0.0) * hours + self._sustained(awards, DOWN, hours)) * spec.eta_charge
        checks = (
            ("upward power (MW)", up, spec.p_discharge_max_mw, _TOLERANCE_MW),
            ("downward power (MW)", down, spec.p_charge_max_mw, _TOLERANCE_MW),
            (
                "stored energy to sustain the upward awards (MWh)",
                drawn,
                state.soc_mwh - spec.soc_min_mwh,
                TOLERANCE_MWH,
            ),
            (
                "room to sustain the downward awards (MWh)",
                stored,
                spec.soc_max_mwh - state.soc_mwh,
                TOLERANCE_MWH,
            ),
        )
        return tuple(
            Violation(rule, value, limit)
            for rule, value, limit, tolerance in checks
            if value > limit + tolerance
        )

    def curtail(
        self, spec: BatterySpec, state: BatteryState, awards: Awards, prices: Prices
    ) -> Awards:
        """Energy is kept first, brought inside the battery's own bounds. Each service then
        keeps what the remaining power and stored energy allow, in the order of `UP` and
        `DOWN`."""
        hours = prices.interval.hours
        p = within_power_bounds(spec, state, awards.energy_mw, hours)
        upward = self._keep(
            awards,
            UP,
            hours,
            spec.p_discharge_max_mw - p,
            (state.soc_mwh - spec.soc_min_mwh) * spec.eta_discharge - max(p, 0.0) * hours,
        )
        downward = self._keep(
            awards,
            DOWN,
            hours,
            spec.p_charge_max_mw + p,
            (spec.soc_max_mwh - state.soc_mwh) / spec.eta_charge - max(-p, 0.0) * hours,
        )
        return Awards(energy_mw=p, reserves=upward | downward)

    def _keep(
        self, awards: Awards, products: tuple[str, ...], hours: float, mw: float, mwh: float
    ) -> dict[str, float]:
        """What each of `products` keeps, in order, of `mw` of power and `mwh` at the grid."""
        kept = {}
        for product in products:
            duration = max(self.duration_hours[product], hours)
            award = min(awards.reserves.get(product, 0.0), mw, mwh / duration)
            if award > 0:
                kept[product] = award
                mw -= award
                mwh -= award * duration
        return kept

    def settle(self, awards: Awards, prices: Prices, position: Awards) -> tuple[Line, ...]:
        start, hours = prices.interval.start, prices.interval.hours
        lines = list(energy_line(awards, prices, position))
        for product in position.reserves:
            if product not in PRODUCTS:
                raise ValueError(f"{product!r} in a position is not a product of this market")
        for product in PRODUCTS:
            mw = awards.reserves.get(product, 0.0)
            beyond = (mw - position.reserves.get(product, 0.0)) * hours
            if beyond != 0:
                if product not in prices.reserves:
                    raise ValueError(f"{product} is held in a position but has no realised price")
                price = prices.reserves[product]
                lines.append(Line(start, hours, product, CAPACITY, beyond, price, beyond * price))
            called = _direction(product) * mw * hours * prices.deployment.get(product, 0.0)
            if called != 0:
                lines.append(
                    Line(
                        start,
                        hours,
                        product,
                        DEPLOYMENT,
                        called,
                        prices.energy,
                        called * prices.energy,
                    )
                )
        return tuple(lines)


def _direction(product: str) -> float:
    return -1.0 if product in DOWN else 1.0
