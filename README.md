# battery-sim

A deterministic simulator of a grid battery in a market that co-optimizes energy and
ancillary services in real time. The first market is ERCOT after its real-time
co-optimization (RTC+B) went live on 2025-12-05.

> **Status: v0.1.0.** The battery, the simulator's core and ERCOT's real-time market (energy
> and five ancillary services, with day-ahead positions settled against real time) are in
> place and tested, with a demo on committed public prices. See the [changelog](CHANGELOG.md).

## What it is for

Given a battery, the offers submitted for each interval and the prices that were then
realised, it returns the awards, the state-of-charge path and a settlement ledger. It is a
referee: a strategy proposes, the simulator decides what was feasible and what it earned.
The same `step()` serves a backtest and a live paper loop.

```
 battery spec ─┐
 state ────────┤                 one interval
 offers ───────┼─▶ step ─▶ clear ─▶ check ─▶ settle ─┬─▶ new state (stored energy)
 prices ───────┤   price-taker   battery limits and   └─▶ ledger lines ($ by product
 market rules ─┘   awards        the market's rules       and kind; wear kept apart)

 run = step folded over the intervals; day_ahead = an earlier settlement whose
 awards become the position that real time is settled against
```

An award the battery cannot deliver stops the run (`strict`) or is reduced in a stated order
and recorded (`curtail`). It is never clipped silently.

## What it is not

It does not optimize, bid or forecast, and it fetches no data. It is a price-taker: offers do
not move prices. There is no network, congestion, electrochemistry, thermal model or market
interface, and no fees, uplift or credit.

## Install

```
pip install "battery-sim @ git+https://github.com/edunca01/battery-sim@v0.1.0"
```

Python 3.12 or newer, no runtime dependencies.

## How to call it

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

With ancillary services, in ERCOT's real-time market:

```python
from battery_sim import Interval, step
from battery_sim.markets import ErcotRtcb

now = Interval(start, timedelta(minutes=15))
offers = Offers.schedule(now, 20, {"REGUP": 30, "ECRS": 20})  # MW of energy and of each service
prices = Prices(
    now,
    energy=50.0,  # $/MWh
    reserves={"REGUP": 8.0, "ECRS": 6.0},  # $/MW per hour
    deployment={"REGUP": 0.2},  # a fifth of the Reg-Up was called as energy
)
state, lines = step(spec, state, offers, prices, ErcotRtcb())
```

Holding a service reserves power and the stored energy to sustain it: 30 minutes for
regulation and RRS, 1 hour for ECRS, 4 hours for Non-Spin, each cited to ERCOT's Nodal
Protocols in the model document.

Awards the battery cannot deliver raise `Infeasible`. With `policy="curtail"` they are reduced
in a stated order and every reduction is written to the ledger; nothing is ever clipped
silently. Every equation, rule and simplification is in [docs/MODEL.md](docs/MODEL.md).

## Demo

`make demo` settles a fixed, hand-chosen schedule against three days of real ERCOT prices
(`samples/`): energy sold day-ahead for the evening, then energy and all five services in
real time.

```
ERCOT HB_NORTH, 2026-07-14 05:00 to 2026-07-17 05:00 UTC
Illustrative battery: 100 MW / 200 MWh, fixed clock schedule, no optimizer

$            day-ahead     real time
energy       12,658.28    -14,518.60
REGUP             0.00        732.27
RRS               0.00         74.50
ECRS              0.00        137.30
NSPIN             0.00        213.70
REGDN             0.00       -685.28
total        12,658.28    -14,046.10
```

It loses money, and that is the point of showing it: the schedule ignores prices, the days
were mild, and the simulator has no strategy to flatter. It reports what the offers earned.

## How it is checked

- **By hand:** one worked interval per ledger kind and per feasibility rule, in the model
  document and asserted in the tests.
- **By property:** for any battery and any offers, stored energy stays inside the battery,
  energy is conserved through the efficiencies, the ledger equals awards times prices, and a
  run split anywhere and resumed is the same run.
- **By an independent linear program:** the best schedule over a day of the sample prices,
  solved from the model document with no shared code, is accepted by the simulator and
  settles to the program's objective. The program lives in `tests/` and exists only to check
  the simulator's arithmetic; it is not shipped and is not a strategy.
- **By bytes:** the same inputs give the same output on Linux, macOS and Windows.

## Development

```
make setup    # uv sync and git hooks
make check    # lint, types and tests; offline
```

## Contributions

This is a portfolio project and does not take pull requests. You are welcome to fork it.
Report security issues privately: [SECURITY.md](SECURITY.md).

MIT license. A change that alters any ledger for the same inputs is at least a minor version
and is named in the changelog.
