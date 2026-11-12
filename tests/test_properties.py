"""Properties that hold for any battery, any prices and any schedule the battery can follow."""

import math
from datetime import timedelta

import pytest
from conftest import T0
from hypothesis import given, settings
from hypothesis import strategies as st

from battery_sim import (
    DEGRADATION,
    TOLERANCE_MWH,
    BatterySpec,
    BatteryState,
    Infeasible,
    Interval,
    Offers,
    Prices,
    run,
    step,
)
from battery_sim.markets import EnergyOnly

MARKET = EnergyOnly()
LENGTHS = st.sampled_from([timedelta(minutes=m) for m in (5, 15, 60)])


@st.composite
def specs(draw: st.DrawFn) -> BatterySpec:
    e_max = draw(st.floats(1.0, 2000.0))
    return BatterySpec(
        p_discharge_max_mw=draw(st.floats(1.0, 500.0)),
        p_charge_max_mw=draw(st.floats(1.0, 500.0)),
        e_max_mwh=e_max,
        soc_min_mwh=e_max * draw(st.floats(0.0, 0.4)),
        soc_max_mwh=e_max * draw(st.floats(0.6, 1.0)),
        eta_charge=draw(st.floats(0.5, 1.0)),
        eta_discharge=draw(st.floats(0.5, 1.0)),
        throughput_cost_per_mwh=draw(st.floats(0.0, 50.0)),
    )


Case = tuple[BatterySpec, BatteryState, list[Offers], list[Prices]]


@st.composite
def cases(draw: st.DrawFn) -> Case:
    """A battery, a starting state and a schedule it can follow: each interval's power is a
    drawn share of what `power_bounds` allows from the state reached so far."""
    spec = draw(specs())
    share = draw(st.floats(0.0, 1.0))
    state = BatteryState(t=T0, soc_mwh=spec.soc_min_mwh + share * spec.usable_mwh)
    length = draw(LENGTHS)
    steps = draw(st.lists(st.tuples(st.floats(-1.0, 1.0), st.floats(-250.0, 5000.0)), max_size=40))
    offers, prices, now = [], [], state
    for interval, (fraction, price) in zip(
        Interval.sequence(T0, length, len(steps)), steps, strict=True
    ):
        charge, discharge = spec.power_bounds(now.soc_mwh, interval.hours)
        mw = fraction * discharge if fraction > 0 else fraction * charge
        offers.append(Offers.schedule(interval, mw))
        prices.append(Prices(interval, price))
        now, _ = step(spec, now, offers[-1], prices[-1], MARKET)
    return spec, state, offers, prices


@given(cases())
def test_stored_energy_stays_inside_the_battery(case: Case) -> None:
    spec, state, offers, prices = case
    for soc in run(spec, state, offers, prices, MARKET).soc:
        assert spec.soc_min_mwh <= soc <= spec.soc_max_mwh


@given(cases())
def test_energy_is_conserved_through_the_efficiencies(case: Case) -> None:
    spec, state, offers, prices = case
    final = run(spec, state, offers, prices, MARKET).final
    stored = final.charged_mwh * spec.eta_charge - final.discharged_mwh / spec.eta_discharge
    # Landing on a bound may move stored energy by up to the tolerance, once per interval.
    slack = len(prices) * TOLERANCE_MWH + 1e-9 * spec.e_max_mwh
    assert final.soc_mwh - state.soc_mwh == pytest.approx(stored, abs=slack)


@given(cases())
def test_the_ledger_is_the_awards_times_the_prices(case: Case) -> None:
    spec, state, offers, prices = case
    result = run(spec, state, offers, prices, MARKET)
    awarded = [MARKET.clear(o, p).energy_mw for o, p in zip(offers, prices, strict=True)]
    revenue = math.fsum(
        mw * p.interval.hours * p.energy for mw, p in zip(awarded, prices, strict=True)
    )
    sold = math.fsum(max(mw, 0.0) * p.interval.hours for mw, p in zip(awarded, prices, strict=True))
    totals = result.summary()
    assert totals.market_revenue == pytest.approx(revenue, rel=1e-9, abs=1e-6)
    assert totals.degradation == pytest.approx(
        -sold * spec.throughput_cost_per_mwh, rel=1e-9, abs=1e-6
    )
    assert totals.discharged_mwh == pytest.approx(sold, rel=1e-9, abs=1e-9)
    for line in result.ledger:
        sign = -1.0 if line.kind == DEGRADATION else 1.0
        assert line.amount == sign * line.quantity * line.price


@given(cases(), st.data())
def test_a_run_split_anywhere_is_the_same_run(case: Case, data: st.DataObject) -> None:
    spec, state, offers, prices = case
    cut = data.draw(st.integers(0, len(prices)))
    whole = run(spec, state, offers, prices, MARKET)
    first = run(spec, state, offers[:cut], prices[:cut], MARKET)
    saved = BatteryState.from_json(first.final.to_json())
    rest = run(spec, saved, offers[cut:], prices[cut:], MARKET)
    assert first.states + rest.states == whole.states
    assert first.ledger + rest.ledger == whole.ledger


@settings(max_examples=200)
@given(specs(), st.floats(0.0, 1.0), LENGTHS, st.floats(1.001, 3.0), st.booleans())
def test_more_than_the_battery_can_do_is_always_refused(
    spec: BatterySpec, share: float, length: timedelta, excess: float, discharging: bool
) -> None:
    interval = Interval(T0, length)
    state = BatteryState(t=T0, soc_mwh=spec.soc_min_mwh + share * spec.usable_mwh)
    charge, discharge = spec.power_bounds(state.soc_mwh, interval.hours)
    # Past the bound by at least 0.1 % and by more than the tolerance is worth in power.
    margin = 2 * TOLERANCE_MWH / interval.hours / min(spec.eta_charge, spec.eta_discharge)
    mw = discharge * excess + margin if discharging else -(charge * excess + margin)
    with pytest.raises(Infeasible):
        step(spec, state, Offers.schedule(interval, mw), Prices(interval, 30.0), MARKET)
