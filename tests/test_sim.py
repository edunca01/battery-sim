import hashlib
from dataclasses import dataclass
from pathlib import Path

import pytest
from conftest import HOUR, QUARTER, T0, a_spec

import battery_sim
from battery_sim import (
    DEGRADATION,
    Awards,
    BatterySpec,
    BatteryState,
    Infeasible,
    Interval,
    Line,
    Offers,
    Prices,
    Violation,
    run,
    step,
)
from battery_sim.markets import EnergyOnly

MARKET = EnergyOnly()
NOW = Interval(T0, QUARTER)


def test_discharging_for_an_interval_by_hand(spec: BatterySpec, state: BatteryState) -> None:
    # 40 MW for 15 min at $50: 10 MWh sold for $500, 10 / 0.9 MWh drawn, $50 of wear.
    after, lines = step(spec, state, Offers.schedule(NOW, 40.0), Prices(NOW, 50.0), MARKET)
    assert after.t == NOW.end
    assert after.soc_mwh == pytest.approx(100.0 - 10.0 / 0.9)
    assert (after.charged_mwh, after.discharged_mwh) == (0.0, 10.0)
    energy, wear = lines
    assert (energy.product, energy.kind, energy.quantity, energy.price) == (
        "energy",
        "energy",
        10.0,
        50.0,
    )
    assert energy.amount == 500.0
    assert (wear.product, wear.kind, wear.quantity, wear.price) == (
        "battery",
        DEGRADATION,
        10.0,
        5.0,
    )
    assert wear.amount == -50.0


def test_charging_for_an_interval_by_hand(spec: BatterySpec, state: BatteryState) -> None:
    # 40 MW for 15 min at $20: 10 MWh bought for $200, 9 MWh stored, no wear on charging.
    after, lines = step(spec, state, Offers.schedule(NOW, -40.0), Prices(NOW, 20.0), MARKET)
    assert after.soc_mwh == pytest.approx(109.0)
    assert (after.charged_mwh, after.discharged_mwh) == (10.0, 0.0)
    (energy,) = lines
    assert (energy.quantity, energy.amount) == (-10.0, -200.0)


def test_charging_at_a_negative_price_is_paid(spec: BatterySpec, state: BatteryState) -> None:
    _, (energy,) = step(spec, state, Offers.schedule(NOW, -40.0), Prices(NOW, -15.0), MARKET)
    assert energy.amount == 150.0


def test_an_idle_interval_moves_time_and_writes_nothing(
    spec: BatterySpec, state: BatteryState
) -> None:
    after, lines = step(spec, state, Offers.schedule(NOW, 0.0), Prices(NOW, 50.0), MARKET)
    assert (after.t, after.soc_mwh, lines) == (NOW.end, 100.0, ())


def test_no_wear_line_without_a_throughput_cost(state: BatteryState) -> None:
    spec = a_spec(throughput_cost_per_mwh=0.0)
    _, lines = step(spec, state, Offers.schedule(NOW, 40.0), Prices(NOW, 50.0), MARKET)
    assert [line.kind for line in lines] == ["energy"]


@pytest.mark.parametrize(
    ("soc", "mw", "rule"),
    [
        (100.0, 100.5, "discharge power"),
        (100.0, -100.5, "charge power"),
        (12.0, 40.0, "below its minimum"),
        (188.0, -40.0, "above its maximum"),
    ],
)
def test_an_award_the_battery_cannot_deliver_is_refused_not_reduced(
    spec: BatterySpec, soc: float, mw: float, rule: str
) -> None:
    state = BatteryState(t=T0, soc_mwh=soc)
    with pytest.raises(Infeasible, match=rule) as refused:
        step(spec, state, Offers.schedule(NOW, mw), Prices(NOW, 50.0), MARKET)
    assert refused.value.interval == NOW
    assert rule in refused.value.violations[0].rule


@pytest.mark.parametrize("soc", [47.3, 100.0 / 3, 163.7, 189.999])
def test_a_battery_driven_to_a_bound_lands_inside_it(spec: BatterySpec, soc: float) -> None:
    hour = Interval(T0, HOUR)
    state = BatteryState(t=T0, soc_mwh=soc)
    charge, discharge = spec.power_bounds(soc, 1.0)
    emptied, _ = step(spec, state, Offers.schedule(hour, discharge), Prices(hour, 50.0), MARKET)
    filled, _ = step(spec, state, Offers.schedule(hour, -charge), Prices(hour, 50.0), MARKET)
    assert spec.soc_min_mwh <= emptied.soc_mwh <= filled.soc_mwh <= spec.soc_max_mwh
    if discharge < spec.p_discharge_max_mw:
        assert emptied.soc_mwh == pytest.approx(spec.soc_min_mwh, abs=1e-9)
    if charge < spec.p_charge_max_mw:
        assert filled.soc_mwh == pytest.approx(spec.soc_max_mwh, abs=1e-9)


def test_inputs_that_do_not_line_up_with_the_state_are_an_error(
    spec: BatterySpec, state: BatteryState
) -> None:
    later = Interval(T0 + QUARTER, QUARTER)
    with pytest.raises(ValueError, match="a gap or an overlap"):
        step(spec, state, Offers.schedule(later, 1.0), Prices(later, 50.0), MARKET)
    with pytest.raises(ValueError, match="offers are for"):
        step(spec, state, Offers.schedule(later, 1.0), Prices(NOW, 50.0), MARKET)
    outside = BatteryState(t=T0, soc_mwh=195.0)
    with pytest.raises(ValueError, match="outside the battery"):
        step(spec, outside, Offers.schedule(NOW, 1.0), Prices(NOW, 50.0), MARKET)


def test_a_gap_in_a_run_is_an_error(spec: BatterySpec, state: BatteryState) -> None:
    prices = Prices.series(T0, QUARTER, [30.0, 40.0, 50.0])
    offers = Offers.schedules(T0, QUARTER, [1.0, 1.0, 1.0])
    with pytest.raises(ValueError, match="a gap or an overlap"):
        run(spec, state, [offers[0], offers[2]], [prices[0], prices[2]], MARKET)
    with pytest.raises(ValueError, match="2 intervals of offers against 3"):
        run(spec, state, offers[:2], prices, MARKET)


def a_day() -> tuple[list[Offers], list[Prices]]:
    """Charge four hours at night, hold, discharge three in the evening; hourly."""
    mw = [-20.0] * 4 + [0.0] * 13 + [45.0] * 3 + [0.0] * 4
    energy = [18.0, 15.5, 14.25, 16.0] + [30.0] * 13 + [95.0, 140.5, 88.0] + [35.0] * 4
    return Offers.schedules(T0, HOUR, mw), Prices.series(T0, HOUR, energy)


def test_a_fixed_schedule_settles(spec: BatterySpec, state: BatteryState) -> None:
    offers, prices = a_day()
    result = run(spec, state, offers, prices, MARKET)
    totals = result.summary()
    assert len(result.soc) == 24
    assert result.final.t == T0 + 24 * HOUR
    # 80 MWh bought stores 72; 135 MWh sold draws 150.
    assert result.soc[3] == pytest.approx(172.0)
    assert result.final.soc_mwh == pytest.approx(22.0)
    assert totals.market_revenue == pytest.approx(
        45.0 * (95.0 + 140.5 + 88.0) - 20.0 * (18.0 + 15.5 + 14.25 + 16.0)
    )
    assert totals.revenue_by_product == {"energy": totals.market_revenue}
    assert totals.degradation == pytest.approx(-135.0 * 5.0)
    assert (totals.charged_mwh, totals.discharged_mwh) == (80.0, 135.0)
    assert totals.equivalent_full_cycles == pytest.approx(150.0 / 180.0)


def test_an_empty_run_is_the_initial_state(spec: BatterySpec, state: BatteryState) -> None:
    result = run(spec, state, [], [], MARKET)
    assert (result.final, result.soc, result.ledger) == (state, (), ())
    assert result.summary().market_revenue == 0.0


def test_a_run_resumed_from_saved_state_is_the_same_run(
    spec: BatterySpec, state: BatteryState
) -> None:
    offers, prices = a_day()
    whole = run(spec, state, offers, prices, MARKET)
    for cut in (1, 7, 18, 23):
        first = run(spec, state, offers[:cut], prices[:cut], MARKET)
        saved = BatteryState.from_json(first.final.to_json())
        rest = run(spec, saved, offers[cut:], prices[cut:], MARKET)
        assert first.states + rest.states == whole.states
        assert first.ledger + rest.ledger == whole.ledger


def test_the_same_inputs_give_the_same_bytes_everywhere(
    spec: BatterySpec, state: BatteryState
) -> None:
    offers, prices = a_day()
    text = run(spec, state, offers, prices, MARKET).to_json()
    assert text == run(spec, state, offers, prices, MARKET).to_json()
    # Pinned: CI runs this on Linux, macOS and Windows. A change here changes a ledger for the
    # same inputs, which is at least a minor version.
    assert hashlib.sha256(text.encode()).hexdigest() == PINNED


def test_an_infeasible_interval_leaves_nothing_behind(spec: BatterySpec) -> None:
    state = BatteryState(t=T0, soc_mwh=12.0)
    offers = Offers.schedules(T0, QUARTER, [-10.0, 40.0])
    prices = Prices.series(T0, QUARTER, [20.0, 50.0])
    with pytest.raises(Infeasible) as refused:
        run(spec, state, offers, prices, MARKET)
    assert refused.value.interval.start == T0 + QUARTER
    assert state == BatteryState(t=T0, soc_mwh=12.0)


@dataclass(frozen=True)
class Capped:
    """A market the core has never seen: at most `cap_mw` either way, and a fee per MWh."""

    cap_mw: float
    fee_per_mwh: float

    def clear(self, offers: Offers, prices: Prices) -> Awards:
        return EnergyOnly().clear(offers, prices)

    def violations(
        self, spec: BatterySpec, state: BatteryState, awards: Awards, hours: float
    ) -> tuple[Violation, ...]:
        if abs(awards.energy_mw) > self.cap_mw:
            return (Violation("the market's cap (MW)", abs(awards.energy_mw), self.cap_mw),)
        return ()

    def power(self, awards: Awards, prices: Prices) -> float:
        return awards.energy_mw

    def curtail(
        self, spec: BatterySpec, state: BatteryState, awards: Awards, prices: Prices
    ) -> Awards:
        return Awards(min(max(awards.energy_mw, -self.cap_mw), self.cap_mw))

    def settle(self, awards: Awards, prices: Prices, position: Awards) -> tuple[Line, ...]:
        lines = EnergyOnly().settle(awards, prices, position)
        mwh = abs(awards.energy_mw) * prices.interval.hours
        fee = Line(
            start=prices.interval.start,
            hours=prices.interval.hours,
            product="energy",
            kind="fee",
            quantity=mwh,
            price=self.fee_per_mwh,
            amount=-(mwh * self.fee_per_mwh),
        )
        return (*lines, fee)


def test_the_core_follows_whatever_market_it_is_given(
    spec: BatterySpec, state: BatteryState
) -> None:
    market = Capped(cap_mw=30.0, fee_per_mwh=1.0)
    with pytest.raises(Infeasible, match="the market's cap"):
        step(spec, state, Offers.schedule(NOW, 40.0), Prices(NOW, 50.0), market)
    result = run(spec, state, [Offers.schedule(NOW, 20.0)], [Prices(NOW, 50.0)], market)
    assert [line.kind for line in result.ledger] == ["energy", "fee", DEGRADATION]
    assert result.summary().market_revenue == pytest.approx(5.0 * 50.0 - 5.0)
    assert result.summary().degradation == pytest.approx(-25.0)


def test_the_core_checks_what_a_market_curtails(spec: BatterySpec) -> None:
    # This market reduces to its own cap and no further: the battery still cannot deliver it.
    market = Capped(cap_mw=30.0, fee_per_mwh=1.0)
    low = BatteryState(t=T0, soc_mwh=12.0)
    with pytest.raises(Infeasible, match="below its minimum"):
        step(spec, low, Offers.schedule(NOW, 40.0), Prices(NOW, 50.0), market, policy="curtail")
    state = BatteryState(t=T0, soc_mwh=100.0)
    _, lines = step(
        spec, state, Offers.schedule(NOW, 40.0), Prices(NOW, 50.0), market, policy="curtail"
    )
    assert [line.kind for line in lines] == ["energy", "fee", "shortfall", DEGRADATION]


def test_the_core_names_no_market() -> None:
    core = Path(battery_sim.__file__).parent
    for module in core.glob("*.py"):
        assert "ercot" not in module.read_text().lower(), module.name


PINNED = "82d5a25d1025d1a00a3dead32456cff7d24048bc9941afa4fadee4595e1c2a6a"
