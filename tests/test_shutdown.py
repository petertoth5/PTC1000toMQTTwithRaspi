"""When the program stops, it switches the pump off."""
import pytest

from harness import FakeClient

RELAY = "RelayHandling.RelayHandling"
PUMP = "test/pump/set"
STOPS = pytest.mark.parametrize("how", ["spi-error", "ctrl-c", "sigterm"])


def test_pump_off_publishes_off_and_waits_up_to_2_seconds(project):
    relay = project.load(RELAY)
    client = FakeClient(project.hardware)
    relay.pump_off(client)
    assert [(m.topic, m.payload, m.retain, m.info.waited) for m in client.published] == [
        (PUMP, "off", False, [2])]


def test_pump_off_uses_the_settings(project):
    project.set_config(RELAY_COMMAND_TOPIC="house/pump", RELAY_OFF_PAYLOAD="0")
    relay = project.load(RELAY)
    client = FakeClient(project.hardware)
    relay.pump_off(client)
    assert [(m.topic, m.payload) for m in client.published] == [("house/pump", "0")]


def test_pump_off_does_not_crash_without_a_broker(project):
    project.hardware.broker_down = True
    relay = project.load(RELAY)
    client = FakeClient(project.hardware)
    relay.pump_off(client)
    assert [m.payload for m in client.published] == ["off"]


@STOPS
def test_pump_is_switched_off_when_the_program_stops(project, how):
    sim = project.simulation()
    after, _ = sim.run_until_stopped(at=100, how=how, roof=60, tank=20)
    assert [m.payload for m in sim.client.published if m.topic == PUMP and m.sample < 100][-1] == "on"
    commands = [m for m in after if m.topic == PUMP]
    assert commands, "no pump command while stopping"
    assert (commands[-1].payload, commands[-1].info.waited) == ("off", [2])


@STOPS
def test_stopping_without_a_broker_does_not_add_a_crash(project, how):
    project.hardware.broker_down = True
    sim = project.simulation()
    after, ended_with = sim.run_until_stopped(at=100, how=how, roof=60, tank=20)
    assert [m.payload for m in after if m.topic == PUMP][-1:] == ["off"]
    assert not isinstance(ended_with, RuntimeError), ended_with
