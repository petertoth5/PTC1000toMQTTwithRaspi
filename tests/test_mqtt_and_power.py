"""MQTT publishing, reconnect, and the power estimate."""
import pytest

from harness import OPEN, raw, switch_at

SUBSCRIBED = ["tempRoofOffsetByUser", "tempTankOffsetByUser",
              "tempRoofReference", "tempTankReference"]
PUMP = "test/pump/set"
POWER = "SunCollectorPower"


def watts(delta_c, litres=200, seconds=300):
    return litres * 4180 * delta_c / seconds


def test_connects_to_the_configured_broker_and_subscribes(project):
    client = project.simulation().run(samples=1, roof=20, tank=20)
    assert client.connected_to == ("test-broker", 1883)
    assert client.subscriptions == SUBSCRIBED
    assert set(client.callbacks) == set(SUBSCRIBED)


def test_reconnect_subscribes_again_and_republishes_offsets_retained(project):
    project.set_offset("Roof", "1.5")
    project.set_offset("Tank", "-2")
    client = project.simulation().run(samples=1, roof=20, tank=20)
    client.subscriptions.clear()
    before = len(client.published)
    client.on_connect(client, None, {}, 0)
    assert client.subscriptions == SUBSCRIBED
    assert [(m.topic, m.payload, m.retain) for m in client.published[before:]] == [
        ("RoofOffsetCurrent", 1.5, True), ("TankOffsetCurrent", -2.0, True)]


def test_refused_connection_does_not_subscribe(project, capsys):
    client = project.simulation().run(samples=1, roof=20, tank=20)
    client.subscriptions.clear()
    before = len(client.published)
    client.on_connect(client, None, {}, 5)
    assert client.subscriptions == []
    assert len(client.published) == before
    assert "rc=5" in capsys.readouterr().out


def test_temperatures_and_offsets_every_25_samples(project):
    client = project.simulation().run(samples=600, roof=50, tank=30)
    for topic, value, retain in [("TemperatureRoof", 50.0, False), ("TemperatureTank", 30.0, False)]:
        messages = [m for m in client.published if m.topic == topic]
        assert [m.sample for m in messages] == list(range(0, 600, 25))
        assert {(m.payload, m.retain) for m in messages} == {(value, retain)}
    for topic in ("RoofOffsetCurrent", "TankOffsetCurrent"):
        messages = [m for m in client.published if m.topic == topic]
        assert len(messages) == 25 and all(m.retain for m in messages)


# -- power estimate -----------------------------------------------------------

@pytest.mark.parametrize("args, expected", [
    ((30, 20.0, 21.0, 300, True), 418.0),
    ((200, 40.0, 40.5, 300, True), 200 * 4180 * 0.5 / 300),
    ((200, 40.0, 40.0, 300, True), 0),
    ((200, 41.0, 40.0, 300, True), 0),      # tank cooling
    ((200, 40.0, 41.0, 300, False), 0),     # something else heated the tank
])
def test_power_formula(project, args, expected):
    energy = project.load("AuxiliaryFeatures.EnergyProductionCalculation")
    assert energy.calculate_energy(*args) == pytest.approx(expected)


def test_power_is_published_every_300_seconds_from_the_tank_rise(project):
    client = project.simulation().run(samples=6100, roof=60,
                                      tank=switch_at(2600, 20, 21))
    power = [m for m in client.published if m.topic == POWER]
    assert [m.payload for m in power] == [0, pytest.approx(watts(1)), 0]
    start = client.published[0].time
    assert [m.time - start for m in power] == [pytest.approx(300 * n, abs=8) for n in (1, 2, 3)]


def test_no_power_when_the_pump_was_off(project):
    client = project.simulation().run(samples=4200, roof=18, tank=switch_at(2600, 20, 21))
    assert client.payloads(POWER) == [0, 0]


def test_no_power_value_before_a_tank_temperature_exists(project):
    main = project.load()
    client = project.hardware.modules()["paho.mqtt.client"].Client()
    main.power_calc_job(client)
    assert client.published == []


def test_power_is_counted_while_the_pump_keeps_running_between_thresholds(project):
    """Pump switched on, then the difference falls into the band: the last
    command is repeated, so the pump still runs and still heats the tank."""
    client = project.simulation().run(samples=4200,
                                      roof=switch_at(3000, 60, 26),
                                      tank=switch_at(2600, 20, 21))
    assert "off" not in client.payloads(PUMP)
    assert client.payloads(POWER)[1] == pytest.approx(watts(1))


def test_power_is_counted_when_the_pump_stopped_at_the_end_of_the_interval(project):
    client = project.simulation().run(samples=4200,
                                      roof=switch_at(3600, 60, 10),
                                      tank=switch_at(2600, 20, 21))
    assert client.payloads(POWER)[1] > 0


def test_power_is_counted_when_the_pump_ran_only_part_of_the_interval(project):
    roof = lambda s: 60 if 2200 <= s < 2600 else 10
    client = project.simulation().run(samples=4200, roof=roof, tank=switch_at(2600, 20, 21))
    assert client.payloads(POWER)[1] == pytest.approx(watts(1))


def test_pump_run_of_an_earlier_interval_does_not_count_for_a_later_one(project):
    """On until 150 s, then off. The tank is heated by something else at 690 s."""
    client = project.simulation().run(samples=6100, roof=switch_at(1000, 60, 10),
                                      tank=switch_at(4600, 20, 21))
    assert client.payloads(POWER) == [0, 0, 0]


def test_short_tank_dropout_does_not_lose_the_temperature_rise(project):
    tank = lambda s: 20 if s < 2550 else raw(OPEN) if s < 2560 else 21
    client = project.simulation().run(samples=4200, roof=60, tank=tank)
    assert client.payloads(POWER)[1] == pytest.approx(watts(1))


@pytest.mark.parametrize("fails, returns", [(2100, 2600), (3600, 4600)],
                         ids=["fault-between-two-estimates", "fault-during-an-estimate"])
def test_no_temperature_jump_is_counted_after_a_tank_fault(project, fails, returns):
    """The tank comes back 20 C warmer. Later it really warms by 1 C."""
    tank = lambda s: 20 if s < fails else raw(OPEN) if s < returns else 40 if s < 6600 else 41
    client = project.simulation().run(samples=8200, roof=80, tank=tank)
    power = client.payloads(POWER)
    assert power[-1] == pytest.approx(watts(1)), power
    assert set(power[:-1]) <= {0}, power
