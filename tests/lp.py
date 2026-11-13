"""A linear program for the best schedule of energy and services at known prices, written
from docs/MODEL.md and independent of the simulator's code. A dev dependency only (SciPy)."""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
from scipy.optimize import linprog  # type: ignore[import-untyped]

from battery_sim import BatterySpec, Offers, Prices
from battery_sim.markets.ercot_rtcb import DOWN, QUALIFICATION_HOURS, UP

# The program is solved for a battery this much smaller than the real one on every limit, so
# that the solver's own tolerance cannot put the schedule outside the simulator's.
MARGIN = 1e-3
SERVICES = (*UP, *DOWN)


def best_schedule(
    spec: BatterySpec, soc_mwh: float, prices: Sequence[Prices]
) -> tuple[list[Offers], float]:
    """The schedule that earns the most (market revenue less wear) with nothing called from
    the services, and what the program says it earns."""
    n, k = len(prices), len(SERVICES)
    # Per interval: discharge, charge, one award per service, stored energy at the start.
    width = 3 + k
    disc, chg, soc = 0, 1, 2 + k

    def at(t: int, column: int) -> int:
        return t * width + column

    cost = np.zeros(n * width)
    upper, upper_rhs, equal, equal_rhs = [], [], [], []

    def row(entries: dict[int, float]) -> np.ndarray:
        r = np.zeros(n * width)
        for index, value in entries.items():
            r[index] = value
        return r

    for t, p in enumerate(prices):
        h = p.interval.hours
        lasts = {s: max(QUALIFICATION_HOURS[s], h) for s in SERVICES}
        cost[at(t, disc)] = -(p.energy - spec.throughput_cost_per_mwh) * h
        cost[at(t, chg)] = p.energy * h
        for j, s in enumerate(SERVICES):
            cost[at(t, 2 + j)] = -p.reserves[s] * h
        ups = {at(t, 2 + j): 1.0 for j, s in enumerate(SERVICES) if s in UP}
        downs = {at(t, 2 + j): 1.0 for j, s in enumerate(SERVICES) if s in DOWN}
        # upward and downward power
        upper.append(row({at(t, disc): 1.0, at(t, chg): -1.0, **ups}))
        upper_rhs.append(spec.p_discharge_max_mw - MARGIN)
        upper.append(row({at(t, chg): 1.0, at(t, disc): -1.0, **downs}))
        upper_rhs.append(spec.p_charge_max_mw - MARGIN)
        # stored energy to sustain the upward awards, and room for the downward ones
        upper.append(
            row(
                {
                    at(t, disc): h / spec.eta_discharge,
                    **{i: lasts[SERVICES[i - at(t, 2)]] / spec.eta_discharge for i in ups},
                    at(t, soc): -1.0,
                }
            )
        )
        upper_rhs.append(-spec.soc_min_mwh - MARGIN)
        upper.append(
            row(
                {
                    at(t, chg): h * spec.eta_charge,
                    **{i: lasts[SERVICES[i - at(t, 2)]] * spec.eta_charge for i in downs},
                    at(t, soc): 1.0,
                }
            )
        )
        upper_rhs.append(spec.soc_max_mwh - MARGIN)
        # stored energy moves with the power
        moves = {
            at(t, soc): 1.0,
            at(t, disc): -h / spec.eta_discharge,
            at(t, chg): h * spec.eta_charge,
        }
        if t + 1 < n:
            equal.append(row({**moves, at(t + 1, soc): -1.0}))
            equal_rhs.append(0.0)
        else:  # the last interval must also end inside the battery
            upper.append(row({k_: -v for k_, v in moves.items()}))
            upper_rhs.append(-spec.soc_min_mwh - MARGIN)
            upper.append(row(moves))
            upper_rhs.append(spec.soc_max_mwh - MARGIN)
    equal.append(row({at(0, soc): 1.0}))
    equal_rhs.append(soc_mwh)

    solved = linprog(
        cost,
        A_ub=np.array(upper),
        b_ub=np.array(upper_rhs),
        A_eq=np.array(equal),
        b_eq=np.array(equal_rhs),
        bounds=(0, None),
        method="highs",
    )
    assert solved.status == 0, solved.message
    x = solved.x.reshape(n, width)
    offers = [
        Offers.schedule(
            p.interval,
            float(x[t, disc] - x[t, chg]),
            {s: float(x[t, 2 + j]) for j, s in enumerate(SERVICES) if x[t, 2 + j] > 0},
        )
        for t, p in enumerate(prices)
    ]
    assert all(min(x[t, disc], x[t, chg]) < 1e-9 for t in range(n)), (
        "charged and discharged at once"
    )
    return offers, -float(solved.fun)
