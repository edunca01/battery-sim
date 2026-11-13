"""The ledger: one line per (interval, product, kind), each carrying the quantity and price
that produced its amount."""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any

ENERGY = "energy"

# The one cost the library writes itself. It is a cost of using the battery, not cash from the
# market, and is never added to market revenue.
DEGRADATION = "degradation"

# Written when an award was reduced to what the battery could deliver. It records the part not
# delivered and carries no money: the award that remains is what the market lines settle.
SHORTFALL = "shortfall"


@dataclass(frozen=True, slots=True)
class Line:
    """`amount` is in $, positive when it is paid to the battery, and equals
    `quantity * price` (negated for a cost)."""

    start: datetime
    hours: float
    product: str
    kind: str
    quantity: float
    price: float
    amount: float

    def to_dict(self) -> dict[str, Any]:
        return {**asdict(self), "start": self.start.isoformat()}


@dataclass(frozen=True, slots=True)
class Summary:
    """A run's totals. Market revenue and degradation are reported side by side and never
    summed: whether a throughput cost belongs in a result is the reader's decision."""

    market_revenue: float
    degradation: float
    revenue_by_product: dict[str, float]
    charged_mwh: float
    discharged_mwh: float
    equivalent_full_cycles: float
    shortfalls: int  # ledger lines of kind `shortfall`: awards reduced under `curtail`


def market_revenue(ledger: Iterable[Line]) -> float:
    return math.fsum(line.amount for line in ledger if line.kind != DEGRADATION)


def revenue_by_product(ledger: Iterable[Line]) -> dict[str, float]:
    amounts: dict[str, list[float]] = {}
    for line in ledger:
        if line.kind != DEGRADATION:
            amounts.setdefault(line.product, []).append(line.amount)
    return {product: math.fsum(values) for product, values in sorted(amounts.items())}


def degradation(ledger: Iterable[Line]) -> float:
    return math.fsum(line.amount for line in ledger if line.kind == DEGRADATION)
