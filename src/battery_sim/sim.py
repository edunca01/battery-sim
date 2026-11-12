"""The simulator: `step` settles one interval, `run` folds it over many."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass

from battery_sim.battery import TOLERANCE_MWH, BatterySpec, BatteryState
from battery_sim.ledger import (
    DEGRADATION,
    Line,
    Summary,
    degradation,
    market_revenue,
    revenue_by_product,
)
from battery_sim.market import Infeasible, Market, Violation
from battery_sim.offers import Offers, Prices

BATTERY = "battery"


def _battery_violations(spec: BatterySpec, p_mw: float, soc_mwh: float) -> tuple[Violation, ...]:
    found = []
    if p_mw > spec.p_discharge_max_mw:
        found.append(Violation("discharge power (MW)", p_mw, spec.p_discharge_max_mw))
    if -p_mw > spec.p_charge_max_mw:
        found.append(Violation("charge power (MW)", -p_mw, spec.p_charge_max_mw))
    if soc_mwh < spec.soc_min_mwh - TOLERANCE_MWH:
        found.append(Violation("stored energy below its minimum (MWh)", soc_mwh, spec.soc_min_mwh))
    if soc_mwh > spec.soc_max_mwh + TOLERANCE_MWH:
        found.append(Violation("stored energy above its maximum (MWh)", soc_mwh, spec.soc_max_mwh))
    return tuple(found)


def step(
    spec: BatterySpec, state: BatteryState, offers: Offers, prices: Prices, market: Market
) -> tuple[BatteryState, tuple[Line, ...]]:
    """Settle one interval: clear the offers at the realised prices, check the awards against
    the battery and the market, move the stored energy, and write the ledger lines.

    Pure: no clock, no I/O, no randomness. Raises `Infeasible` when the awards cannot be
    delivered, and `ValueError` when the inputs do not line up with the state.
    """
    interval = prices.interval
    if offers.interval != interval:
        raise ValueError(f"offers are for {offers.interval}, prices for {interval}")
    if interval.start != state.t:
        raise ValueError(
            f"the state stands at {state.t.isoformat()} but the interval starts at "
            f"{interval.start.isoformat()}: a gap or an overlap in the inputs"
        )
    low, high = spec.soc_min_mwh - TOLERANCE_MWH, spec.soc_max_mwh + TOLERANCE_MWH
    if not low <= state.soc_mwh <= high:
        raise ValueError(f"the state's stored energy {state.soc_mwh!r} is outside the battery")

    awards = market.clear(offers, prices)
    p_mw, hours = awards.energy_mw, interval.hours
    soc = spec.soc_after(state.soc_mwh, p_mw, hours)
    violations = _battery_violations(spec, p_mw, soc) + market.violations(
        spec, state, awards, hours
    )
    if violations:
        raise Infeasible(interval, violations)

    discharged = max(p_mw, 0.0) * hours
    charged = max(-p_mw, 0.0) * hours
    lines = market.settle(awards, prices)
    if discharged > 0 and spec.throughput_cost_per_mwh > 0:
        lines += (
            Line(
                start=interval.start,
                hours=hours,
                product=BATTERY,
                kind=DEGRADATION,
                quantity=discharged,
                price=spec.throughput_cost_per_mwh,
                amount=-(discharged * spec.throughput_cost_per_mwh),
            ),
        )
    after = BatteryState(
        t=interval.end,
        soc_mwh=min(max(soc, spec.soc_min_mwh), spec.soc_max_mwh),
        charged_mwh=state.charged_mwh + charged,
        discharged_mwh=state.discharged_mwh + discharged,
    )
    return after, lines


@dataclass(frozen=True, slots=True)
class Result:
    """A run: the battery, where it started, its state after every interval and the ledger."""

    spec: BatterySpec
    initial: BatteryState
    states: tuple[BatteryState, ...]
    ledger: tuple[Line, ...]

    @property
    def final(self) -> BatteryState:
        return self.states[-1] if self.states else self.initial

    @property
    def soc(self) -> tuple[float, ...]:
        """Stored energy (MWh) at the end of every interval."""
        return tuple(s.soc_mwh for s in self.states)

    def summary(self) -> Summary:
        discharged = self.final.discharged_mwh - self.initial.discharged_mwh
        return Summary(
            market_revenue=market_revenue(self.ledger),
            degradation=degradation(self.ledger),
            revenue_by_product=revenue_by_product(self.ledger),
            charged_mwh=self.final.charged_mwh - self.initial.charged_mwh,
            discharged_mwh=discharged,
            equivalent_full_cycles=discharged / self.spec.eta_discharge / self.spec.usable_mwh,
        )

    def to_json(self) -> str:
        """The whole run as text: the same inputs give the same bytes, on any platform."""
        return json.dumps(
            {
                "spec": self.spec.to_dict(),
                "initial": self.initial.to_dict(),
                "states": [s.to_dict() for s in self.states],
                "ledger": [line.to_dict() for line in self.ledger],
            },
            sort_keys=True,
        )


def run(
    spec: BatterySpec,
    state: BatteryState,
    offers: Sequence[Offers],
    prices: Sequence[Prices],
    market: Market,
) -> Result:
    """`step` over consecutive intervals. Stopping anywhere and running the rest from the last
    state gives the same states and the same ledger."""
    if len(offers) != len(prices):
        raise ValueError(f"{len(offers)} intervals of offers against {len(prices)} of prices")
    initial = state
    states: list[BatteryState] = []
    ledger: list[Line] = []
    for interval_offers, interval_prices in zip(offers, prices, strict=True):
        state, lines = step(spec, state, interval_offers, interval_prices, market)
        states.append(state)
        ledger.extend(lines)
    return Result(spec=spec, initial=initial, states=tuple(states), ledger=tuple(ledger))
