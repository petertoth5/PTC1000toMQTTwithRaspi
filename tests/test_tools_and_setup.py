"""tools/, the settings mechanism, and starting the programs as documented."""
import math
import os
import re
import subprocess
import sys
import textwrap
import types

import pytest

from harness import CONFIG, REPO, SHORT

STAGES = REPO / "skills" / "solar-thermal-pump-controller"
EXAMPLE = ["--supply", "5.0", "--cold", "-40", "842.7", "--hot", "200", "1758.6"]
COLD, HOT = (-40, 842.7), (200, 1758.6)


def run_python(args, cwd, pythonpath=None):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
    env.pop("PYTHONPATH", None)
    if pythonpath:
        env["PYTHONPATH"] = str(pythonpath)
    # -S: no site-packages, so a really installed ADCDACPi (on a Pi) or paho is
    # never picked up and no hardware or broker is touched.
    return subprocess.run([sys.executable, "-S", *map(str, args)], cwd=cwd, env=env,
                          capture_output=True, text=True, timeout=60)


# -- divider_design -----------------------------------------------------------

def test_divider_output_is_the_one_shown_in_the_hardware_stage(project):
    document = (STAGES / "1-hardware.md").read_text(encoding="utf-8")
    shown = re.search(r"```\n(Suggested fixed resistor.*?)```", document, re.S).group(1)
    result = run_python([project.root / "tools" / "divider_design.py", *EXAMPLE], project.root)
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == shown.splitlines()


def test_divider_figures_of_the_3v3_option(project):
    tool = project.load("divider_design")
    result = tool.analyse(3.3, 3.3, 1200, COLD, HOT)
    assert (round(result["v_min"], 2), round(result["v_max"], 2)) == (1.34, 1.94)
    assert result["deg_c_per_count"] == pytest.approx(0.32, abs=0.005)
    assert result["warnings"] == []


@pytest.mark.parametrize("supply", [3.3, 5.0])
@pytest.mark.parametrize("r_low, r_high", [(842.7, 1758.6), (100, 180), (500, 60000), (8427, 17586)])
def test_suggested_resistor_is_the_widest_span_below_the_adc_limit(project, supply, r_low, r_high):
    tool = project.load("divider_design")

    def volts(r_fixed, r_sensor):
        return supply * r_fixed / (r_sensor + r_fixed)

    e24 = [round(step * 10 ** d) for d in range(1, 6) for step in tool.E24]
    allowed = [r for r in e24 if volts(r, r_low) <= 0.98 * 3.3]
    best = max(volts(r, r_low) - volts(r, r_high) for r in allowed)
    chosen = tool.suggest_r_fixed(supply, 3.3, r_low, r_high)
    assert chosen in allowed
    assert volts(chosen, r_low) - volts(chosen, r_high) == pytest.approx(best)


def test_divider_warns_about_clipping_and_about_shorts_on_5v(project):
    tool = project.load("divider_design")
    warnings = tool.analyse(5.0, 3.3, 1800, COLD, HOT)["warnings"]
    assert any("clips" in w for w in warnings) and any("short" in w for w in warnings)


def test_divider_accepts_a_falling_sensor_curve(project):
    tool = project.load("divider_design")
    result = tool.analyse(3.3, 3.3, 10000, (0, 32650), (100, 680))
    assert 0 < result["v_min"] < result["v_max"] < 3.3
    assert result["deg_c_per_count"] > 0 and math.isfinite(result["deg_c_per_count"])


def test_divider_says_so_when_no_resistor_fits(project):
    tool = project.load("divider_design")
    with pytest.raises(ValueError, match="no resistor"):
        tool.suggest_r_fixed(5.0, 3.3, 1.0, 2.0)


# -- check_adc ----------------------------------------------------------------

def test_check_adc_good_reading(project):
    tool = project.load("check_adc")
    result = tool.describe([2.632] * 50, 1200.0)
    assert result["status"] == "ok"
    assert result["ohm"] == pytest.approx(1079.6, abs=0.1)
    assert result["temp_c"] == pytest.approx(22.25, abs=0.05)
    assert result["spread_v"] == 0


@pytest.mark.parametrize("volts, status", [([0.0] * 50, "no signal"),
                                           ([SHORT] * 50, "at ADC limit")])
def test_check_adc_open_and_shorted(project, volts, status):
    tool = project.load("check_adc")
    result = tool.describe(volts, 1200.0)
    assert (result["status"], result["temp_c"]) == (status, None)


@pytest.mark.parametrize("volts, status", [
    ([0.04] * 50, "no signal"),
    ([0.0, 2.632] * 25, "unstable"),        # intermittent contact
    ([2.60, 2.71] * 25, "unstable"),        # 0.11 V spread
    ([2.60, 2.69] * 25, "ok"),              # 0.09 V spread
    ([2.632] * 49 + [SHORT], "at ADC limit"),
], ids=["almost-nothing", "intermittent", "spread-0.11", "spread-0.09", "one-clipped-sample"])
def test_check_adc_status(project, volts, status):
    tool = project.load("check_adc")
    assert tool.describe(volts, 1200.0)["status"] == status


@pytest.mark.parametrize("volts, ohm", [(0.06, 98800.0), (1.0, 4800.0)])
def test_check_adc_out_of_range_gives_the_resistance_but_no_temperature(project, volts, ohm):
    tool = project.load("check_adc")
    result = tool.describe([volts] * 50, 1200.0)
    assert (result["status"], result["temp_c"]) == ("out of range", None)
    assert result["ohm"] == pytest.approx(ohm)


def test_check_adc_does_not_pass_a_short_at_the_end_of_a_cable_on_3v3(project):
    """3.3 V option, sensor shorted behind 10 ohm of cable."""
    project.set_config(DIVIDER_SUPPLY_V=3.3)
    tool = project.load("check_adc")
    result = tool.describe([3.3 * 1200 / 1210] * 50, 1200.0)
    assert (result["status"], result["temp_c"]) == ("out of range", None)
    assert result["ohm"] == pytest.approx(10.0)


def test_check_adc_prints_bad_channels_without_crashing(project, capsys, monkeypatch):
    tool = project.load("check_adc")
    project.hardware.inputs = {1: lambda s: 0.06, 2: lambda s: 2.632}
    monkeypatch.setattr(tool, "time", types.SimpleNamespace(sleep=lambda s: None))
    monkeypatch.setattr(sys, "argv", ["check_adc.py", "--samples", "5"])
    tool.main()
    roof, tank = capsys.readouterr().out.splitlines()
    assert roof.startswith("IN1 roof:") and "out of range" in roof
    assert tank.startswith("IN2 tank:") and " ok" in tank


def test_check_adc_reports_both_channels_with_their_own_resistor(project, capsys, monkeypatch):
    tool = project.load("check_adc")
    project.hardware.inputs = {1: lambda s: 5.0 * 1200 / (1079.6 + 1200),
                               2: lambda s: 0.0}
    monkeypatch.setattr(tool, "time", types.SimpleNamespace(sleep=lambda s: None))
    monkeypatch.setattr(sys, "argv", ["check_adc.py", "--samples", "5"])
    tool.main()
    roof, tank = capsys.readouterr().out.splitlines()
    assert roof.startswith("IN1 roof:") and roof.endswith("ok, 1080 ohm, 22.3 C")
    assert tank == "IN2 tank: 0.000 V (spread 0.000 V) no signal"


# -- settings -----------------------------------------------------------------

def test_local_settings_override_only_what_they_set(project):
    project.local_config.write_text('MQTT_BROKER = "broker.example"\n', encoding="utf-8")
    config = project.load("collector_config")
    assert config.MQTT_BROKER == "broker.example"
    assert (config.MQTT_PORT, config.ROOF_FIXED_RESISTOR_OHM) == (1883, 1515.0)


def test_broken_import_inside_the_local_settings_is_not_hidden(project):
    project.local_config.write_text("import no_such_module_here\n", encoding="utf-8")
    with pytest.raises(ModuleNotFoundError, match="no_such_module_here"):
        project.load("collector_config")


@pytest.mark.parametrize("name, value", [
    ("SENSOR_MIN_C", -45), ("SENSOR_MAX_C", 205), ("TANK_MAX_C", 90),
    ("TANK_RESUME_C", 85), ("MAX_OFFSET_C", 30)])
def test_shipped_protection_settings(project, name, value):
    project.local_config.unlink()
    config = project.load("collector_config")
    assert getattr(config, name, None) == value


def test_example_local_settings_of_the_setup_stage_use_real_names(project):
    document = (STAGES / "2-setup.md").read_text(encoding="utf-8")
    example = re.search(r"```python\n(.*?)```", document, re.S).group(1)
    names = {}
    exec(example, {}, names)
    assert names and set(names) <= set(CONFIG)


# -- starting the programs as documented, in a new Python process -------------

ADC_FILE = """
class ADCDACPi:
    reads = 0
    def __init__(self, gain): pass
    def set_adc_refvoltage(self, v): pass
    def read_adc_voltage(self, channel, mode):
        ADCDACPi.reads += 1
        if ADCDACPi.reads > {limit}:
            raise {error}
        return 2.632
"""

CLIENT_FILE = """
class CallbackAPIVersion:
    VERSION1 = 1

class _Info:
    def wait_for_publish(self, timeout=None): pass

class Client:
    def __init__(self, *args): pass
    def connect(self, *args): pass
    def message_callback_add(self, *args): pass
    def loop_start(self): pass
    def loop_stop(self): pass
    def disconnect(self): pass
    def publish(self, topic, payload=None, qos=0, retain=False):
        print("PUBLISH", topic, payload, flush=True)
        return _Info()
"""

SCHEDULE_FILE = """
class _Job:
    def __getattr__(self, name): return self
    def __call__(self, *args): return self

def every(interval): return _Job()
def run_pending(): pass
"""


@pytest.fixture
def fake_packages(project):
    """paho and schedule as files; ADCDACPi.py in src/ as 2-setup.md step 7 allows."""
    folder = project.root / "fakes"
    (folder / "paho" / "mqtt").mkdir(parents=True)
    (folder / "paho" / "__init__.py").write_text("")
    (folder / "paho" / "mqtt" / "__init__.py").write_text("")
    (folder / "paho" / "mqtt" / "client.py").write_text(CLIENT_FILE)
    (folder / "schedule.py").write_text(SCHEDULE_FILE)

    def adc(limit, error="SystemExit(0)"):
        source = ADC_FILE.format(limit=limit, error=error)
        (project.root / "src" / "ADCDACPi.py").write_text(textwrap.dedent(source))

    return folder, adc


def test_main_program_starts_from_src_main(project, fake_packages):
    folder, adc = fake_packages
    adc(limit=4)
    project.set_config(TANK_FIXED_RESISTOR_OHM=1200.0)
    result = run_python(["HeatCollectorMain.py"], project.root / "src" / "main", folder)
    assert result.returncode == 0, result.stderr
    assert "PUBLISH TemperatureRoof 22.3" in result.stdout
    assert "PUBLISH TemperatureTank 22.3" in result.stdout


def test_crash_switches_the_pump_off_and_still_ends_with_an_error(project, fake_packages):
    """systemd restarts the service only if the exit status is not 0."""
    folder, adc = fake_packages
    adc(limit=60, error="OSError(5, 'SPI transfer failed')")
    result = run_python(["HeatCollectorMain.py"], project.root / "src" / "main", folder)
    assert result.returncode != 0
    commands = [line for line in result.stdout.splitlines()
                if line.startswith("PUBLISH test/pump/set")]
    assert commands and commands[-1] == "PUBLISH test/pump/set off", commands


def test_check_adc_prints_the_documented_lines_from_any_folder(project, fake_packages):
    folder, adc = fake_packages
    adc(limit=10_000)
    project.set_config(TANK_FIXED_RESISTOR_OHM=1200.0)
    result = run_python([project.root / "tools" / "check_adc.py", "--samples", "3"],
                        folder, folder)
    assert result.returncode == 0, result.stderr
    document = (STAGES / "2-setup.md").read_text(encoding="utf-8")
    shown = [line for line in document.splitlines() if re.match(r"IN[12] ", line)]
    assert result.stdout.splitlines() == shown
