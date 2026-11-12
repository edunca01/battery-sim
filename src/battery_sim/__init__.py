"""A deterministic simulator of a grid battery in a co-optimized energy and reserve market."""

from importlib.metadata import version

from battery_sim.battery import TOLERANCE_MWH, BatterySpec, BatteryState
from battery_sim.intervals import Interval
from battery_sim.ledger import DEGRADATION, Line, Summary
from battery_sim.market import Infeasible, Market, Violation
from battery_sim.offers import Awards, Offers, Prices, Segment, clear_energy
from battery_sim.sim import Result, run, step

__version__ = version("battery-sim")

__all__ = [
    "DEGRADATION",
    "TOLERANCE_MWH",
    "Awards",
    "BatterySpec",
    "BatteryState",
    "Infeasible",
    "Interval",
    "Line",
    "Market",
    "Offers",
    "Prices",
    "Result",
    "Segment",
    "Summary",
    "Violation",
    "__version__",
    "clear_energy",
    "run",
    "step",
]
