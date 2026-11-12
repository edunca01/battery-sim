"""The simplest market: energy at one price per interval, and no rule of its own."""

from __future__ import annotations

from dataclasses import dataclass

from battery_sim.battery import BatterySpec, BatteryState
from battery_sim.ledger import Line
from battery_sim.market import Violation
from battery_sim.offers import Awards, Offers, Prices, clear_energy

ENERGY = "energy"


@dataclass(frozen=True, slots=True)
class EnergyOnly:
    """Energy sold and bought at the interval's realised price."""

    def clear(self, offers: Offers, prices: Prices) -> Awards:
        return Awards(energy_mw=clear_energy(offers, prices.energy))

    def violations(
        self, spec: BatterySpec, state: BatteryState, awards: Awards, hours: float
    ) -> tuple[Violation, ...]:
        return ()

    def settle(self, awards: Awards, prices: Prices) -> tuple[Line, ...]:
        if awards.energy_mw == 0:
            return ()
        mwh = awards.energy_mw * prices.interval.hours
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
