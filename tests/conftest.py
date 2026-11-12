from datetime import UTC, datetime, timedelta

import pytest

from battery_sim import BatterySpec, BatteryState

T0 = datetime(2026, 1, 1, tzinfo=UTC)
QUARTER = timedelta(minutes=15)
HOUR = timedelta(hours=1)


def a_spec(**changes: float) -> BatterySpec:
    """100 MW / 200 MWh, 10 to 190 MWh usable, 90 % each way, $5 per MWh discharged."""
    values = {
        "p_discharge_max_mw": 100.0,
        "p_charge_max_mw": 100.0,
        "e_max_mwh": 200.0,
        "soc_min_mwh": 10.0,
        "soc_max_mwh": 190.0,
        "eta_charge": 0.9,
        "eta_discharge": 0.9,
        "throughput_cost_per_mwh": 5.0,
    }
    return BatterySpec(**{**values, **changes})


@pytest.fixture
def spec() -> BatterySpec:
    return a_spec()


@pytest.fixture
def state() -> BatteryState:
    return BatteryState(t=T0, soc_mwh=100.0)
