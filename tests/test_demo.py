"""The demo on committed ERCOT prices, and the simulator against a linear program on them."""

import importlib.util
import itertools
import math
from pathlib import Path
from types import ModuleType

import pytest
from lp import best_schedule

from battery_sim import BatteryState, market_revenue, run
from battery_sim.markets import ErcotRtcb


def load_demo() -> ModuleType:
    path = Path(__file__).parent.parent / "examples" / "demo.py"
    spec = importlib.util.spec_from_file_location("demo", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


DEMO = load_demo()


def test_the_demo_settles_three_days_without_reducing_an_award() -> None:
    dam_lines, result = DEMO.settle()
    totals = result.summary()
    assert len(result.states) == 3 * 96
    assert totals.shortfalls == 0
    # Sold day-ahead: 46 MW for three evening hours on each of three days.
    assert math.fsum(line.quantity for line in dam_lines) == pytest.approx(3 * 3 * 46.0)
    assert market_revenue(dam_lines) == pytest.approx(12658.28)
    assert totals.market_revenue == pytest.approx(-14046.10, abs=0.005)
    assert totals.degradation == pytest.approx(-4320.0)
    text = DEMO.report(dam_lines, result)
    assert "12,658.28" in text
    assert "-14,046.10" in text


def test_the_sample_prices_are_whole_days() -> None:
    hourly = DEMO.read_prices("day_ahead_hourly.csv", DEMO.HOUR)
    quarters = DEMO.read_prices("real_time_15min.csv", DEMO.QUARTER)
    assert (len(hourly), len(quarters)) == (72, 288)
    for series in (hourly, quarters):
        for before, after in itertools.pairwise(series):
            assert before.interval.end == after.interval.start
    assert hourly[0].interval.start == quarters[0].interval.start


@pytest.mark.parametrize("soc", [20.0, 100.0, 185.0])
def test_the_simulator_settles_a_linear_programs_schedule_to_its_objective(soc: float) -> None:
    """Perfect foresight over the first sample day. The program and the simulator share no
    code: the schedule must be feasible in the simulator under `strict`, and the ledger must
    total what the program computed."""
    prices = DEMO.read_prices("real_time_15min.csv", DEMO.QUARTER)[:96]
    offers, objective = best_schedule(DEMO.BATTERY, soc, prices)
    state = BatteryState(t=prices[0].interval.start, soc_mwh=soc)
    totals = run(DEMO.BATTERY, state, offers, prices, ErcotRtcb()).summary()
    assert totals.shortfalls == 0
    assert totals.market_revenue + totals.degradation == pytest.approx(objective, rel=1e-9)
    assert objective > 0
