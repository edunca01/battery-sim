"""A deterministic simulator of a grid battery in a co-optimized energy and reserve market."""

from importlib.metadata import version

from battery_sim.battery import TOLERANCE_MWH, BatterySpec, BatteryState
from battery_sim.intervals import Interval
from battery_sim.ledger import (
    DEGRADATION,
    SHORTFALL,
    Line,
    Summary,
    degradation,
    market_revenue,
    revenue_by_product,
)
from battery_sim.market import Infeasible, Market, Violation
from battery_sim.offers import Awards, Offers, Prices, Segment, clear_energy, clear_reserves
from battery_sim.positions import DAY_AHEAD, Position, day_ahead, with_positions
from battery_sim.sim import Policy, Result, run, step

__version__ = version("battery-sim")

__all__ = [
    "DAY_AHEAD",
    "DEGRADATION",
    "SHORTFALL",
    "TOLERANCE_MWH",
    "Awards",
    "BatterySpec",
    "BatteryState",
    "Infeasible",
    "Interval",
    "Line",
    "Market",
    "Offers",
    "Policy",
    "Position",
    "Prices",
    "Result",
    "Segment",
    "Summary",
    "Violation",
    "__version__",
    "clear_energy",
    "clear_reserves",
    "day_ahead",
    "degradation",
    "market_revenue",
    "revenue_by_product",
    "run",
    "step",
    "with_positions",
]
