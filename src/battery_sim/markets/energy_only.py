"""The simplest market: energy at one price per interval, and no rule of its own."""

from __future__ import annotations

from dataclasses import dataclass

from battery_sim.battery import BatterySpec, BatteryState
from battery_sim.ledger import ENERGY, Line
from battery_sim.market import Violation
from battery_sim.offers import Awards, Offers, Prices, clear_energy, clear_reserves


def energy_line(awards: Awards, prices: Prices, position: Awards) -> tuple[Line, ...]:
    """The base point's energy beyond the position, at the interval's price; nothing when
    there is no difference."""
    mwh = (awards.energy_mw - position.energy_mw) * prices.interval.hours
    if mwh == 0:
        return ()
    return (
        Line(
            start=prices.interval.start,
            hours=prices.interval.hours,
            product=ENERGY,
            kind=ENERGY,
            quantity=mwh,
            price=prices.energy,
            amount=mwh * prices.energy,
        ),
    )


def within_power_bounds(spec: BatterySpec, state: BatteryState, mw: float, hours: float) -> float:
    """`mw` brought inside what the battery can charge and discharge for `hours`."""
    charge, discharge = spec.power_bounds(state.soc_mwh, hours)
    return min(max(mw, -charge), discharge)


@dataclass(frozen=True, slots=True)
class EnergyOnly:
    """Energy sold and bought at the interval's realised price. It has no reserves: offering
    one is an error."""

    def clear(self, offers: Offers, prices: Prices) -> Awards:
        clear_reserves(offers, prices, ())
        return Awards(energy_mw=clear_energy(offers, prices.energy))

    def power(self, awards: Awards, prices: Prices) -> float:
        return awards.energy_mw

    def violations(
        self, spec: BatterySpec, state: BatteryState, awards: Awards, hours: float
    ) -> tuple[Violation, ...]:
        return ()

    def curtail(
        self, spec: BatterySpec, state: BatteryState, awards: Awards, prices: Prices
    ) -> Awards:
        return Awards(within_power_bounds(spec, state, awards.energy_mw, prices.interval.hours))

    def settle(self, awards: Awards, prices: Prices, position: Awards) -> tuple[Line, ...]:
        if position.reserves:
            raise ValueError("this market has no reserves: a position cannot hold one")
        return energy_line(awards, prices, position)
