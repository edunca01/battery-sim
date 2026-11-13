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
- **Dispatch inside the settlement interval.** ERCOT dispatches about every five minutes and
  settles every fifteen. The simulator holds one award and one price per interval (see ERCOT
  real time, rule 3).
- **Day-ahead feasibility.** A day-ahead position is financial: it is not checked against
  the battery (see Day ahead).
- **Set point deviation charges** and performance tests for ancillary services.

## Conventions

| Quantity | Convention |
|---|---|
| Power | MW at the point of interconnection, positive when discharging to the grid |
| Energy | MWh; stored energy is measured inside the battery |
| Price | $/MWh for energy; $/MW per hour for a reserve |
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

**Shortfalls** of a run are counted in `summary()`: the number of awards reduced under
`curtail`. A backtest run under `strict` has none by construction.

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

## Reserves

A reserve is capacity held ready and paid per MW per hour, whether or not it is used. Offers
carry (price, MW) segments per reserve product; a segment is awarded when the product's
realised price is at or above it. Which products exist, and what holding one requires of the
battery, belongs to the market (below). A product the market does not have, or one offered
with no realised price, is an error.

**Deployment.** Part of a reserve may be called as energy. The share called, per product and
per interval (0 to 1), is an input beside the prices, because it is something that happened,
not a rule. There is no default share: a product not named was not called. The net power the
battery delivers is

```
net = base point + sum(share x MW of each upward reserve) - sum(share x MW of each downward reserve)
```

and stored energy, wear and the feasibility of the battery itself follow `net`.

## Infeasible awards

Awards the battery cannot deliver are handled by one of two policies, chosen by the caller.

- **`strict`** (the default) raises `Infeasible`, naming each rule broken with the value and
  the limit, and leaves the state as it was.
- **`curtail`** asks the market to reduce the awards, in an order the market states, to what
  the battery can deliver. Every reduction is written to the ledger as a `shortfall` line:
  the quantity not delivered, at a price of zero. The simulator then checks the reduced
  awards again and raises if they still cannot be delivered.

Under either policy nothing is reduced without a record. `curtail` changes nothing when
`strict` would have accepted the awards.

## ERCOT real time (`ErcotRtcb`)

ERCOT's market since real-time co-optimization went live on 2025-12-05: energy and five
ancillary services are awarded together in real time. The rules below were read from the
Nodal Protocols on ercot.com (Section 4 dated 2026-08-01; Sections 6 and 8 dated 2026-11-06)
and from NPRR1282.

| Product | Direction | Sustained for |
|---|---|---|
| `REGUP` Regulation Up | up | 30 min |
| `RRS` Responsive Reserve | up | 30 min |
| `ECRS` ERCOT Contingency Reserve | up | 1 h |
| `NSPIN` Non-Spinning Reserve | up | 4 h |
| `REGDN` Regulation Down | down | 30 min |

### Rules, as cited

1. **Durations.** A battery's stored energy must sustain an award for the time in the table.
   *Protocols 8.1.1.2.1.1(5) (regulation), 8.1.1.2.1.2(10) (RRS, for a Resource dispatched by
   SCED), 8.1.1.2.1.7(3) (ECRS), 8.1.1.2.1.3(8) (Non-Spin); NPRR1282.* These are the
   durations a battery is qualified against. The dispatch engine applies "duration
   requirements" of its own (6.5.7.3(1)) whose values the Protocols do not print: the
   simulator takes them as equal, and `duration_hours` replaces them.
2. **State of charge in dispatch.** Base points and awards must be feasible for those
   durations and stay inside the minimum and maximum state of charge the battery telemeters.
   *Protocols 6.5.7.3(1), 6.5.5.2(14)-(15).* The Protocols state this in words; the four
   inequalities below are the simulator's reading of it.
3. **Time grain.** Awards and prices are set about every five minutes; settlement is per
   fifteen-minute interval, weighting each dispatch interval by its length. *Protocols
   6.5.7.3(1), 6.7.2.2(1).* The simulator's one award and one price per interval are exact
   only when both are constant within it.
4. **Payment for capacity.** A real-time award is paid the product's real-time clearing price
   plus its reliability deployment price adder. *Protocols 6.7.2.2(1).* The price given to
   the simulator for a reserve must therefore include the adder.
5. **Energy, charging included,** settles at the real-time settlement point price. No
   separate payment for regulation energy or mileage was found. *Protocols 6.6.3.1(1)-(2).*
   The simulator prices at whatever settlement point the given prices are for.
6. **No failure-to-provide charge** was found in Sections 4 or 6: a battery without the
   stored energy is not awarded. This is what `curtail` models, and why a `shortfall` line
   carries no money.

Not modelled: Fast Frequency Response (a 15-minute form of RRS), Dispatchable Reliability
Reserve Service, per-Resource limits on any one service, and offer caps.

### Feasibility

With base point `p`, interval length `h`, and each award `r_k` sustained for
`d_k = max(duration of k, h)`:

```
upward power     p + REGUP + RRS + ECRS + NSPIN  <=  p_discharge_max_mw
downward power  -p + REGDN                       <=  p_charge_max_mw
stored energy   (max(p, 0) * h + sum over upward k of r_k * d_k) / eta_discharge  <=  soc - soc_min_mwh
room            (max(-p, 0) * h + REGDN * d) * eta_charge                         <=  soc_max_mwh - soc
```

Stored energy is taken at the start of the interval. Upward awards add up: the battery must
be able to deliver all of them at once, each for its full duration, on top of the interval's
own energy. Energy bought in the interval does not count towards an upward award held in the
same interval. This is conservative, and it guarantees that any deployment of the awards
leaves the battery inside its limits.

### Curtailment order

Energy is kept first, brought inside the battery's own power and energy bounds. The upward
services then keep what the remaining power and stored energy allow in the order `REGUP`,
`RRS`, `ECRS`, `NSPIN` (shortest duration first), and `REGDN` what the remaining downward
power and room allow. The order is the simulator's choice, not an ERCOT rule: ERCOT's
dispatch would choose by price.

## Day ahead: two settlements

Capacity and energy can be sold in an earlier market and settled twice.

1. **Day ahead.** `day_ahead(offers, prices, market)` clears each hour's offers at the
   day-ahead prices, exactly as real-time offers clear. It returns the positions taken and
   their ledger lines, of kind `day-ahead energy` and `day-ahead capacity`: MW x hours x the
   day-ahead price. *Protocols 4.6.4.1.1 (ancillary services: the day-ahead clearing price
   times the MW awarded, per hour).*
2. **Real time.** Each real-time interval carries the position that covers it
   (`with_positions`: an hourly position applies to every interval inside its hour). Real time
   pays only the difference:

   ```
   energy     (real-time base point - day-ahead energy) x h x real-time energy price
   capacity   (real-time award - day-ahead award) x h x real-time price of the service
   ```

   *Protocols 6.7.2.1(1)(a) (ancillary-service imbalance) and 6.6.3.1 (energy).* ERCOT's
   imbalance also nets self-arranged quantities and trades, which the simulator does not have.

A position is financial. It reserves nothing in the battery, is not checked against stored
energy when it is taken, and changes no real-time award. What the battery does not deliver
is bought back at the real-time price: there is no other charge (ERCOT real time, rule 6).
With no position, the real-time lines are simply the award times the price.

Worked hour: 40 MW of energy sold day-ahead at $60 and 20 MW of Reg-Up at $10 pay $2,400 and
$200. If real time then awards 30 MW at $50 and 25 MW of Reg-Up at $8, each quarter-hour
settles (30 - 40) x 0.25 x $50 = -$125 and (25 - 20) x 0.25 x $8 = +$10. Asserted in
`tests/test_positions.py`.

## The ledger

One line per (interval, product, kind), omitted when its quantity is zero. Each line carries
the quantity and the price that produced its amount.

| Product | Kind | Quantity | Price | Amount |
|---|---|---|---|---|
| `energy` | `energy` | `(p - position) * h` MWh, negative when charging or buying back | the interval's price | quantity x price |
| a reserve | `capacity` | `(MW held - position) * h` | the product's price, $/MW per hour | quantity x price |
| `energy` or a reserve | `day-ahead energy`, `day-ahead capacity` | MW sold x h | the day-ahead price | quantity x price |
| a reserve | `deployment` | MWh called, negative for a downward reserve | the interval's energy price | quantity x price |
| any | `shortfall` | the part of an award not delivered (`curtail`) | 0 | 0 |
| `battery` | `degradation` | net MWh discharged | `throughput_cost_per_mwh` | -(quantity x price) |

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

## Worked interval with services

The same battery at 100 MWh for one quarter-hour: 20 MW of energy at $50, 30 MW of Reg-Up at
$8, 20 MW of ECRS at $6 and 10 MW of Reg-Down at $4. A fifth of the Reg-Up and half of the
Reg-Down are called, so the battery delivers 20 + 6 - 5 = 21 MW.

| Line | Quantity | Price | Amount |
|---|---|---|---|
| `energy` / `energy` | 5 MWh | $50 | +$250.00 |
| `REGUP` / `capacity` | 7.5 MW-h | $8 | +$60.00 |
| `REGUP` / `deployment` | 1.5 MWh | $50 | +$75.00 |
| `ECRS` / `capacity` | 5 MW-h | $6 | +$30.00 |
| `REGDN` / `capacity` | 2.5 MW-h | $4 | +$10.00 |
| `REGDN` / `deployment` | -1.25 MWh | $50 | -$62.50 |
| `battery` / `degradation` | 5.25 MWh | $5 | -$26.25 |

Stored energy ends at 100 - 5.25 / 0.9 = 94.17 MWh. Feasibility: upward power 70 of 100 MW;
stored energy needed (5 + 30 x 0.5 + 20 x 1) / 0.9 = 44.4 of 90 MWh available. Asserted in
`tests/test_ercot_rtcb.py`, with one case per feasibility rule under each policy.

## Checked against a linear program

`tests/lp.py` states the battery and the ERCOT real-time rules of this document as a linear
program and solves it for the best schedule over a day of the sample prices. It shares no
code with the simulator. The tests then give that schedule to the simulator under `strict`:
it must be accepted, and the ledger (market revenue plus degradation) must equal the
program's objective. A rule that the simulator and this document state differently would
fail one of the two.

The program is solved with nothing called from the services, and on limits 0.001 MW or MWh
inside the battery's, so that the solver's tolerance cannot place the schedule outside them.

## The demo

`make demo` settles a fixed clock schedule against three days of ERCOT prices committed in
`samples/` (their source is in `samples/README.md`): energy sold day-ahead for the evening,
then the whole plan in real time. The battery and the schedule are illustrative and chosen
by hand; the output is an example of a settlement, not a result.

## Determinism and resuming

`step` is a pure function of its arguments: no clock, no file, no random number. `run` is
`step` applied to consecutive intervals; an interval that does not start where the state
stands (a gap or an overlap) is an error.

`BatteryState` holds everything a run needs to continue and round-trips through JSON exactly.
A run stopped after any interval and continued from the saved state produces the same states
and the same ledger as one that never stopped. The same inputs give the same bytes from
`Result.to_json()` on Linux, macOS and Windows; a pinned digest in the tests holds this in
CI.
