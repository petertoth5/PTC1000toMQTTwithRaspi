"""Pump rule: on above tank + 7 C, off below tank + 3 C, the last decision in
between (off if there is none). A command every time. Off from TANK_MAX_C until
the tank is below TANK_RESUME_C.
"""
import pytest

from harness import FakeClient, switch_at

RELAY = "RelayHandling.RelayHandling"
PUMP = "test/pump/set"
STATE = {"on": "Relay ON", "off": "Relay OFF"}


def decide(project, temperatures):
    """Call the rule with each (roof, tank) in turn on one freshly loaded module."""
    relay = project.load(RELAY)
    client = FakeClient(project.hardware)
    returned = [relay.temperature_control(roof, tank, client) for roof, tank in temperatures]
    assert {(m.topic, m.retain) for m in client.published} <= {(project._config["RELAY_COMMAND_TOPIC"], False)}
    return [m.payload for m in client.published], returned


def check(project, steps):
    """steps: (roof, tank, expected command)."""
    payloads, returned = decide(project, [(roof, tank) for roof, tank, _ in steps])
    expected = [command for _, _, command in steps]
    assert payloads == expected
    assert returned == [STATE[command] for command in expected]


@pytest.mark.parametrize("roof, tank, command", [
    (80.0, 20.0, "on"),
    (27.1, 20.0, "on"),
    (27.0, 20.0, "off"),    # exactly the on threshold, no earlier decision
    (25.0, 20.0, "off"),
    (23.0, 20.0, "off"),
    (22.9, 20.0, "off"),
    (5.0, 40.0, "off"),
    (-3.0, -12.0, "on"),
])
def test_first_decision(project, roof, tank, command):
    check(project, [(roof, tank, command)])


def test_between_the_thresholds_the_last_decision_is_repeated(project):
    check(project, [(30, 20, "on"), (25, 20, "on"), (27, 20, "on"), (23, 20, "on"),
                    (22.9, 20, "off"), (23, 20, "off"), (27, 20, "off"), (27.1, 20, "on")])


@pytest.mark.parametrize("roof, tank", [(None, 20.0), (60.0, None), (None, None)])
def test_off_without_both_temperatures(project, roof, tank):
    check(project, [(60, 20, "on"), (roof, tank, "off")])


def test_thresholds_topic_and_payloads_come_from_the_settings(project):
    project.set_config(PUMP_ON_DELTA_C=10, PUMP_OFF_DELTA_C=1,
                       RELAY_COMMAND_TOPIC="house/pump", RELAY_ON_PAYLOAD="1",
                       RELAY_OFF_PAYLOAD="0")
    payloads, returned = decide(project, [(29.0, 20), (31.0, 20), (29.0, 20), (20.5, 20)])
    assert payloads == ["0", "1", "1", "0"]
    assert returned == ["Relay OFF", "Relay ON", "Relay ON", "Relay OFF"]


def test_shipped_thresholds_are_the_documented_ones(project):
    project.local_config.unlink()
    config = project.load("collector_config")
    assert (config.PUMP_ON_DELTA_C, config.PUMP_OFF_DELTA_C) == (7, 3)


# -- tank maximum -------------------------------------------------------------

def test_hot_tank_forces_the_pump_off_until_it_has_cooled(project):
    check(project, [(150, 89.9, "on"), (150, 90, "off"), (150, 89.9, "off"),
                    (150, 87, "off"), (150, 85, "off"), (150, 84.9, "on")])


def test_hot_tank_from_the_start(project):
    check(project, [(150, 95, "off"), (150, 86, "off"), (150, 84, "on")])


def test_after_the_tank_maximum_the_band_keeps_the_pump_off(project):
    check(project, [(150, 80, "on"), (150, 91, "off"), (89, 84, "off")])


def test_tank_maximum_comes_from_the_settings(project):
    project.set_config(TANK_MAX_C=60, TANK_RESUME_C=55)
    check(project, [(100, 59, "on"), (100, 60, "off"), (100, 55, "off"), (100, 54.9, "on")])


def test_main_loop_respects_the_tank_maximum(project):
    def tank(sample):
        if sample < 500:
            return 80       # on
        if sample < 1000:
            return 92       # forced off
        if sample < 1500:
            return 87       # still off
        return 82           # on again

    client = project.simulation().run(samples=2000, roof=150, tank=tank)
    settled = [set(client.payloads(PUMP)[start // 25:(start + 250) // 25])
               for start in (250, 750, 1250, 1750)]
    assert settled == [{"on"}, {"off"}, {"off"}, {"on"}]


# -- main loop ----------------------------------------------------------------

def test_main_loop_hysteresis_over_a_day(project):
    """Cold, sunny, band, evening, band: the band repeats the last decision."""
    def roof(sample):
        if sample < 500:
            return 20       # off
        if sample < 1000:
            return 50       # on
        if sample < 1500:
            return 25       # band
        if sample < 2000:
            return 18       # off
        return 25           # band

    client = project.simulation().run(samples=2500, roof=roof, tank=20)
    commands = [(m.sample, m.payload) for m in client.published if m.topic == PUMP]
    assert [sample for sample, _ in commands] == list(range(0, 2500, 25))
    settled = {start: {p for s, p in commands if start <= s < start + 250}
               for start in (250, 750, 1250, 1750, 2250)}
    assert settled == {250: {"off"}, 750: {"on"}, 1250: {"on"}, 1750: {"off"}, 2250: {"off"}}


def test_starting_inside_the_band_sends_off(project):
    client = project.simulation().run(samples=500, roof=25, tank=20)
    assert [(m.sample, m.payload) for m in client.published if m.topic == PUMP] == [
        (s, "off") for s in range(0, 500, 25)]


def test_command_is_repeated_every_25_samples_and_not_retained(project):
    client = project.simulation().run(samples=500, roof=60, tank=20)
    commands = [m for m in client.published if m.topic == PUMP]
    assert [m.sample for m in commands] == list(range(0, 500, 25))
    assert {(m.payload, m.retain) for m in commands} == {("on", False)}


def test_pump_follows_the_average_not_a_single_noisy_sample(project):
    """One 100 C outlier in 200 samples shifts the average by 0.4 C only."""
    roof = lambda sample: 100 if sample == 410 else 22
    client = project.simulation().run(samples=800, roof=roof, tank=20)
    assert set(client.payloads(PUMP)) == {"off"}


def test_pump_turns_off_after_the_sun_is_gone(project):
    client = project.simulation().run(samples=900, roof=switch_at(400, 60, 15), tank=30)
    assert client.payloads(PUMP)[-1] == "off"
