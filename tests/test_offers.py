import math
from datetime import timedelta

import pytest
from conftest import HOUR, QUARTER, T0

from battery_sim import Interval, Offers, Prices, Segment, clear_energy

NOW = Interval(T0, QUARTER)


def test_an_interval_is_half_open_utc_with_a_positive_length() -> None:
    assert NOW.end == T0 + QUARTER
    assert NOW.hours == 0.25
    with pytest.raises(ValueError, match="positive"):
        Interval(T0, timedelta(0))
    with pytest.raises(ValueError, match="UTC"):
        Interval(T0.replace(tzinfo=None), QUARTER)


def test_consecutive_intervals_tile_time_without_a_gap() -> None:
    seq = list(Interval.sequence(T0, HOUR, 3))
    assert [i.start for i in seq[1:]] == [i.end for i in seq[:-1]]


def test_a_segment_needs_a_price_and_a_positive_quantity() -> None:
    for price, mw in [(math.nan, 1.0), (10.0, 0.0), (10.0, -1.0), (10.0, math.inf)]:
        with pytest.raises(ValueError):
            Segment(price, mw)


def test_offers_are_awarded_as_the_price_crosses_them() -> None:
    offers = Offers(
        NOW,
        sell=(Segment(50.0, 20.0), Segment(80.0, 30.0)),
        buy=(Segment(20.0, 10.0), Segment(5.0, 15.0)),
    )
    assert clear_energy(offers, 100.0) == 50.0
    assert clear_energy(offers, 80.0) == 50.0  # a tie is awarded
    assert clear_energy(offers, 79.99) == 20.0
    assert clear_energy(offers, 30.0) == 0.0
    assert clear_energy(offers, 20.0) == -10.0  # a tie is awarded
    assert clear_energy(offers, -3.0) == -25.0


def test_bids_at_or_above_the_offers_are_refused() -> None:
    with pytest.raises(ValueError, match="below offers to sell"):
        Offers(NOW, sell=(Segment(30.0, 1.0),), buy=(Segment(30.0, 1.0),))


def test_a_schedule_clears_at_any_price() -> None:
    for price in (-250.0, 0.0, 5000.0):
        assert clear_energy(Offers.schedule(NOW, 40.0), price) == 40.0
        assert clear_energy(Offers.schedule(NOW, -40.0), price) == -40.0
        assert clear_energy(Offers.schedule(NOW, 0.0), price) == 0.0
    with pytest.raises(ValueError, match="finite"):
        Offers.schedule(NOW, math.nan)


def test_series_are_built_from_plain_sequences() -> None:
    offers = Offers.schedules(T0, QUARTER, [10.0, 0.0, -10.0])
    prices = Prices.series(T0, QUARTER, [30.0, 31.0, 32.0])
    assert [o.interval for o in offers] == [p.interval for p in prices]
    assert prices[2].interval.start == T0 + 2 * QUARTER
    with pytest.raises(ValueError, match="finite"):
        Prices(NOW, math.inf)
