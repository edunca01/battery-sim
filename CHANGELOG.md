# Changelog

Format: [Keep a Changelog](https://keepachangelog.com). Versioning: SemVer. A change that
alters any ledger for the same inputs is at least a minor version and is listed under
**Ledger**.

## [Unreleased]

## [0.1.0] - 2026-11-12

The first release: a deterministic simulator of a grid battery as a price-taker in ERCOT's
real-time market after RTC+B, with day-ahead positions.

### Added
- **The battery:** `BatterySpec` and `BatteryState`; power limits, a stored-energy window,
  charge and discharge efficiencies and a throughput cost.
- **Offers and clearing:** priced segments to sell, to buy and to hold each reserve;
  price-taker clearing at the realised prices.
- **The simulator:** `step` (pure, one interval) and `run` (a fold of `step`); a run split at
  any interval and resumed gives the same ledger.
- **Infeasible awards:** `strict` raises `Infeasible` and leaves the state unchanged;
  `curtail` reduces awards in a stated order and writes a `shortfall` line for each
  reduction. The summary counts them.
- **Markets:** `EnergyOnly`, and `ErcotRtcb` with Reg-Up, Reg-Down, RRS, ECRS and Non-Spin:
  joint power limits, stored energy to sustain each award for its duration, deployment as a
  share of the award, and real-time settlement of energy and capacity. Every rule is cited
  in `docs/MODEL.md`.
- **Day ahead:** `day_ahead` clears hourly offers into positions; real time settles the
  difference between its awards and the position.
- **The ledger:** one line per interval, product and kind. Market revenue and degradation
  are reported apart and never summed.
- **Samples and demo:** three days of public ERCOT prices (HB_NORTH, day-ahead and real
  time) and `make demo`.

### Ledger
- The ledgers of two reference runs are pinned by digest in the tests, on Linux, macOS and
  Windows. From this release on, a change to either is at least a minor version.

### Not modelled
- Listed first in `docs/MODEL.md`: among others price impact, the network and congestion,
  fees and uplift, self-discharge, and dispatch inside the settlement interval.
