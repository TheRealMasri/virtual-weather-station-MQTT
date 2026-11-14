from datetime import datetime, timezone

import pytest
from app.sensor import BME280Simulator, SCENARIOS


def test_sensor_respects_real_bme280_ranges_and_sequence():
    sensor = BME280Simulator(seed=5)
    readings = [sensor.read() for _ in range(150)]
    assert [r['sequence'] for r in readings] == list(range(1, 151))
    assert all(-40 <= r['temperature_c'] <= 85 for r in readings)
    assert all(0 <= r['humidity_pct'] <= 100 for r in readings)
    assert all(300 <= r['pressure_hpa'] <= 1100 for r in readings)
    assert all(r['source'] == 'simulation' for r in readings)
    assert all(datetime.fromisoformat(r['recorded_at']).utcoffset() is not None for r in readings)


def test_normal_environment_is_smooth():
    sensor = BME280Simulator(seed=5)
    readings = [sensor.read() for _ in range(50)]
    assert max(abs(b['temperature_c'] - a['temperature_c']) for a,b in zip(readings,readings[1:])) < 1
    assert max(abs(b['humidity_pct'] - a['humidity_pct']) for a,b in zip(readings,readings[1:])) < 2
    assert max(abs(b['pressure_hpa'] - a['pressure_hpa']) for a,b in zip(readings,readings[1:])) < 1


def test_storm_scenario_reduces_pressure_and_raises_humidity():
    sensor = BME280Simulator(seed=5)
    sensor.set_scenario('storm')
    for _ in range(90):
        reading = sensor.read()
    assert reading['pressure_hpa'] < 1000
    assert reading['humidity_pct'] > 75
    assert reading['scenario'] == 'storm'


def test_unknown_scenario_rejected():
    with pytest.raises(ValueError):
        BME280Simulator(scenario='earthquake')
    sensor = BME280Simulator()
    with pytest.raises(ValueError):
        sensor.set_scenario('earthquake')


def test_supported_scenarios_are_distinct():
    assert {'normal', 'heatwave', 'cold_front', 'storm'} == set(SCENARIOS)
