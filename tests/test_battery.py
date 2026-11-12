import json
from datetime import datetime, timedelta, timezone

import pytest
from conftest import T0, a_spec

from battery_sim import BatterySpec, BatteryState


@pytest.mark.parametrize(
    "changes",
    [
        {"p_discharge_max_mw": 0.0},
        {"p_charge_max_mw": -1.0},
        {"e_max_mwh": 0.0},
        {"soc_min_mwh": -1.0},
        {"soc_min_mwh": 190.0},
        {"soc_max_mwh": 201.0},
        {"eta_charge": 0.0},
        {"eta_discharge": 1.01},
        {"throughput_cost_per_mwh": -0.01},
        {"e_max_mwh": float("nan")},
        {"p_charge_max_mw": float("inf")},
        {"eta_charge": True},
    ],
)
def test_a_spec_that_is_not_a_battery_is_refused(changes: dict[str, float]) -> None:
    with pytest.raises(ValueError):
        a_spec(**changes)


def test_a_spec_is_frozen_and_stores_floats(spec: BatterySpec) -> None:
    with pytest.raises(AttributeError):
        spec.e_max_mwh = 1.0  # type: ignore[misc]
    assert isinstance(a_spec(e_max_mwh=200).e_max_mwh, float)
    assert a_spec(e_max_mwh=200).to_json() == spec.to_json()


def test_a_spec_round_trips_through_json_exactly() -> None:
    spec = a_spec(eta_charge=0.1 + 0.2, throughput_cost_per_mwh=1 / 3)
    assert BatterySpec.from_json(spec.to_json()) == spec
    assert BatterySpec.from_json(spec.to_json()).to_json() == spec.to_json()


def test_a_spec_with_a_missing_or_unknown_field_is_refused(spec: BatterySpec) -> None:
    data = spec.to_dict()
    with pytest.raises(ValueError, match="needs exactly"):
        BatterySpec.from_dict({**data, "colour": 1.0})
    del data["eta_charge"]
    with pytest.raises(ValueError, match="needs exactly"):
        BatterySpec.from_dict(data)


def test_charging_stores_less_and_discharging_draws_more(spec: BatterySpec) -> None:
    # 40 MW for 15 min is 10 MWh at the grid: 9 MWh stored, or 10 / 0.9 MWh drawn.
    assert spec.soc_after(100.0, -40.0, 0.25) == pytest.approx(109.0)
    assert spec.soc_after(100.0, 40.0, 0.25) == pytest.approx(100.0 - 10.0 / 0.9)
    assert spec.soc_after(100.0, 0.0, 0.25) == 100.0


def test_power_bounds_are_the_power_limits_or_the_room_left(spec: BatterySpec) -> None:
    assert spec.power_bounds(100.0, 0.25) == (100.0, 100.0)
    charge, discharge = spec.power_bounds(189.1, 1.0)  # 0.9 MWh of room: 1 MWh from the grid
    assert charge == pytest.approx(1.0)
    assert discharge == 100.0
    charge, discharge = spec.power_bounds(11.0, 1.0)  # 1 MWh above the minimum: 0.9 to the grid
    assert charge == 100.0
    assert discharge == pytest.approx(0.9)
    assert spec.power_bounds(10.0, 1.0)[1] == 0.0
    assert spec.power_bounds(190.0, 1.0)[0] == 0.0


def test_a_state_round_trips_through_json_exactly() -> None:
    state = BatteryState(t=T0, soc_mwh=0.1 + 0.2, charged_mwh=1 / 3, discharged_mwh=2 / 3)
    assert BatteryState.from_json(state.to_json()) == state
    assert json.loads(state.to_json())["t"] == "2026-01-01T00:00:00+00:00"


@pytest.mark.parametrize(
    "t",
    [
        datetime(2026, 1, 1),
        datetime(2026, 1, 1, tzinfo=timezone(timedelta(hours=-6))),
    ],
)
def test_a_state_not_in_utc_is_refused(t: datetime) -> None:
    with pytest.raises(ValueError, match="UTC"):
        BatteryState(t=t, soc_mwh=1.0)


def test_a_state_with_a_bad_number_or_time_is_refused() -> None:
    with pytest.raises(ValueError):
        BatteryState(t=T0, soc_mwh=-1.0)
    with pytest.raises(ValueError):
        BatteryState(t=T0, soc_mwh=float("nan"))
    with pytest.raises(ValueError, match="ISO 8601"):
        BatteryState.from_dict({"t": 0, "soc_mwh": 1.0, "charged_mwh": 0, "discharged_mwh": 0})
