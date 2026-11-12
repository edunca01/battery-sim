# battery-sim

A deterministic simulator of a grid battery in a market that co-optimizes energy and
ancillary services in real time. The first market is ERCOT after its real-time
co-optimization (RTC+B) went live on 2025-12-05.

> **Status: scaffold.** Nothing is simulated yet. The battery and an energy-only market come
> first, then ERCOT's five ancillary-service products, the settlement ledger and a demo on
> committed public prices.

## What it will do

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
