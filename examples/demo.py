"""A fixed schedule settled against three days of real ERCOT prices.

    make demo

The battery and the schedule are illustrative: the same clock times every day, chosen by
hand, with no forecast and no optimizer. The point is the settlement, not the result.
"""

from __future__ import annotations

import csv
from datetime import UTC, datetime, timedelta
from pathlib import Path

from battery_sim import (
    BatterySpec,
    BatteryState,
    Interval,
    Line,
    Offers,
    Prices,
    Result,
    day_ahead,
    revenue_by_product,
    run,
    with_positions,
)
from battery_sim.markets import ErcotRtcb
from battery_sim.markets.ercot_rtcb import PRODUCTS

SAMPLES = Path(__file__).parent.parent / "samples"
QUARTER, HOUR = timedelta(minutes=15), timedelta(hours=1)

BATTERY = BatterySpec(
    p_discharge_max_mw=100,
    p_charge_max_mw=100,
    e_max_mwh=200,
    soc_min_mwh=10,
    soc_max_mwh=190,
    eta_charge=0.93,
    eta_discharge=0.93,
    throughput_cost_per_mwh=10,
)
START_MWH = 20.0

# The share of each regulation award assumed called as energy. An assumption of this demo:
# the library has no default.
CALLED = {"REGUP": 0.1, "REGDN": 0.1}

# Hour of the operating day (Central time; the sample days start at 05:00 UTC) -> the energy
# and the services offered, in MW, at any price.
NIGHT = (-40.0, {"REGDN": 20.0})  # 02:00 to 06:00: charge, and offer to charge more
DAY = (0.0, {"RRS": 40.0, "ECRS": 40.0, "NSPIN": 20.0})  # 06:00 to 18:00: hold reserves
EVENING = (46.0, {"REGUP": 20.0})  # 18:00 to 21:00: discharge, and offer to discharge more
IDLE: tuple[float, dict[str, float]] = (0.0, {})


def plan(hour_of_day: int) -> tuple[float, dict[str, float]]:
    if 2 <= hour_of_day < 6:
        return NIGHT
    if 6 <= hour_of_day < 18:
        return DAY
    if 18 <= hour_of_day < 21:
        return EVENING
    return IDLE


def read_prices(name: str, length: timedelta) -> list[Prices]:
    with (SAMPLES / name).open(newline="") as file:
        return [
            Prices(
                Interval(
                    datetime.strptime(row["interval_start_utc"], "%Y-%m-%dT%H:%MZ").replace(
                        tzinfo=UTC
                    ),
                    length,
                ),
                float(row["energy"]),
                {product: float(row[product]) for product in PRODUCTS},
            )
            for row in csv.DictReader(file)
        ]


def settle() -> tuple[tuple[Line, ...], Result]:
    """The day-ahead lines and the real-time run."""
    market = ErcotRtcb()
    dam_prices = read_prices("day_ahead_hourly.csv", HOUR)
    rt_prices = [
        Prices(p.interval, p.energy, p.reserves, CALLED)
        for p in read_prices("real_time_15min.csv", QUARTER)
    ]
    first = dam_prices[0].interval.start

    def hour_of_day(interval: Interval) -> int:
        return int((interval.start - first) / HOUR) % 24

    # Day ahead: sell the evening's energy for each of its hours. Nothing else.
    dam_offers = [
        Offers.schedule(p.interval, EVENING[0] if plan(hour_of_day(p.interval)) is EVENING else 0.0)
        for p in dam_prices
    ]
    positions, dam_lines = day_ahead(dam_offers, dam_prices, market)

    # Real time: the whole plan, each quarter-hour settled against its hour's position.
    rt_offers = with_positions(
        [Offers.schedule(p.interval, *plan(hour_of_day(p.interval))) for p in rt_prices],
        positions,
    )
    state = BatteryState(t=first, soc_mwh=START_MWH)
    return dam_lines, run(BATTERY, state, rt_offers, rt_prices, market)


def report(dam_lines: tuple[Line, ...], result: Result) -> str:
    totals = result.summary()
    dam, rt = revenue_by_product(dam_lines), totals.revenue_by_product
    rows = [
        f"{product:<8}{dam.get(product, 0.0):>14,.2f}{rt.get(product, 0.0):>14,.2f}"
        for product in ("energy", *PRODUCTS)
    ]
    first, last = result.initial.t, result.final.t
    return "\n".join(
        [
            f"ERCOT HB_NORTH, {first:%Y-%m-%d %H:%M} to {last:%Y-%m-%d %H:%M} UTC",
            "Illustrative battery: 100 MW / 200 MWh, fixed clock schedule, no optimizer",
            "",
            f"{'$':<8}{'day-ahead':>14}{'real time':>14}",
            *rows,
            f"{'total':<8}{sum(dam.values()):>14,.2f}{totals.market_revenue:>14,.2f}",
            "(real time pays the difference from the day-ahead sale; a service's row includes",
            " the energy called from it, bought or sold at the real-time energy price)",
            "",
            f"degradation (not cash, never added to revenue)  {totals.degradation:>12,.2f}",
            f"energy bought / sold at the grid (MWh)   {totals.charged_mwh:>9,.1f} /"
            f"{totals.discharged_mwh:>9,.1f}",
            f"equivalent full cycles                          "
            f"{totals.equivalent_full_cycles:>12.2f}",
            f"stored energy, start to end (MWh)        {result.initial.soc_mwh:>9,.1f} /"
            f"{result.final.soc_mwh:>9,.1f}",
            f"awards reduced (shortfalls)                     {totals.shortfalls:>12d}",
            f"ledger lines                                    "
            f"{len(dam_lines) + len(result.ledger):>12d}",
        ]
    )


if __name__ == "__main__":
    print(report(*settle()))
