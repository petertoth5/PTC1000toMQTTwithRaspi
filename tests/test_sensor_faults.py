"""Open, shorted and implausible sensor inputs.

A temperature outside SENSOR_MIN_C..SENSOR_MAX_C or a voltage at the ADC limit
is a bad sample. Per channel a counter goes +1 per bad and -1 per good sample
(0..50). At 50 the average is discarded, nothing is published for that sensor and
the pump is commanded off.
"""
import pytest

from harness import ADC_STEP_V, OPEN, SHORT, raw, switch_at

PUMP = "test/pump/set"
BASE = {"roof": 60, "tank": 20}             # pump on
FAILS_AT = 401
SETTLED = FAILS_AT + 74                     # fault (50) plus one publish period
SENSORS = ["roof", "tank"]
BAD_INPUTS = pytest.mark.parametrize("bad", [OPEN, SHORT], ids=["open", "shorted"])


def topic(sensor):
    return f"Temperature{sensor.title()}"


def messages(client, name):
    return [(m.sample, m.payload) for m in client.published if m.topic == name]


def last_screen(text):
    return text.split("\033[H\033[J")[-1]


# -- dead at startup ----------------------------------------------------------

@pytest.mark.parametrize("sensor", SENSORS)
def test_sensor_dead_at_startup_gives_off_and_no_temperature(project, sensor):
    temps = dict(BASE, **{sensor: raw(OPEN)})
    client = project.simulation().run(samples=600, **temps)
    assert messages(client, PUMP) == [(s, "off") for s in range(0, 600, 25)]
    assert client.payloads(topic(sensor)) == []


def test_no_temperature_message_without_a_temperature(project):
    """The topic carries degrees C (4-mqtt-ha.md), not empty messages."""
    client = project.simulation().run(samples=100, roof=raw(OPEN), tank=20)
    assert client.payloads("TemperatureRoof") == []


def test_fault_of_one_sensor_leaves_the_other_published(project):
    client = project.simulation().run(samples=600, roof=raw(OPEN), tank=20)
    assert messages(client, "TemperatureTank") == [(s, 20.0) for s in range(0, 600, 25)]


# -- the fault counter --------------------------------------------------------

def test_short_dropouts_of_an_open_contact_are_ignored(project):
    roof = lambda sample: raw(OPEN) if sample % 7 == 3 else 40
    client = project.simulation().run(samples=600, roof=roof, tank=20)
    assert client.payloads("TemperatureRoof")[-1] == 40.0
    assert set(client.payloads(PUMP)) == {"on"}


@BAD_INPUTS
@pytest.mark.parametrize("sensor", SENSORS)
def test_49_bad_samples_in_a_row_are_ignored(project, sensor, bad):
    temps = dict(BASE)
    temps[sensor] = lambda s: raw(bad) if FAILS_AT <= s < FAILS_AT + 49 else BASE[sensor]
    client = project.simulation().run(samples=700, **temps)
    assert messages(client, topic(sensor)) == [(s, float(BASE[sensor])) for s in range(0, 700, 25)]
    assert messages(client, PUMP) == [(s, "on") for s in range(0, 700, 25)]


@BAD_INPUTS
@pytest.mark.parametrize("sensor", SENSORS)
def test_the_50th_bad_sample_in_a_row_is_a_fault(project, sensor, bad):
    """Bad from sample 401 on: the 50th is sample 450, a publishing sample."""
    temps = dict(BASE)
    temps[sensor] = switch_at(FAILS_AT, BASE[sensor], raw(bad))
    client = project.simulation().run(samples=700, **temps)
    assert [s for s, _ in messages(client, topic(sensor))] == list(range(0, 450, 25))
    assert messages(client, PUMP) == [(s, "on" if s < 450 else "off") for s in range(0, 700, 25)]


def test_a_contact_that_is_mostly_bad_is_a_fault(project):
    """9 bad, 1 good: the counter goes up, although never 50 bad in a row.
    The good sample is never a publishing sample."""
    roof = lambda s: 60 if s < FAILS_AT or s % 10 == 3 else raw(OPEN)
    client = project.simulation().run(samples=1000, roof=roof, tank=20)
    assert client.payloads("TemperatureRoof", after_sample=500) == []
    assert set(client.payloads(PUMP, after_sample=500)) == {"off"}


@pytest.mark.parametrize("sensor", SENSORS)
def test_sensor_is_back_soon_after_a_long_fault_and_without_the_old_value(project, sensor):
    after = {"roof": 50, "tank": 30}[sensor]
    temps = dict(BASE)
    temps[sensor] = lambda s: BASE[sensor] if s < FAILS_AT else raw(OPEN) if s < 2000 else after
    client = project.simulation().run(samples=2500, **temps)
    back = [(s, value) for s, value in messages(client, topic(sensor)) if s >= 2000]
    assert back and back[0][0] <= 2100, "the counter must be capped at 50"
    assert {value for _, value in back} == {float(after)}
    assert set(client.payloads(PUMP, after_sample=2100)) == {"on"}


def test_after_a_fault_the_band_keeps_the_pump_off(project):
    """On, tank fault, tank back at 5 C below the roof: the last decision is off."""
    tank = lambda s: 20 if s < FAILS_AT else raw(OPEN) if s < 1000 else 55
    client = project.simulation().run(samples=1500, roof=60, tank=tank)
    assert set(client.payloads(PUMP, after_sample=SETTLED)) == {"off"}


# -- failure during operation -------------------------------------------------

@BAD_INPUTS
@pytest.mark.parametrize("sensor", SENSORS)
def test_pump_is_commanded_off_when_a_sensor_fails(project, sensor, bad):
    """Sunny day, pump on, then one sensor breaks."""
    temps = dict(BASE)
    temps[sensor] = switch_at(400, temps[sensor], raw(bad))
    client = project.simulation().run(samples=2000, **temps)
    assert set(client.payloads(PUMP, after_sample=SETTLED)) == {"off"}


@pytest.mark.parametrize("sensor", SENSORS)
def test_old_value_of_a_failed_sensor_is_not_published_as_current(project, sensor):
    temps = dict(BASE)
    temps[sensor] = switch_at(400, temps[sensor], raw(OPEN))
    client = project.simulation().run(samples=2000, **temps)
    assert client.payloads(topic(sensor), after_sample=SETTLED) == []


# -- screen -------------------------------------------------------------------

def test_screen_reports_a_sensor_problem(project, capsys):
    project.simulation().run(samples=101, roof=raw(OPEN), tank=20)
    assert "Sensor problem on roof!" in last_screen(capsys.readouterr().out)


def test_screen_does_not_say_everything_ok_with_a_sensor_problem(project, capsys):
    project.simulation().run(samples=101, roof=raw(OPEN), tank=20)
    assert "Everything OK" not in last_screen(capsys.readouterr().out)


def test_screen_says_everything_ok_without_a_problem_and_again_after_one(project, capsys):
    roof = lambda s: raw(OPEN) if 100 <= s < 300 else 40
    project.simulation().run(samples=501, roof=roof, tank=20)
    screens = capsys.readouterr().out.split("\033[H\033[J")
    for screen in (screens[5], screens[-1]):        # before and after the fault
        assert "Everything OK" in screen and "Sensor problem" not in screen


# -- shorted sensor and implausible voltages ----------------------------------

@pytest.mark.parametrize("volts", [ADC_STEP_V, 0.06, SHORT],
                         ids=["one-adc-step", "leaking-wire-60mV", "shorted-full-scale"])
@pytest.mark.parametrize("sensor", SENSORS)
def test_implausible_voltage_is_not_reported_as_temperature(project, sensor, volts):
    temps = {"roof": 30, "tank": 30, sensor: raw(volts)}
    client = project.simulation().run(samples=300, **temps)
    wrong = client.payloads(topic(sensor))
    assert wrong == [], f"published e.g. {wrong[:3]} C"
    assert set(client.payloads(PUMP)) == {"off"}


def test_shorted_tank_sensor_does_not_run_the_pump_at_night(project):
    client = project.simulation().run(samples=600, roof=5, tank=raw(SHORT))
    assert set(client.payloads(PUMP)) == {"off"}


def test_tank_sensor_shorting_during_operation_does_not_start_the_pump(project):
    client = project.simulation().run(samples=1200, roof=5, tank=switch_at(400, 40, raw(SHORT)))
    assert set(client.payloads(PUMP)) == {"off"}


def test_single_glitch_of_a_loose_roof_wire_does_not_start_the_pump(project):
    """One sample of one ADC step among 200 good ones, at night."""
    roof = lambda sample: raw(ADC_STEP_V) if sample == 410 else 5
    client = project.simulation().run(samples=800, roof=roof, tank=40)
    assert set(client.payloads(PUMP)) == {"off"}
