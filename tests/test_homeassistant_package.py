"""The Home Assistant package must fit the program. Needs PyYAML."""
import re

import pytest

from harness import REPO, switch_at

yaml = pytest.importorskip("yaml")

PACKAGE = yaml.safe_load(
    (REPO / "homeassistant" / "heat_collector.yaml").read_text(encoding="utf-8"))
SENSORS = PACKAGE["mqtt"]["sensor"]
NUMBERS = PACKAGE["mqtt"]["number"]


@pytest.fixture
def client(project):
    return project.simulation().run(samples=4200, roof=60, tank=switch_at(2600, 20, 21))


def test_every_sensor_topic_is_published_often_enough_not_to_expire(client):
    for sensor in SENSORS:
        times = [m.time for m in client.published if m.topic == sensor["state_topic"]]
        assert len(times) >= 2, sensor["name"]
        longest_gap = max(b - a for a, b in zip(times, times[1:]))
        assert longest_gap < sensor["expire_after"], sensor["name"]


def test_every_number_topic_is_one_the_program_listens_to(client):
    assert sorted(n["command_topic"] for n in NUMBERS) == sorted(client.subscriptions)


def test_offset_states_are_published_retained(client):
    states = [n["state_topic"] for n in NUMBERS if "state_topic" in n]
    assert len(states) == 2
    for topic in states:
        messages = [m for m in client.published if m.topic == topic]
        assert messages and all(m.retain for m in messages)


def numbers_for(kind):
    return [n for n in NUMBERS if kind in n["command_topic"]]


def sensor_of(number):
    return "Roof" if "Roof" in number["command_topic"] else "Tank"


@pytest.mark.parametrize("limit, temp_c", [("min", -5), ("max", 100)])
def test_reference_range_of_the_entities_is_accepted_by_the_program(project, limit, temp_c):
    sim = project.simulation()
    client = sim.run(samples=30, roof=temp_c, tank=temp_c)
    assert len(numbers_for("Reference")) == 2
    for number in numbers_for("Reference"):
        client.deliver(number["command_topic"], str(number[limit]))
        offset = getattr(sim.main, f"{sensor_of(number)}Offset")
        assert offset == pytest.approx(number[limit] - temp_c)


def test_offset_entities_offer_minus_30_to_30():
    assert [(n["min"], n["max"]) for n in numbers_for("Offset")] == [(-30, 30)] * 2


@pytest.mark.parametrize("limit", ["min", "max"])
def test_offset_range_of_the_entities_is_accepted_by_the_program(project, limit):
    sim = project.simulation()
    client = sim.run(samples=30, roof=20, tank=40)
    for number in numbers_for("Offset"):
        client.deliver(number["command_topic"], str(number[limit]))
        assert getattr(sim.main, f"{sensor_of(number)}Offset") == number[limit]


def test_temperature_difference_is_unavailable_without_both_temperatures():
    """Only checks that both sensors are part of the availability template;
    Home Assistant itself is not run."""
    sensors = [s for block in PACKAGE["template"] for s in block.get("sensor", [])]
    [difference] = [s for s in sensors if "Difference" in s["name"]]
    availability = difference.get("availability", "")
    for entity in ("sensor.temperatureroofsensor", "sensor.temperaturetanksensor"):
        assert entity in availability


def test_referenced_entities_are_defined_by_the_package():
    defined = {"sensor." + s["name"].lower() for s in SENSORS}
    text = yaml.safe_dump({"template": PACKAGE["template"], "source": PACKAGE["sensor"][0]["source"]})
    referenced = set(re.findall(r"sensor\.temperature\w+sensor|sensor\.suncollectorpowersensor", text))
    assert len(referenced) == 3 and referenced <= defined


def test_unique_ids_of_existing_entities_are_unchanged():
    ids = {e["unique_id"] for e in SENSORS + NUMBERS if "unique_id" in e}
    assert ids == {"TemperatureTankSensor_001", "TemperatureRoofkSensor_001",
                   "RoofReferenceTemperature_001", "TankReferenceTemperature_001"}
