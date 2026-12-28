"""Voltage to temperature, and the noise filter."""
import math
import random

import pytest

from harness import divider_volts

CONVERTER = "TemperatureSensing.VoltageToTempConverter"
FILTER = "TemperatureSensing.TemperatureFilter"


@pytest.mark.parametrize("r_fixed", [1200.0, 1500.0])
@pytest.mark.parametrize("temp_c", [-40, -10, 0, 22.3, 60, 120, 200])
def test_voltage_converts_back_to_the_temperature(project, temp_c, r_fixed):
    converter = project.load(CONVERTER)
    volts = divider_volts(temp_c, r_fixed)
    assert converter.convertADCMeasurementToTemperature(volts, r_fixed) == pytest.approx(temp_c)


def test_zero_volt_is_reported_as_error(project):
    converter = project.load(CONVERTER)
    assert converter.convertADCMeasurementToTemperature(0.0, 1200.0) == converter.ERROR_RETURN_VALUE


@pytest.mark.parametrize("temp_c", [-44.9, 204.9])
def test_temperature_just_inside_the_sensor_window_is_accepted(project, temp_c):
    converter = project.load(CONVERTER)
    volts = divider_volts(temp_c, 1200.0)
    assert converter.convertADCMeasurementToTemperature(volts, 1200.0) == pytest.approx(temp_c)


@pytest.mark.parametrize("temp_c", [-100, -45.1, 205.1, 1000])
def test_temperature_outside_the_sensor_window_is_an_error(project, temp_c):
    converter = project.load(CONVERTER)
    volts = divider_volts(temp_c, 1200.0)
    assert converter.convertADCMeasurementToTemperature(volts, 1200.0) == converter.ERROR_RETURN_VALUE


def test_sensor_window_comes_from_the_settings(project):
    project.set_config(SENSOR_MIN_C=0, SENSOR_MAX_C=100)
    converter = project.load(CONVERTER)
    for temp_c in (-10, 120):
        volts = divider_volts(temp_c, 1200.0)
        assert converter.convertADCMeasurementToTemperature(volts, 1200.0) == converter.ERROR_RETURN_VALUE


@pytest.mark.parametrize("reference_v, r_fixed, volts, clipped", [
    (3.3, 3000.0, 3.27, False),
    (3.3, 3000.0, 3.29, True),      # 148 C if taken at face value
    (3.0, 2500.0, 2.97, False),
    (3.0, 2500.0, 2.99, True),      # 180 C if taken at face value
])
def test_reading_at_the_adc_limit_is_an_error_even_if_the_temperature_looks_fine(
        project, reference_v, r_fixed, volts, clipped):
    project.set_config(ADC_REFERENCE_V=reference_v)
    converter = project.load(CONVERTER)
    result = converter.convertADCMeasurementToTemperature(volts, r_fixed)
    assert (result == converter.ERROR_RETURN_VALUE) is clipped


def test_settings_of_the_installation_are_used(project):
    project.set_config(DIVIDER_SUPPLY_V=3.3, SENSOR_OHM_PER_C=4.0, SENSOR_OHM_AT_0C=1000.0)
    converter = project.load(CONVERTER)
    # 1200 ohm sensor on a 3.3 V divider with 1200 ohm: half the supply, 50 C.
    assert converter.convertADCMeasurementToTemperature(1.65, 1200.0) == pytest.approx(50.0)


def test_shipped_settings_keep_the_behaviour_of_the_reference_build(project):
    project.local_config.unlink()
    converter = project.load(CONVERTER)
    u = 2.6
    expected = ((5.0 * 1515.0 / u - 1515.0) - 994.667) / 3.817
    assert converter.convertADCMeasurementToTemperature(u, 1515.0) == pytest.approx(expected)


def test_straight_line_fit_stays_within_the_documented_error_of_pt1000(project):
    """3-measurement.md: up to about 2.4 C from a Pt1000 table."""
    converter = project.load(CONVERTER)
    worst = 0.0
    for temp_c in range(-40, 201):
        a, b, c = 3.9083e-3, -5.775e-7, -4.183e-12          # IEC 60751
        r = 1000 * (1 + a * temp_c + b * temp_c ** 2
                    + (c * (temp_c - 100) * temp_c ** 3 if temp_c < 0 else 0))
        volts = 5.0 * 1200.0 / (r + 1200.0)
        shown = converter.convertADCMeasurementToTemperature(volts, 1200.0)
        worst = max(worst, abs(shown - temp_c))
    assert worst <= 2.5


def test_each_channel_uses_its_own_resistor_and_offset(project):
    project.set_offset("Roof", "1.5\n")
    project.set_offset("Tank", "-2.0\r\n")
    client = project.simulation().run(samples=300, roof=55, tank=33)
    assert client.payloads("TemperatureRoof")[-1] == 56.5
    assert client.payloads("TemperatureTank")[-1] == 31.0


def test_adc_reference_of_the_installation_is_passed_to_the_board(project):
    project.set_config(ADC_REFERENCE_V=3.27)
    project.simulation().run(samples=1, roof=20, tank=20)
    assert project.hardware.adc_reference == 3.27


# -- filter -----------------------------------------------------------------

def test_empty_filter_has_no_average(project):
    module = project.load(FILTER)
    assert module.calculate_average(module.CircularBuffer(200)) is None


def test_filter_averages_only_the_newest_values(project):
    module = project.load(FILTER)
    buffer = module.CircularBuffer(3)
    for value in (100, 1, 2, 3):
        buffer.enqueue(value)
    assert buffer.size == 3
    assert module.calculate_average(buffer) == 2


def test_running_sum_does_not_drift_over_days_of_samples(project):
    module = project.load(FILTER)
    buffer = module.CircularBuffer(200)
    rng = random.Random(1)
    values = [rng.uniform(-20, 90) for _ in range(600_000)]   # about one day
    for value in values:
        buffer.enqueue(value)
    assert module.calculate_average(buffer) == pytest.approx(math.fsum(values[-200:]) / 200, abs=1e-6)


def test_filter_damps_noise_and_follows_a_change_within_200_samples(project):
    sim = project.simulation()
    noisy = lambda sample: (20 if sample < 400 else 30) + (2 if sample % 2 else -2)
    client = sim.run(samples=700, roof=noisy, tank=40)
    roof = [(m.sample, m.payload) for m in client.published if m.topic == "TemperatureRoof"]
    assert all(abs(value - 20) <= 0.1 for sample, value in roof if 200 <= sample < 400)
    assert all(abs(value - 30) <= 0.1 for sample, value in roof if sample >= 600)
