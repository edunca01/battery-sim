"""What is submitted for an interval (offers), what was then realised (prices), and what a
price-taker is awarded (clearing).

Energy is offered and bid in $/MWh. A reserve is capacity held ready, offered in $/MW per
hour; which reserves exist and what holding one requires is the market's business.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from battery_sim.intervals import Interval


@dataclass(frozen=True, slots=True)
class Segment:
    """`mw` offered or bid at `price`. An infinite price means "at any price"."""

    price: float
    mw: float

    def __post_init__(self) -> None:
        if math.isnan(self.price):
            raise ValueError("a segment's price must be a number")
        if not (math.isfinite(self.mw) and self.mw > 0):
            raise ValueError(f"a segment's mw must be positive and finite, got {self.mw!r}")


@dataclass(frozen=True, slots=True)
class Awards:
    """What cleared. `energy_mw` is the base point: positive discharges, negative charges.
    `reserves` is the MW held for each reserve product awarded."""

    energy_mw: float
    reserves: Mapping[str, float] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "reserves", dict(self.reserves))
        if not math.isfinite(self.energy_mw):
            raise ValueError(f"an awarded power must be finite, got {self.energy_mw!r}")
        for product, mw in self.reserves.items():
            if not (math.isfinite(mw) and mw >= 0):
                raise ValueError(f"an award of {product} must not be negative, got {mw!r}")


@dataclass(frozen=True, slots=True)
class Offers:
    """One interval's offers: `sell` energy to discharge, `buy` energy to charge, and
    `reserves`, the capacity offered for each reserve product.

    `position` is what was already sold for this interval in an earlier market (day-ahead):
    it changes no award, only what the awards are settled against.

    Every bid to buy must be priced below every offer to sell, so no price clears both and the
    battery is never asked to charge and discharge in one interval.
    """

    interval: Interval
    sell: tuple[Segment, ...] = ()
    buy: tuple[Segment, ...] = ()
    reserves: Mapping[str, tuple[Segment, ...]] = field(default_factory=dict)
    position: Awards = field(default_factory=lambda: Awards(0.0))

    def __post_init__(self) -> None:
        object.__setattr__(self, "reserves", {k: tuple(v) for k, v in self.reserves.items()})
        if self.sell and self.buy:
            highest_bid = max(s.price for s in self.buy)
            lowest_offer = min(s.price for s in self.sell)
            if highest_bid >= lowest_offer:
                raise ValueError(
                    f"bids to buy (up to {highest_bid}) must be priced below offers to sell "
                    f"(from {lowest_offer})"
                )

    @classmethod
    def schedule(
        cls, interval: Interval, mw: float, reserves: Mapping[str, float] | None = None
    ) -> Offers:
        """A fixed schedule: `mw` (positive discharges, negative charges) and each reserve's
        MW, all at any price."""
        if not math.isfinite(mw):
            raise ValueError(f"a scheduled power must be finite, got {mw!r}")
        held = {k: (Segment(-math.inf, v),) for k, v in (reserves or {}).items() if v != 0}
        if mw > 0:
            return cls(interval, sell=(Segment(-math.inf, mw),), reserves=held)
        if mw < 0:
            return cls(interval, buy=(Segment(math.inf, -mw),), reserves=held)
        return cls(interval, reserves=held)

    @classmethod
    def schedules(cls, start: datetime, length: timedelta, mw: Sequence[float]) -> list[Offers]:
        """A fixed energy schedule over consecutive intervals of one length."""
        return [
            cls.schedule(i, p)
            for i, p in zip(Interval.sequence(start, length, len(mw)), mw, strict=True)
        ]


@dataclass(frozen=True, slots=True)
class Prices:
    """What was realised for one interval.

    `energy` is in $/MWh. `reserves` is the price paid for holding each reserve, in $/MW per
    hour. `deployment` is the share (0 to 1) of each reserve award that was called as energy
    during the interval; a product not named was not called.
    """

    interval: Interval
    energy: float
    reserves: Mapping[str, float] = field(default_factory=dict)
    deployment: Mapping[str, float] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "reserves", dict(self.reserves))
        object.__setattr__(self, "deployment", dict(self.deployment))
        if not math.isfinite(self.energy):
            raise ValueError(f"an energy price must be finite, got {self.energy!r}")
        for product, price in self.reserves.items():
            if not math.isfinite(price):
                raise ValueError(f"the price of {product} must be finite, got {price!r}")
        for product, share in self.deployment.items():
            if not 0 <= share <= 1:
                raise ValueError(f"the deployed share of {product} must be in [0, 1]: {share!r}")

    @classmethod
    def series(cls, start: datetime, length: timedelta, energy: Sequence[float]) -> list[Prices]:
        """Energy prices over consecutive intervals of one length."""
        return [
            cls(i, p)
            for i, p in zip(Interval.sequence(start, length, len(energy)), energy, strict=True)
        ]


def clear_energy(offers: Offers, price: float) -> float:
    """Net power awarded to a price-taker: every offer to sell priced at or below the realised
    price, less every bid to buy priced at or above it. An exact tie is awarded."""
    sold = math.fsum(s.mw for s in offers.sell if s.price <= price)
    bought = math.fsum(s.mw for s in offers.buy if s.price >= price)
    return sold - bought


def clear_reserves(offers: Offers, prices: Prices, products: Sequence[str]) -> dict[str, float]:
    """MW awarded for each reserve offered: every segment priced at or below the realised
    price of its product. A product the market does not have, or one offered with no realised
    price, is an error: nothing is assumed."""
    awarded = {}
    for product, segments in offers.reserves.items():
        if product not in products:
            raise ValueError(f"{product!r} is not a product of this market ({', '.join(products)})")
        if product not in prices.reserves:
            raise ValueError(f"{product} is offered but has no realised price")
        mw = math.fsum(s.mw for s in segments if s.price <= prices.reserves[product])
        if mw > 0:
            awarded[product] = mw
    return awarded
