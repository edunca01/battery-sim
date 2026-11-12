"""Day-ahead positions and the two settlements: worked hours, and the ledger recomputed."""

import math

import pytest
from conftest import HOUR, QUARTER, T0
from hypothesis import given
from hypothesis import strategies as st
from test_ercot_rtcb import MCPC, Case, cases

from battery_sim import (
    DAY_AHEAD,
    Awards,
    BatterySpec,
    BatteryState,
    Interval,
    Line,
    Offers,
    Position,
    Prices,
    Segment,
    day_ahead,
    market_revenue,
    revenue_by_product,
    run,
    with_positions,
)
from battery_sim.markets import EnergyOnly, ErcotRtcb

MARKET = ErcotRtcb()
THE_HOUR = Interval(T0, HOUR)
QUARTERS = list(Interval.sequence(T0, QUARTER, 4))
DAM = Prices(THE_HOUR, 60.0, {"REGUP": 10.0})


def sold_day_ahead() -> tuple[tuple[Position, ...], tuple[Line, ...]]:
    """40 MW of energy at $60 and 20 MW of Reg-Up at $10, for one hour."""
    return day_ahead([Offers.schedule(THE_HOUR, 40.0, {"REGUP": 20.0})], [DAM], MARKET)


def real_time(mw: float, regup: float, positions: tuple[Position, ...]) -> list[Offers]:
    return with_positions([Offers.schedule(i, mw, {"REGUP": regup}) for i in QUARTERS], positions)


RT = [Prices(i, 50.0, MCPC) for i in QUARTERS]


def test_a_day_ahead_sale_is_paid_at_day_ahead_prices() -> None:
    positions, lines = sold_day_ahead()
    assert positions == (Position(THE_HOUR, Awards(40.0, {"REGUP": 20.0})),)
    assert [(x.product, x.kind, x.quantity, x.price, x.amount) for x in lines] == [
        ("energy", "day-ahead energy", 40.0, 60.0, 2400.0),
        ("REGUP", "day-ahead capacity", 20.0, 10.0, 200.0),
    ]
    assert DAY_AHEAD == "day-ahead"


def test_a_position_delivered_exactly_earns_nothing_more_in_real_time(
    spec: BatterySpec, state: BatteryState
) -> None:
    positions, _ = sold_day_ahead()
    result = run(spec, state, real_time(40.0, 20.0, positions), RT, MARKET)
    assert result.summary().market_revenue == 0.0
    assert {line.kind for line in result.ledger} == {"degradation"}
    assert result.final.soc_mwh == pytest.approx(100.0 - 40.0 / 0.9)


def test_real_time_pays_only_the_difference_from_the_position(
    spec: BatterySpec, state: BatteryState
) -> None:
    # 30 MW delivered against 40 sold: 10 MW bought back at $50. 25 MW of Reg-Up against 20
    # sold: 5 MW more at $8. Per quarter-hour: -$125 and +$10.
    positions, dam_lines = sold_day_ahead()
    result = run(spec, state, real_time(30.0, 25.0, positions), RT, MARKET)
    first = [x for x in result.ledger if x.start == T0 and x.kind != "degradation"]
    assert [(x.product, x.kind, x.quantity, x.amount) for x in first] == [
        ("energy", "energy", -2.5, -125.0),
        ("REGUP", "capacity", 1.25, 10.0),
    ]
    both = dam_lines + result.ledger
    assert market_revenue(both) == pytest.approx(2400.0 + 200.0 - 500.0 + 40.0)
    assert revenue_by_product(both) == pytest.approx({"REGUP": 240.0, "energy": 1900.0})


def test_a_position_the_battery_cannot_cover_is_bought_back(spec: BatterySpec) -> None:
    # Nearly empty: under curtail the battery delivers 7.2 MW in the first quarter-hour and
    # nothing after, and no Reg-Up at all. Everything else is bought back at real-time prices.
    positions, _ = sold_day_ahead()
    low = BatteryState(t=T0, soc_mwh=12.0)
    result = run(spec, low, real_time(40.0, 20.0, positions), RT, MARKET, policy="curtail")
    energy = [x.quantity for x in result.ledger if x.kind == "energy"]
    regup = [x.quantity for x in result.ledger if x.kind == "capacity"]
    assert energy == pytest.approx([1.8 - 10.0, -10.0, -10.0, -10.0])
    assert regup == [-5.0, -5.0, -5.0, -5.0]
    assert sum(x.kind == "shortfall" for x in result.ledger) == 8
    assert result.summary().market_revenue == pytest.approx(-38.2 * 50.0 - 20.0 * 8.0)


def test_a_position_reserves_nothing_in_the_battery(spec: BatterySpec, state: BatteryState) -> None:
    # Sold day-ahead and left idle in real time: no energy moves, all of it is bought back.
    positions, _ = sold_day_ahead()
    idle = with_positions([Offers.schedule(i, 0.0) for i in QUARTERS], positions)
    result = run(spec, state, idle, RT, MARKET)
    assert result.final.soc_mwh == 100.0
    assert result.summary().market_revenue == pytest.approx(-40.0 * 50.0 - 20.0 * 8.0)


def test_day_ahead_offers_clear_on_price() -> None:
    offers = Offers(
        THE_HOUR,
        sell=(Segment(55.0, 10.0), Segment(70.0, 10.0)),
        buy=(Segment(20.0, 30.0),),
        reserves={"REGUP": (Segment(12.0, 5.0),)},
    )
    (position,), (line,) = day_ahead([offers], [DAM], MARKET)
    assert position.awards == Awards(10.0)
    assert (line.kind, line.amount) == ("day-ahead energy", 600.0)


def test_positions_cover_the_intervals_inside_them() -> None:
    two = list(Interval.sequence(T0, HOUR, 2))
    positions = (Position(two[0], Awards(10.0)), Position(two[1], Awards(-5.0)))
    quarters = [Offers.schedule(i, 0.0) for i in Interval.sequence(T0, QUARTER, 9)]
    carried = with_positions(quarters, positions)
    assert [o.position.energy_mw for o in carried] == [10.0] * 4 + [-5.0] * 4 + [0.0]
    half_past = Interval(T0 + 2 * QUARTER, HOUR)
    with pytest.raises(ValueError, match="more than one position"):
        with_positions([Offers.schedule(half_past, 0.0)], positions)
    with pytest.raises(ValueError, match="straddles"):
        with_positions([Offers.schedule(half_past, 0.0)], positions[:1])


def test_nothing_is_assumed_day_ahead(spec: BatterySpec, state: BatteryState) -> None:
    offers = [Offers.schedule(THE_HOUR, 40.0)]
    with pytest.raises(ValueError, match="1 intervals of offers against 0"):
        day_ahead(offers, [], MARKET)
    with pytest.raises(ValueError, match="offers are for"):
        day_ahead(offers, [Prices(QUARTERS[0], 60.0)], MARKET)
    with pytest.raises(ValueError, match="nothing is deployed day-ahead"):
        day_ahead(offers, [Prices(THE_HOUR, 60.0, deployment={"REGUP": 0.1})], MARKET)
    now = QUARTERS[0]
    held = Offers(now, position=Awards(0.0, {"REGUP": 5.0}))
    with pytest.raises(ValueError, match="no realised price"):
        run(spec, state, [held], [Prices(now, 50.0)], MARKET)
    with pytest.raises(ValueError, match="cannot hold one"):
        run(spec, state, [held], [Prices(now, 50.0)], EnergyOnly())
    unknown = Offers(now, position=Awards(0.0, {"DRRS": 5.0}))
    with pytest.raises(ValueError, match="not a product of this market"):
        run(spec, state, [unknown], [Prices(now, 50.0, MCPC)], MARKET)
    with pytest.raises(ValueError, match="must not be negative"):
        Awards(0.0, {"REGUP": -1.0})
    with pytest.raises(ValueError, match="must be finite"):
        Awards(math.inf)


def test_energy_only_settles_against_a_position(spec: BatterySpec, state: BatteryState) -> None:
    now = QUARTERS[0]
    offers = with_positions([Offers.schedule(now, 40.0)], [Position(THE_HOUR, Awards(25.0))])
    result = run(spec, state, offers, [Prices(now, 50.0)], EnergyOnly())
    assert result.summary().market_revenue == pytest.approx(15.0 * 0.25 * 50.0)


@given(cases(), st.floats(-200.0, 200.0), st.floats(0.0, 200.0), st.floats(-50.0, 500.0))
def test_both_settlements_add_up_to_real_time_plus_the_day_ahead_spread(
    case: Case, sold_mw: float, sold_regup: float, dam_price: float
) -> None:
    """Selling day-ahead moves no energy: against the same run with no position, revenue
    changes by the quantity sold times (day-ahead price - real-time price), and by nothing
    else."""
    spec, state, offers, prices = case
    position = Awards(sold_mw, {"REGUP": sold_regup})
    held = [Offers(o.interval, o.sell, o.buy, o.reserves, position) for o in offers]
    plain = run(spec, state, offers, prices, MARKET, policy="curtail")
    hedged = run(spec, state, held, prices, MARKET, policy="curtail")
    assert hedged.states == plain.states
    dam = math.fsum((sold_mw * dam_price + sold_regup * 10.0) * p.interval.hours for p in prices)
    bought_back = math.fsum(
        (sold_mw * p.energy + sold_regup * p.reserves["REGUP"]) * p.interval.hours for p in prices
    )
    scale = abs(dam) + abs(bought_back) + abs(plain.summary().market_revenue)
    assert dam + hedged.summary().market_revenue == pytest.approx(
        plain.summary().market_revenue + dam - bought_back, rel=1e-9, abs=1e-9 * scale + 1e-6
    )
