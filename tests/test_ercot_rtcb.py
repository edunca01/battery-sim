"""ERCOT real-time energy and ancillary services: worked intervals, each feasibility rule under
both policies, and properties that hold for any battery and any awards."""

import hashlib
import math

import pytest
from conftest import HOUR, QUARTER, T0
from hypothesis import given
from hypothesis import strategies as st
from test_properties import LENGTHS, specs

from battery_sim import (
    DEGRADATION,
    SHORTFALL,
    Awards,
    BatterySpec,
    BatteryState,
    Infeasible,
    Interval,
    Offers,
    Prices,
    Segment,
    run,
    step,
)
from battery_sim.markets import EnergyOnly, ErcotRtcb
from battery_sim.markets.ercot_rtcb import PRODUCTS, QUALIFICATION_HOURS

MARKET = ErcotRtcb()
NOW = Interval(T0, QUARTER)
MCPC = {"REGUP": 8.0, "REGDN": 4.0, "RRS": 5.0, "ECRS": 6.0, "NSPIN": 3.0}


def at(soc: float) -> BatteryState:
    return BatteryState(t=T0, soc_mwh=soc)


def test_an_interval_of_energy_and_services_by_hand(spec: BatterySpec, state: BatteryState) -> None:
    # 20 MW of energy at $50, 30 MW of Reg-Up, 20 MW of ECRS and 10 MW of Reg-Down for 15 min.
    # A fifth of the Reg-Up and half of the Reg-Down are called: 20 + 6 - 5 = 21 MW net.
    offers = Offers.schedule(NOW, 20.0, {"REGUP": 30.0, "ECRS": 20.0, "REGDN": 10.0})
    prices = Prices(NOW, 50.0, MCPC, deployment={"REGUP": 0.2, "REGDN": 0.5})
    after, lines = step(spec, state, offers, prices, MARKET)
    assert after.soc_mwh == pytest.approx(100.0 - 5.25 / 0.9)
    assert (after.charged_mwh, after.discharged_mwh) == (0.0, 5.25)
    assert [(x.product, x.kind, x.quantity, x.price, x.amount) for x in lines] == [
        ("energy", "energy", 5.0, 50.0, 250.0),
        ("REGUP", "capacity", 7.5, 8.0, 60.0),
        ("REGUP", "deployment", pytest.approx(1.5), 50.0, pytest.approx(75.0)),
        ("ECRS", "capacity", 5.0, 6.0, 30.0),
        ("REGDN", "capacity", 2.5, 4.0, 10.0),
        ("REGDN", "deployment", -1.25, 50.0, -62.5),
        ("battery", DEGRADATION, 5.25, 5.0, -26.25),
    ]


def test_a_service_held_and_not_called_moves_no_energy(
    spec: BatterySpec, state: BatteryState
) -> None:
    offers = Offers.schedule(NOW, 0.0, {"NSPIN": 20.0})
    after, (line,) = step(spec, state, offers, Prices(NOW, 50.0, MCPC), MARKET)
    assert after.soc_mwh == 100.0
    assert (line.product, line.kind, line.amount) == ("NSPIN", "capacity", 20.0 * 0.25 * 3.0)


def test_services_held_while_charging(spec: BatterySpec, state: BatteryState) -> None:
    # Charging at 60 MW leaves 160 MW of upward room but only 40 MW downward.
    offers = Offers.schedule(NOW, -60.0, {"REGUP": 100.0, "REGDN": 40.0})
    after, lines = step(spec, state, offers, Prices(NOW, 20.0, MCPC), MARKET)
    assert after.soc_mwh == pytest.approx(100.0 + 15.0 * 0.9)
    assert [x.kind for x in lines] == ["energy", "capacity", "capacity"]


def test_a_reserve_offer_clears_at_or_below_its_price(state: BatteryState) -> None:
    offers = Offers(
        NOW, reserves={"REGUP": (Segment(5.0, 10.0), Segment(8.0, 5.0), Segment(8.5, 20.0))}
    )
    awards = MARKET.clear(offers, Prices(NOW, 50.0, MCPC))
    assert awards == Awards(0.0, {"REGUP": 15.0})
    nothing = MARKET.clear(offers, Prices(NOW, 50.0, {"REGUP": 4.0}))
    assert nothing == Awards(0.0)


# One case per rule: stored energy, energy MW, the service offered, the rule, and how much of
# the service is kept under curtail.
Rule = tuple[float, float, str, float, str, float]
RULES: list[Rule] = [
    (100.0, 60.0, "REGUP", 50.0, "upward power", 40.0),
    (100.0, -60.0, "REGDN", 50.0, "downward power", 40.0),
    # 30 MWh above the minimum is 27 at the grid: 4 h of Non-Spin holds 6.75 MW.
    (40.0, 0.0, "NSPIN", 10.0, "stored energy to sustain", 6.75),
    # 5 MWh of room takes 5 / 0.9 at the grid: half an hour of Reg-Down holds 11.1 MW.
    (185.0, 0.0, "REGDN", 20.0, "room to sustain", 5.0 / 0.9 / 0.5),
]


@pytest.mark.parametrize("case", RULES)
def test_each_rule_refuses_under_strict(spec: BatterySpec, case: Rule) -> None:
    soc, mw, product, offered, rule, _ = case
    offers = Offers.schedule(NOW, mw, {product: offered})
    with pytest.raises(Infeasible, match=rule) as refused:
        step(spec, at(soc), offers, Prices(NOW, 50.0, MCPC), MARKET)
    assert len(refused.value.violations) == 1


@pytest.mark.parametrize("case", RULES)
def test_each_rule_reduces_and_records_under_curtail(spec: BatterySpec, case: Rule) -> None:
    soc, mw, product, offered, _, kept = case
    offers = Offers.schedule(NOW, mw, {product: offered})
    _, lines = step(spec, at(soc), offers, Prices(NOW, 50.0, MCPC), MARKET, policy="curtail")
    capacity = next(x for x in lines if x.kind == "capacity")
    shortfall = next(x for x in lines if x.kind == SHORTFALL)
    assert capacity.product == shortfall.product == product
    assert capacity.quantity == pytest.approx(kept * 0.25)
    assert shortfall.quantity == pytest.approx((offered - kept) * 0.25)
    assert (shortfall.price, shortfall.amount) == (0.0, 0.0)


def test_curtail_keeps_energy_first_then_the_shortest_service(spec: BatterySpec) -> None:
    # 40 MWh above the minimum is 36 at the grid. 4 MWh of energy leaves 32: Reg-Up keeps its
    # 40 MW (20 MWh for half an hour), and Non-Spin the 12 MWh that remain, 3 MW for 4 h.
    offers = Offers.schedule(NOW, 16.0, {"NSPIN": 40.0, "REGUP": 40.0})
    prices = Prices(NOW, 50.0, MCPC)
    kept = MARKET.curtail(spec, at(50.0), MARKET.clear(offers, prices), prices)
    assert kept.energy_mw == 16.0
    assert kept.reserves == pytest.approx({"REGUP": 40.0, "NSPIN": 3.0})
    assert MARKET.violations(spec, at(50.0), kept, 0.25) == ()


def test_curtail_reduces_energy_to_what_the_battery_holds(spec: BatterySpec) -> None:
    # 2 MWh above the minimum sells 1.8 MWh in the quarter-hour: 7.2 MW of the 40 offered.
    offers = Offers.schedule(NOW, 40.0, {"REGUP": 10.0})
    after, lines = step(spec, at(12.0), offers, Prices(NOW, 50.0, MCPC), MARKET, policy="curtail")
    assert after.soc_mwh == pytest.approx(10.0)
    energy, short_energy, short_regup, _wear = lines
    assert energy.kind == "energy"
    assert energy.quantity == pytest.approx(1.8)
    assert short_energy.product == "energy"
    assert short_energy.quantity == pytest.approx(8.2)
    assert (short_regup.product, short_regup.quantity) == ("REGUP", 2.5)


def test_curtail_leaves_feasible_awards_untouched(spec: BatterySpec, state: BatteryState) -> None:
    offers = Offers.schedule(NOW, 20.0, {"REGUP": 30.0, "REGDN": 10.0})
    prices = Prices(NOW, 50.0, MCPC, deployment={"REGUP": 0.3})
    assert step(spec, state, offers, prices, MARKET, policy="curtail") == step(
        spec, state, offers, prices, MARKET
    )


def test_an_award_must_last_the_interval_when_that_is_longer(spec: BatterySpec) -> None:
    # 54 MWh at the grid holds 100 MW of Reg-Up for its half-hour, but not for a whole hour.
    offers = Offers.schedule(NOW, 0.0, {"REGUP": 100.0})
    step(spec, at(70.0), offers, Prices(NOW, 50.0, MCPC), MARKET)
    hour = Interval(T0, HOUR)
    with pytest.raises(Infeasible, match="stored energy to sustain"):
        step(
            spec,
            at(70.0),
            Offers.schedule(hour, 0.0, {"REGUP": 100.0}),
            Prices(hour, 50.0, MCPC),
            MARKET,
        )


def test_durations_are_the_cited_ones_and_can_be_replaced(spec: BatterySpec) -> None:
    assert QUALIFICATION_HOURS == {
        "REGUP": 0.5,
        "REGDN": 0.5,
        "RRS": 0.5,
        "ECRS": 1.0,
        "NSPIN": 4.0,
    }
    offers = Offers.schedule(NOW, 0.0, {"NSPIN": 10.0})
    prices = Prices(NOW, 50.0, MCPC)
    with pytest.raises(Infeasible):
        step(spec, at(40.0), offers, prices, MARKET)
    shorter = ErcotRtcb(duration_hours={**QUALIFICATION_HOURS, "NSPIN": 1.0})
    step(spec, at(40.0), offers, prices, shorter)
    with pytest.raises(ValueError, match="needs exactly"):
        ErcotRtcb(duration_hours={"REGUP": 0.5})
    with pytest.raises(ValueError, match="must be positive"):
        ErcotRtcb(duration_hours={**QUALIFICATION_HOURS, "ECRS": 0.0})


def test_nothing_is_assumed_about_a_product_or_a_price(
    spec: BatterySpec, state: BatteryState
) -> None:
    with pytest.raises(ValueError, match="not a product of this market"):
        step(spec, state, Offers.schedule(NOW, 0.0, {"DRRS": 5.0}), Prices(NOW, 50.0), MARKET)
    with pytest.raises(ValueError, match="no realised price"):
        step(spec, state, Offers.schedule(NOW, 0.0, {"ECRS": 5.0}), Prices(NOW, 50.0), MARKET)
    with pytest.raises(ValueError, match="not a product of this market"):
        step(
            spec,
            state,
            Offers.schedule(NOW, 0.0, {"REGUP": 5.0}),
            Prices(NOW, 50.0, MCPC),
            EnergyOnly(),
        )
    with pytest.raises(ValueError, match=r"must be in \[0, 1\]"):
        Prices(NOW, 50.0, MCPC, deployment={"REGUP": 1.5})
    with pytest.raises(ValueError, match="must be finite"):
        Prices(NOW, 50.0, {"REGUP": math.nan})
    with pytest.raises(ValueError, match="policy must be"):
        step(spec, state, Offers.schedule(NOW, 0.0), Prices(NOW, 50.0), MARKET, policy="clip")  # type: ignore[arg-type]


def test_energy_only_curtails_to_the_battery(spec: BatterySpec) -> None:
    offers, prices = Offers.schedule(NOW, -40.0), Prices(NOW, 20.0)
    after, (energy, shortfall) = step(
        spec, at(188.0), offers, prices, EnergyOnly(), policy="curtail"
    )
    assert after.soc_mwh == pytest.approx(190.0)
    assert energy.quantity == pytest.approx(-2.0 / 0.9)
    assert shortfall.quantity == pytest.approx(-10.0 + 2.0 / 0.9)


def a_day() -> tuple[list[Offers], list[Prices]]:
    """Hourly: charge at night under Reg-Down, hold reserves by day, discharge in the evening
    under Reg-Up."""
    hours = list(Interval.sequence(T0, HOUR, 24))
    offers = (
        [Offers.schedule(i, -20.0, {"REGDN": 10.0}) for i in hours[:4]]
        + [Offers.schedule(i, 0.0, {"RRS": 30.0, "ECRS": 25.0, "NSPIN": 10.0}) for i in hours[4:17]]
        + [Offers.schedule(i, 30.0, {"REGUP": 20.0}) for i in hours[17:20]]
        + [Offers.schedule(i, 0.0) for i in hours[20:]]
    )
    energy = [18.0, 15.5, 14.25, 16.0] + [30.0] * 13 + [95.0, 140.5, 88.0] + [35.0] * 4
    prices = [
        Prices(i, p, MCPC, deployment={"REGUP": 0.25, "REGDN": 0.125})
        for i, p in zip(hours, energy, strict=True)
    ]
    return offers, prices


def test_a_day_of_energy_and_services_settles(spec: BatterySpec, state: BatteryState) -> None:
    offers, prices = a_day()
    result = run(spec, state, offers, prices, MARKET)
    totals = result.summary()
    # Night: 21.25 MW bought for 4 h stores 76.5. Evening: 35 MW sold for 3 h draws 116.67.
    assert result.soc[3] == pytest.approx(176.5)
    assert result.final.soc_mwh == pytest.approx(176.5 - 105.0 / 0.9)
    by_product = totals.revenue_by_product
    assert by_product["energy"] == pytest.approx(30.0 * 323.5 - 20.0 * 63.75)
    assert by_product["REGDN"] == pytest.approx(4 * 10.0 * 4.0 - 1.25 * 63.75)
    assert by_product["REGUP"] == pytest.approx(3 * 20.0 * 8.0 + 5.0 * 323.5)
    assert by_product["RRS"] == 13 * 30.0 * 5.0
    assert by_product["ECRS"] == 13 * 25.0 * 6.0
    assert by_product["NSPIN"] == 13 * 10.0 * 3.0
    assert totals.market_revenue == pytest.approx(math.fsum(by_product.values()))
    assert totals.degradation == pytest.approx(-105.0 * 5.0)


def test_the_same_day_gives_the_same_bytes_everywhere(
    spec: BatterySpec, state: BatteryState
) -> None:
    offers, prices = a_day()
    text = run(spec, state, offers, prices, MARKET).to_json()
    # Pinned as in test_sim.py: a change here changes a ledger for the same inputs.
    assert hashlib.sha256(text.encode()).hexdigest() == PINNED


Case = tuple[BatterySpec, BatteryState, list[Offers], list[Prices]]


@st.composite
def cases(draw: st.DrawFn) -> Case:
    """Any battery, and offers that take no account of what it can do: up to one and a half
    times its power in energy and in every service, with any share of each called."""
    spec = draw(specs())
    state = BatteryState(t=T0, soc_mwh=spec.soc_min_mwh + draw(st.floats(0, 1)) * spec.usable_mwh)
    most = 1.5 * max(spec.p_discharge_max_mw, spec.p_charge_max_mw)
    interval_inputs = st.tuples(
        st.floats(-most, most),
        st.dictionaries(st.sampled_from(PRODUCTS), st.floats(0.0, most)),
        st.dictionaries(st.sampled_from(PRODUCTS), st.floats(0.0, 1.0)),
        st.floats(-250.0, 5000.0),
    )
    steps = draw(st.lists(interval_inputs, max_size=20))
    offers, prices = [], []
    for interval, (mw, services, called, price) in zip(
        Interval.sequence(T0, draw(LENGTHS), len(steps)), steps, strict=True
    ):
        offers.append(Offers.schedule(interval, mw, services))
        prices.append(Prices(interval, price, MCPC, deployment=called))
    return spec, state, offers, prices


@given(cases())
def test_curtail_always_ends_inside_the_battery_and_never_adds(case: Case) -> None:
    spec, state, offers, prices = case
    for interval_offers, interval_prices in zip(offers, prices, strict=True):
        cleared = MARKET.clear(interval_offers, interval_prices)
        kept = MARKET.curtail(spec, state, cleared, interval_prices)
        assert abs(kept.energy_mw) <= abs(cleared.energy_mw)
        assert kept.energy_mw * cleared.energy_mw >= 0
        for product, mw in kept.reserves.items():
            assert 0 < mw <= cleared.reserves[product]
        state, _ = step(spec, state, interval_offers, interval_prices, MARKET, policy="curtail")
        assert spec.soc_min_mwh <= state.soc_mwh <= spec.soc_max_mwh


@given(cases())
def test_the_ledger_is_the_delivered_awards_times_the_prices(case: Case) -> None:
    spec, state, offers, prices = case
    result = run(spec, state, offers, prices, MARKET, policy="curtail")
    expected, now = [], state
    for interval_offers, p in zip(offers, prices, strict=True):
        awards = MARKET.clear(interval_offers, p)
        if MARKET.violations(spec, now, awards, p.interval.hours) or not (
            -spec.p_charge_max_mw <= MARKET.power(awards, p) <= spec.p_discharge_max_mw
        ):
            awards = MARKET.curtail(spec, now, awards, p)
        h = p.interval.hours
        expected.append(awards.energy_mw * h * p.energy)
        for product, mw in awards.reserves.items():
            sign = -1.0 if product == "REGDN" else 1.0
            expected.append(mw * h * p.reserves[product])
            expected.append(sign * mw * h * p.deployment.get(product, 0.0) * p.energy)
        now, _ = step(spec, now, interval_offers, p, MARKET, policy="curtail")
    assert result.summary().market_revenue == pytest.approx(math.fsum(expected), rel=1e-9, abs=1e-6)
    for line in result.ledger:
        sign = -1.0 if line.kind == DEGRADATION else 1.0
        assert line.amount == sign * line.quantity * line.price


@given(cases(), st.data())
def test_a_curtailed_run_split_anywhere_is_the_same_run(case: Case, data: st.DataObject) -> None:
    spec, state, offers, prices = case
    cut = data.draw(st.integers(0, len(prices)))
    whole = run(spec, state, offers, prices, MARKET, policy="curtail")
    first = run(spec, state, offers[:cut], prices[:cut], MARKET, policy="curtail")
    saved = BatteryState.from_json(first.final.to_json())
    rest = run(spec, saved, offers[cut:], prices[cut:], MARKET, policy="curtail")
    assert first.states + rest.states == whole.states
    assert first.ledger + rest.ledger == whole.ledger


@given(cases())
def test_strict_and_curtail_agree_whenever_strict_accepts(case: Case) -> None:
    spec, state, offers, prices = case
    for interval_offers, interval_prices in zip(offers, prices, strict=True):
        curtailed = step(spec, state, interval_offers, interval_prices, MARKET, policy="curtail")
        try:
            strict = step(spec, state, interval_offers, interval_prices, MARKET)
        except Infeasible:
            assert any(line.kind == SHORTFALL for line in curtailed[1])
        else:
            assert strict == curtailed
        state = curtailed[0]


PINNED = "18f29ef8fe51387062eb41922c53fda24fa70339d16dea12d4418479a20f3dfe"
