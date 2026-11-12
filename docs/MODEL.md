# The model

Every equation, convention and simplification the simulator uses, in the order `step` applies
them. This document grows with the code: what is here is implemented and tested, and nothing
else is.

## What is not modelled

Said first, because it bounds every number the library produces.

- **Price impact.** The battery is a price-taker: its offers never move a price.
- **Strategy.** The library never chooses an offer. It has no optimizer and no forecast.
- **The network.** One price per interval; no nodal basis, congestion or losses beyond the
  battery's own efficiencies.
- **The cell.** No electrochemistry, temperature or calendar ageing. Wear is a flat cost per
  MWh discharged.
- **Self-discharge and auxiliary load.** Stored energy does not decay while idle.
- **Ramping.** Power is held constant over an interval and may change freely between
  intervals.
- **Fees, uplift, credit and any real market interface.**
- **Ancillary services.** Not yet: the only market implemented is energy at one price.

## Conventions

| Quantity | Convention |
|---|---|
| Power | MW at the point of interconnection, positive when discharging to the grid |
| Energy | MWh; stored energy is measured inside the battery |
| Price | $/MWh |
| Money | $, positive when paid to the battery; not rounded |
| Time | UTC only. An interval is half-open, `[start, start + length)`, and carries its length |

Local time is refused on input, so a 23- or 25-hour day is 92 or 100 quarter-hours like any
other and needs no special case.

## The battery

`BatterySpec`: `p_discharge_max_mw`, `p_charge_max_mw`, `e_max_mwh`, `soc_min_mwh`,
`soc_max_mwh`, `eta_charge`, `eta_discharge`, `throughput_cost_per_mwh`. It is valid when the
power limits and `e_max_mwh` are positive, `0 <= soc_min_mwh < soc_max_mwh <= e_max_mwh`, both
efficiencies are in (0, 1] and the cost is not negative.

Holding net grid power `p` for `h` hours moves stored energy from `soc` to `soc'`:

```
discharging (p > 0):  soc' = soc - p * h / eta_discharge
charging    (p < 0):  soc' = soc - p * h * eta_charge
```

Selling 10 MWh at 90 % draws 11.11 MWh from the battery; buying 10 MWh at 90 % stores 9.
The battery does one or the other in an interval, never both (see Offers).

An interval is feasible when

```
p <= p_discharge_max_mw        -p <= p_charge_max_mw
soc_min_mwh <= soc' <= soc_max_mwh
```

**Tolerance.** Stored energy within 1e-9 MWh (one milliwatt-hour) of a bound is on the bound.
Floating-point arithmetic leaves a battery driven exactly to a limit a rounding error to one
side of it; that is absorbed, and anything further out is a violation.

**Wear.** Each MWh discharged at the point of interconnection costs
`throughput_cost_per_mwh`. Charging costs nothing more: a cycle is charged for once, on its
way out.

**Equivalent full cycles** of a run are the energy drawn from the battery,
`discharged / eta_discharge`, divided by the usable window `soc_max_mwh - soc_min_mwh`.

## Offers and clearing

An interval's offers are segments of (price, MW): offers to sell (discharge) and bids to buy
(charge). At the realised price `P`, a price-taker is awarded

```
p = sum of offers to sell priced <= P  -  sum of bids to buy priced >= P
```

An exact tie is awarded. Every bid must be priced strictly below every offer, which is
checked when the offers are built, so no price can clear both sides. A fixed schedule is an
offer to sell at minus infinity or a bid to buy at plus infinity: it clears at any price.

## Infeasible awards

An award the battery cannot deliver raises `Infeasible`, naming each rule broken with the
value and the limit, and the state is left as it was. Nothing is clipped. (A second policy
that reduces the award and prices the shortfall arrives with ancillary services.)

## The ledger

One line per (interval, product, kind), omitted when its quantity is zero. Each line carries
the quantity and the price that produced its amount.

| Product | Kind | Quantity | Price | Amount |
|---|---|---|---|---|
| `energy` | `energy` | `p * h` MWh, negative when charging | the interval's price | quantity x price |
| `battery` | `degradation` | MWh discharged | `throughput_cost_per_mwh` | -(quantity x price) |

Charging at a negative price is therefore income, as it is in the market.

**Degradation is not cash.** `summary()` reports market revenue and degradation side by side
and the library never adds them: whether a wear cost belongs in a result is the reader's
decision.

## Worked interval

A battery at 100 MWh, 90 % efficient each way, wear $5/MWh, for one quarter-hour:

| | Discharge 40 MW at $50 | Charge 40 MW at $20 |
|---|---|---|
| Energy at the grid | 10 MWh sold | 10 MWh bought |
| Stored energy after | 100 - 10 / 0.9 = 88.89 MWh | 100 + 10 x 0.9 = 109 MWh |
| `energy` line | +$500.00 | -$200.00 |
| `degradation` line | -$50.00 | none |

Both are asserted in `tests/test_sim.py`.

## Determinism and resuming

`step` is a pure function of its arguments: no clock, no file, no random number. `run` is
`step` applied to consecutive intervals; an interval that does not start where the state
stands (a gap or an overlap) is an error.

`BatteryState` holds everything a run needs to continue and round-trips through JSON exactly.
A run stopped after any interval and continued from the saved state produces the same states
and the same ledger as one that never stopped. The same inputs give the same bytes from
`Result.to_json()` on Linux, macOS and Windows; a pinned digest in the tests holds this in
CI.
