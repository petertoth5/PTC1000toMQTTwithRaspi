"""Offset and reference messages, and the offset files.

An offset is accepted only if finite and at most MAX_OFFSET_C (30) in size:
direct messages, reference results and file contents at start.
"""
import builtins
import io
import os

import pytest

from harness import OPEN, raw, switch_at

SENSORS = ["Roof", "Tank"]
MEASURED = {"Roof": 20.0, "Tank": 40.0}      # temperatures of the 'running' fixture


def offset_of(sim, sensor):
    return getattr(sim.main, f"{sensor}Offset")


def saved(sim, sensor):
    return float(sim.project.offset_file(sensor).read_text(encoding="utf-8"))


def reports(sim, sensor):
    return [(m.payload, m.retain) for m in sim.client.published
            if m.topic == f"{sensor}OffsetCurrent"]


# -- direct offset ------------------------------------------------------------

@pytest.mark.parametrize("sensor", SENSORS)
@pytest.mark.parametrize("payload, value", [("2.5", 2.5), (" -3\n", -3.0), ("0", 0.0),
                                            ("30", 30.0), ("-30", -30.0)])
def test_offset_is_applied_saved_and_reported(running, sensor, payload, value):
    before = len(reports(running, sensor))
    running.client.deliver(f"temp{sensor}OffsetByUser", payload)
    assert offset_of(running, sensor) == value
    assert saved(running, sensor) == value
    assert reports(running, sensor)[before:] == [(value, True)]


def test_offset_of_one_sensor_leaves_the_other(running):
    running.client.deliver("tempRoofOffsetByUser", "4")
    assert offset_of(running, "Tank") == 0.0
    assert saved(running, "Tank") == 0.0


@pytest.mark.parametrize("sensor", SENSORS)
@pytest.mark.parametrize("payload", [
    b"", b"abc", b"1,5", b"2.5 C", b"nan", b"inf", b"-inf", b"1e999", b"\xff\xfe"])
def test_invalid_offset_changes_nothing(running, sensor, payload):
    before = len(running.client.published)
    running.client.deliver(f"temp{sensor}OffsetByUser", payload)
    assert offset_of(running, sensor) == 0.0
    assert saved(running, sensor) == 0.0
    assert len(running.client.published) == before


@pytest.mark.parametrize("sensor", SENSORS)
@pytest.mark.parametrize("payload", ["30.1", "-30.1", "100.1", "-150", "1e308"])
def test_offset_larger_than_30_is_rejected(running, sensor, payload):
    running.client.deliver(f"temp{sensor}OffsetByUser", payload)
    assert offset_of(running, sensor) == 0.0
    assert saved(running, sensor) == 0.0


def test_offset_limit_comes_from_the_settings(project):
    project.set_config(MAX_OFFSET_C=5)
    sim = project.simulation()
    client = sim.run(samples=30, roof=20, tank=40)
    client.deliver("tempRoofOffsetByUser", "5")
    client.deliver("tempTankOffsetByUser", "6")
    assert (sim.main.RoofOffset, sim.main.TankOffset) == (5.0, 0.0)


def test_offsets_can_be_set_again_at_once_and_survive_a_restart(running):
    running.client.deliver("tempRoofOffsetByUser", "1")
    running.client.deliver("tempRoofOffsetByUser", "2")
    running.client.deliver("tempTankOffsetByUser", "-1.25")
    main = running.project.load()
    assert (main.RoofOffset, main.TankOffset) == (2.0, -1.25)


# -- reference temperature ----------------------------------------------------

@pytest.mark.parametrize("sensor", SENSORS)
def test_reference_sets_the_offset_to_the_difference(running, sensor):
    running.client.deliver(f"temp{sensor}Reference", str(MEASURED[sensor] + 2.3))
    assert offset_of(running, sensor) == pytest.approx(2.3)
    assert saved(running, sensor) == offset_of(running, sensor)
    assert reports(running, sensor)[-1] == (offset_of(running, sensor), True)


def test_reading_equals_the_reference_after_30_seconds_and_after_restart(project):
    project.set_offset("Roof", "1.0")
    sim = project.simulation()
    client = sim.run(samples=700, roof=20, tank=40,
                     events={400: lambda c: c.deliver("tempRoofReference", "25")})
    assert sim.main.RoofOffset == pytest.approx(5.0)
    assert client.payloads("TemperatureRoof")[-1] == 25.0
    assert project.load().RoofOffset == pytest.approx(5.0)


@pytest.mark.parametrize("sensor", SENSORS)
@pytest.mark.parametrize("payload, measured", [("-20", -5), ("120", 100)])
def test_reference_limits_are_accepted(project, sensor, payload, measured):
    sim = project.simulation()
    client = sim.run(samples=30, roof=measured, tank=measured)
    client.deliver(f"temp{sensor}Reference", payload)
    assert offset_of(sim, sensor) == pytest.approx(float(payload) - measured)


@pytest.mark.parametrize("sensor", SENSORS)
@pytest.mark.parametrize("payload, measured", [("-20.1", -5), ("120.1", 100)])
def test_reference_outside_its_range_is_rejected_although_the_offset_would_fit(
        project, sensor, payload, measured):
    sim = project.simulation()
    client = sim.run(samples=30, roof=measured, tank=measured)
    client.deliver(f"temp{sensor}Reference", payload)
    assert offset_of(sim, sensor) == 0.0
    assert saved(sim, sensor) == 0.0


@pytest.mark.parametrize("sensor", SENSORS)
@pytest.mark.parametrize("delta", [30.0, -30.0])
def test_reference_that_needs_an_offset_of_30_is_accepted(running, sensor, delta):
    running.client.deliver(f"temp{sensor}Reference", str(MEASURED[sensor] + delta))
    assert offset_of(running, sensor) == pytest.approx(delta)


@pytest.mark.parametrize("sensor", SENSORS)
@pytest.mark.parametrize("delta", [30.5, -30.5])
def test_reference_that_needs_an_offset_above_30_changes_nothing(running, sensor, delta):
    before = len(running.client.published)
    running.client.deliver(f"temp{sensor}Reference", str(MEASURED[sensor] + delta))
    assert offset_of(running, sensor) == 0.0
    assert saved(running, sensor) == 0.0
    assert len(running.client.published) == before


def test_reference_limit_counts_the_offset_already_in_use(project):
    project.set_offset("Roof", "20")
    sim = project.simulation()
    client = sim.run(samples=30, roof=20, tank=20)          # shows 40 C
    client.deliver("tempRoofReference", "55")               # would need 35
    assert sim.main.RoofOffset == 20.0


@pytest.mark.parametrize("sensor", SENSORS)
@pytest.mark.parametrize("payload", [
    b"-20.1", b"120.1", b"1000", b"", b"warm", b"nan", b"inf", b"\xff"])
def test_invalid_reference_changes_nothing_and_does_not_start_the_30_seconds(
        running, sensor, payload):
    running.client.deliver(f"temp{sensor}Reference", payload)
    assert offset_of(running, sensor) == 0.0
    assert saved(running, sensor) == 0.0
    running.client.deliver(f"temp{sensor}Reference", str(MEASURED[sensor] + 1))
    assert offset_of(running, sensor) == pytest.approx(1.0)


@pytest.mark.parametrize("sensor", SENSORS)
def test_retained_reference_is_ignored(running, sensor):
    """A retained message is an old reading, delivered again after a restart."""
    topic = f"temp{sensor}Reference"
    before = len(running.client.published)
    running.client.deliver(topic, str(MEASURED[sensor] + 3), retain=True)
    assert offset_of(running, sensor) == 0.0
    assert saved(running, sensor) == 0.0
    assert len(running.client.published) == before
    running.client.deliver(topic, str(MEASURED[sensor] + 1))
    assert offset_of(running, sensor) == pytest.approx(1.0)


@pytest.mark.parametrize("sensor", SENSORS)
def test_second_reference_within_30_seconds_is_ignored(running, sensor):
    topic = f"temp{sensor}Reference"
    running.client.deliver(topic, str(MEASURED[sensor] + 1))
    running.clock.now += 29.9
    running.client.deliver(topic, str(MEASURED[sensor] + 5))
    assert offset_of(running, sensor) == pytest.approx(1.0)
    running.clock.now += 0.2
    running.client.deliver(topic, str(MEASURED[sensor] + 5))
    assert offset_of(running, sensor) == pytest.approx(6.0)


def test_the_30_seconds_are_counted_per_sensor(running):
    running.client.deliver("tempRoofReference", "21")
    running.client.deliver("tempTankReference", "42")
    assert offset_of(running, "Roof") == pytest.approx(1.0)
    assert offset_of(running, "Tank") == pytest.approx(2.0)


def test_reference_before_the_first_reading_is_ignored(project):
    sim = project.simulation()
    client = sim.run(samples=100, roof=raw(OPEN), tank=40,
                     events={50: lambda c: c.deliver("tempRoofReference", "25")})
    assert sim.main.RoofOffset == 0.0
    assert set(client.payloads("RoofOffsetCurrent")) == {0.0}


def test_reference_right_after_a_direct_offset_does_not_correct_twice(running):
    """Raw roof reading 20 C. Offset 5 is set, then 25 C is sent as reference
    before the 30 s average has seen the new offset. The right offset stays 5."""
    running.client.deliver("tempRoofOffsetByUser", "5")
    running.clock.now += 1
    running.client.deliver("tempRoofReference", "25")
    assert offset_of(running, "Roof") == pytest.approx(5.0)


def test_direct_offset_blocks_references_for_30_seconds_only(project):
    sim = project.simulation()
    sim.run(samples=700, roof=20, tank=40, events={
        300: lambda c: c.deliver("tempRoofOffsetByUser", "5"),
        450: lambda c: c.deliver("tempRoofReference", "30"),    # 22 s later
        600: lambda c: c.deliver("tempRoofReference", "27")})   # 45 s later
    assert sim.main.RoofOffset == pytest.approx(7.0)


def test_direct_offset_of_one_sensor_does_not_block_the_other(running):
    running.client.deliver("tempRoofOffsetByUser", "5")
    running.client.deliver("tempTankReference", "41")
    assert offset_of(running, "Tank") == pytest.approx(1.0)


def test_reference_for_a_failed_sensor_is_ignored(project):
    sim = project.simulation()
    sim.run(samples=1000, roof=switch_at(300, 20, raw(OPEN)), tank=40,
            events={900: lambda c: c.deliver("tempRoofReference", "30")})
    assert sim.main.RoofOffset == 0.0


# -- offset files -------------------------------------------------------------

@pytest.mark.parametrize("sensor", SENSORS)
@pytest.mark.parametrize("content", ["", "abc", None, "45", "-30.5", "1e308", "nan", "inf"],
                         ids=["empty", "garbage", "missing", "45", "-30.5", "1e308", "nan", "inf"])
def test_program_runs_with_offset_0_and_a_warning_for_a_bad_offset_file(
        project, capsys, caplog, recwarn, sensor, content):
    """An empty file is what a power cut during a write leaves behind."""
    if content is None:
        project.offset_file(sensor).unlink()
    else:
        project.set_offset(sensor, content)
    sim = project.simulation()
    client = sim.run(samples=100, roof=60, tank=20)
    assert getattr(sim.main, f"{sensor}Offset") == 0.0
    assert client.payloads("TemperatureRoof")[-1] == 60.0
    assert client.payloads("TemperatureTank")[-1] == 20.0
    assert client.payloads("test/pump/set")[-1] == "on"
    output = capsys.readouterr()
    warned = output.out + output.err + caplog.text + " ".join(str(w.message) for w in recwarn)
    assert "offset" in warned.lower(), "no warning about the offset file"


@pytest.mark.parametrize("content", ["30", "-30", " 12.5\r\n"])
def test_offset_file_within_the_limit_is_used(project, content):
    project.set_offset("Roof", content)
    assert project.load().RoofOffset == float(content)


@pytest.mark.parametrize("failure", ["disk-full-while-writing", "rename-fails"])
def test_failed_save_keeps_the_previous_offset_file(running, monkeypatch, failure):
    """Saving is atomic: the old file stays until the new one is complete."""
    running.client.deliver("tempRoofOffsetByUser", "-12")

    def refuse(*args, **kwargs):
        raise OSError(28, "No space left on device")

    def failing(real_open):
        def opener(file, mode="r", *args, **kwargs):
            handle = real_open(file, mode, *args, **kwargs)
            if set(mode) & set("wax+"):
                handle.write = handle.writelines = refuse
            return handle
        return opener

    with monkeypatch.context() as broken:
        if failure == "rename-fails":
            broken.setattr(os, "replace", refuse)
            broken.setattr(os, "rename", refuse)
        else:
            broken.setattr(builtins, "open", failing(builtins.open))
            broken.setattr(io, "open", failing(io.open))
            broken.setattr(os, "write", refuse)
        running.client.deliver("tempRoofOffsetByUser", "-11")

    allowed = ("-12.0",) if failure == "disk-full-while-writing" else ("-12.0", "-11.0")
    assert running.project.offset_file("Roof").read_text(encoding="utf-8").strip() in allowed


@pytest.mark.parametrize("sensor", SENSORS)
def test_readings_recover_after_a_mistyped_huge_offset_is_corrected(project, sensor):
    """A wrong number is sent, then set back to 0. No restart."""
    topic = f"temp{sensor}OffsetByUser"
    client = project.simulation().run(samples=1200, roof=20, tank=40,
                                      events={100: lambda c: c.deliver(topic, "1e308"),
                                              500: lambda c: c.deliver(topic, "0")})
    assert client.payloads(f"Temperature{sensor}")[-1] == {"Roof": 20.0, "Tank": 40.0}[sensor]
    assert client.payloads("test/pump/set")[-1] == "off"
