# battery-sim

A deterministic simulator of a grid battery in a market that co-optimizes energy and
ancillary services in real time. The first market is ERCOT after its real-time
co-optimization (RTC+B) went live on 2025-12-05.

> **Status: early development.** The battery, an energy-only market and the simulator's core
> are in place and tested. ERCOT's five ancillary-service products, the two-settlement
> ledger and a demo on committed public prices follow.

## What works today

```python
from datetime import UTC, datetime, timedelta

from battery_sim import BatterySpec, BatteryState, Offers, Prices, run
from battery_sim.markets import EnergyOnly

spec = BatterySpec(
    p_discharge_max_mw=100,
    p_charge_max_mw=100,
    e_max_mwh=200,
    soc_min_mwh=10,
    soc_max_mwh=190,
    eta_charge=0.9,
    eta_discharge=0.9,
    throughput_cost_per_mwh=5,
)
start = datetime(2026, 1, 1, tzinfo=UTC)
hour = timedelta(hours=1)
state = BatteryState(t=start, soc_mwh=100)

offers = Offers.schedules(start, hour, [-20, 0, 45])  # MW: charge, hold, discharge
prices = Prices.series(start, hour, [15.5, 30.0, 140.5])  # $/MWh, as realised

result = run(spec, state, offers, prices, EnergyOnly())
result.soc  # (118.0, 118.0, 68.0) MWh
result.ledger  # one line per interval, product and kind
result.summary()  # market revenue $6012.50 and degradation -$225.00, never summed
```

An award the battery cannot deliver raises `Infeasible`; nothing is clipped. Every equation
and simplification is in [docs/MODEL.md](docs/MODEL.md).

## What it is for

Given a battery, the offers submitted for each interval and the prices that were then
realised, it returns the awards, the state-of-charge path and a settlement ledger. It is a
referee: a strategy proposes, the simulator decides what was feasible and what it earned.
The same `step()` serves a backtest and a live paper loop.

## What it is not

It does not optimize, bid or forecast, and it fetches no data. It is a price-taker: offers do
not move prices. There is no network, congestion, electrochemistry, thermal model or market
interface, and no fees, uplift or credit.

## Development

```
make setup    # uv sync and git hooks
make check    # lint, types and tests; offline
```

Python 3.12 or newer. MIT license.
