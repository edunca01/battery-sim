"""What is submitted for an interval (offers), what was then realised (prices), and what a
price-taker is awarded (clearing)."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from battery_sim.intervals import Interval


@dataclass(frozen=True, slots=True)
class Segment:
    """`mw` offered or bid at `price_per_mwh`. An infinite price means "at any price"."""

    price_per_mwh: float
    mw: float

    def __post_init__(self) -> None:
        if math.isnan(self.price_per_mwh):
            raise ValueError("a segment's price must be a number")
        if not (math.isfinite(self.mw) and self.mw > 0):
            raise ValueError(f"a segment's mw must be positive and finite, got {self.mw!r}")


@dataclass(frozen=True, slots=True)
class Offers:
    """One interval's energy offers: `sell` to discharge, `buy` to charge.

    Every bid to buy must be priced below every offer to sell, so no price clears both and the
    battery is never asked to charge and discharge in one interval.
    """

    interval: Interval
    sell: tuple[Segment, ...] = ()
    buy: tuple[Segment, ...] = ()

    def __post_init__(self) -> None:
        if self.sell and self.buy:
            highest_bid = max(s.price_per_mwh for s in self.buy)
            lowest_offer = min(s.price_per_mwh for s in self.sell)
            if highest_bid >= lowest_offer:
                raise ValueError(
                    f"bids to buy (up to {highest_bid}) must be priced below offers to sell "
                    f"(from {lowest_offer})"
                )

    @classmethod
    def schedule(cls, interval: Interval, mw: float) -> Offers:
        """A fixed schedule: `mw` (positive discharges, negative charges) at any price."""
        if not math.isfinite(mw):
            raise ValueError(f"a scheduled power must be finite, got {mw!r}")
        if mw > 0:
            return cls(interval, sell=(Segment(-math.inf, mw),))
        if mw < 0:
            return cls(interval, buy=(Segment(math.inf, -mw),))
        return cls(interval)

    @classmethod
    def schedules(cls, start: datetime, length: timedelta, mw: Sequence[float]) -> list[Offers]:
        """A fixed schedule over consecutive intervals of one length."""
        return [
            cls.schedule(i, p)
            for i, p in zip(Interval.sequence(start, length, len(mw)), mw, strict=True)
        ]


@dataclass(frozen=True, slots=True)
class Prices:
    """The prices realised for one interval. `energy` is in $/MWh."""

    interval: Interval
    energy: float

    def __post_init__(self) -> None:
        if not math.isfinite(self.energy):
            raise ValueError(f"an energy price must be finite, got {self.energy!r}")

    @classmethod
    def series(cls, start: datetime, length: timedelta, energy: Sequence[float]) -> list[Prices]:
        """Prices over consecutive intervals of one length."""
        return [
            cls(i, p)
            for i, p in zip(Interval.sequence(start, length, len(energy)), energy, strict=True)
        ]


@dataclass(frozen=True, slots=True)
class Awards:
    """What cleared. `energy_mw` is the net grid power: positive discharges, negative charges."""

    energy_mw: float


def clear_energy(offers: Offers, price_per_mwh: float) -> float:
    """Net power awarded to a price-taker: every offer to sell priced at or below the realised
    price, less every bid to buy priced at or above it. An exact tie is awarded."""
    sold = math.fsum(s.mw for s in offers.sell if s.price_per_mwh <= price_per_mwh)
    bought = math.fsum(s.mw for s in offers.buy if s.price_per_mwh >= price_per_mwh)
    return sold - bought
