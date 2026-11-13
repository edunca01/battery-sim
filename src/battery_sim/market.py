"""What a market must provide. The simulator's core knows a battery and this protocol and
nothing else: every market rule lives in an implementation under `battery_sim.markets`."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from battery_sim.battery import BatterySpec, BatteryState
from battery_sim.intervals import Interval
from battery_sim.ledger import Line
from battery_sim.offers import Awards, Offers, Prices


@dataclass(frozen=True, slots=True)
class Violation:
    """One broken rule: what was needed (`value`) against what there was (`limit`)."""

    rule: str
    value: float
    limit: float

    def __str__(self) -> str:
        return f"{self.rule}: {self.value!r} against a limit of {self.limit!r}"


class Infeasible(Exception):  # noqa: N818  (the name the specification uses)
    """The awards for an interval cannot be delivered by the battery in its state. Raised, and
    the state left as it was: an infeasible award is never silently reduced."""

    def __init__(self, interval: Interval, violations: tuple[Violation, ...]) -> None:
        self.interval = interval
        self.violations = violations
        super().__init__(
            f"infeasible at {interval.start.isoformat()}: " + "; ".join(map(str, violations))
        )


class Market(Protocol):
    """Clearing, the market's own feasibility rules and settlement for one interval."""

    def clear(self, offers: Offers, prices: Prices) -> Awards:
        """What a price-taker's offers are awarded at the realised prices."""
        ...

    def power(self, awards: Awards, prices: Prices) -> float:
        """The net grid power the awards result in (MW, positive discharging): the base point
        and whatever energy the market called from the reserves held."""
        ...

    def violations(
        self, spec: BatterySpec, state: BatteryState, awards: Awards, hours: float
    ) -> tuple[Violation, ...]:
        """Rules of this market the awards break, beyond the battery's own limits."""
        ...

    def curtail(
        self, spec: BatterySpec, state: BatteryState, awards: Awards, prices: Prices
    ) -> Awards:
        """The awards reduced, in the market's stated order, to what the battery can deliver.
        Never more of anything than was awarded."""
        ...

    def settle(self, awards: Awards, prices: Prices, position: Awards) -> tuple[Line, ...]:
        """The ledger lines the awards earn at the realised prices, settled against what was
        already sold for the interval (`position`): only the difference is paid here."""
        ...
