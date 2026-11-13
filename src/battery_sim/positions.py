"""Two settlements: what is sold in an earlier market (day-ahead) is paid there, and the later
market (real time) pays only the difference from it.

A position is financial. It reserves nothing in the battery and changes no later award: a
position the battery does not then deliver is bought back at the later market's price.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace

from battery_sim.intervals import Interval
from battery_sim.ledger import Line
from battery_sim.market import Market
from battery_sim.offers import Awards, Offers, Prices

DAY_AHEAD = "day-ahead"


@dataclass(frozen=True, slots=True)
class Position:
    """What was sold for `interval` in the earlier market."""

    interval: Interval
    awards: Awards


def day_ahead(
    offers: Sequence[Offers], prices: Sequence[Prices], market: Market
) -> tuple[tuple[Position, ...], tuple[Line, ...]]:
    """Clear each interval's offers at the earlier market's prices. Returns the positions
    taken and their ledger lines, whose kinds are the market's own prefixed with `day-ahead`.

    No battery is involved: nothing is checked against stored energy and nothing is deployed.
    """
    if len(offers) != len(prices):
        raise ValueError(f"{len(offers)} intervals of offers against {len(prices)} of prices")
    nothing = Awards(0.0)
    positions: list[Position] = []
    lines: list[Line] = []
    for interval_offers, interval_prices in zip(offers, prices, strict=True):
        if interval_offers.interval != interval_prices.interval:
            raise ValueError(
                f"offers are for {interval_offers.interval}, prices for {interval_prices.interval}"
            )
        if interval_prices.deployment:
            raise ValueError("nothing is deployed day-ahead: give no deployment shares")
        awards = market.clear(interval_offers, interval_prices)
        positions.append(Position(interval_offers.interval, awards))
        lines.extend(
            replace(line, kind=f"{DAY_AHEAD} {line.kind}")
            for line in market.settle(awards, interval_prices, nothing)
        )
    return tuple(positions), tuple(lines)


def with_positions(offers: Sequence[Offers], positions: Sequence[Position]) -> list[Offers]:
    """Each interval's offers carrying the position that covers it: an hourly position applies
    to every shorter interval inside its hour. An interval no position covers has none; one
    that straddles a position's edge, or that two positions cover, is an error."""
    carried = []
    for interval_offers in offers:
        interval = interval_offers.interval
        covering = [
            p
            for p in positions
            if p.interval.start < interval.end and interval.start < p.interval.end
        ]
        if len(covering) > 1:
            raise ValueError(f"more than one position overlaps {interval}")
        if covering and not (
            covering[0].interval.start <= interval.start
            and interval.end <= covering[0].interval.end
        ):
            raise ValueError(f"{interval} straddles the edge of the position it overlaps")
        awards = covering[0].awards if covering else Awards(0.0)
        carried.append(replace(interval_offers, position=awards))
    return carried
