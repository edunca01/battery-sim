import battery_sim


def test_the_package_reports_its_version() -> None:
    assert battery_sim.__version__.startswith("0.")
