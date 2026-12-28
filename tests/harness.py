"""Small fakes for the ADC, the MQTT client, the scheduler and the clock.

Every test works on a temporary copy of src/ and tools/, so the calibration
files of the repository are never written and a collector_config_local.py of the
developer is never used.
"""
import importlib
import shutil
import signal
import sys
import types
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

# Explicit settings for all tests. Roof and tank resistors differ on purpose, so
# that a swapped channel shows up.
CONFIG = {
    "MQTT_BROKER": "test-broker",
    "MQTT_PORT": 1883,
    "RELAY_COMMAND_TOPIC": "test/pump/set",
    "RELAY_ON_PAYLOAD": "on",
    "RELAY_OFF_PAYLOAD": "off",
    "PUMP_ON_DELTA_C": 7,
    "PUMP_OFF_DELTA_C": 3,
    "DIVIDER_SUPPLY_V": 5.0,
    "ROOF_FIXED_RESISTOR_OHM": 1200.0,
    "TANK_FIXED_RESISTOR_OHM": 1500.0,
    "ADC_REFERENCE_V": 3.3,
    "SENSOR_OHM_PER_C": 3.817,
    "SENSOR_OHM_AT_0C": 994.667,
    "WATER_VOLUME_LITRES": 200,
    "SENSOR_MIN_C": -45,
    "SENSOR_MAX_C": 205,
    "TANK_MAX_C": 90,
    "TANK_RESUME_C": 85,
    "MAX_OFFSET_C": 30,
}

SAMPLE_SECONDS = 0.15
ADC_STEP_V = 3.3 / 4096
OPEN = 0.0                      # broken wire: the fixed resistor pulls to GND
SHORT = 4095 * ADC_STEP_V       # shorted sensor on 5 V: the 12-bit ADC clips

PROGRAM_MODULES = (
    "collector_config", "collector_config_local", "HeatCollectorMain",
    "SensorManagement", "TemperatureSensing", "RelayHandling",
    "AuxiliaryFeatures", "check_adc", "divider_design",
)


def divider_volts(temp_c, r_fixed, supply=5.0):
    """Voltage on the ADC input for a sensor on the straight-line curve."""
    r_sensor = CONFIG["SENSOR_OHM_PER_C"] * temp_c + CONFIG["SENSOR_OHM_AT_0C"]
    return supply * r_fixed / (r_sensor + r_fixed)


def forget_program_modules():
    for name in list(sys.modules):
        if name.split(".")[0] in PROGRAM_MODULES:
            del sys.modules[name]


class StopSimulation(Exception):
    pass


class Clock:
    def __init__(self):
        self.now = 1000.0

    def monotonic(self):
        return self.now


class MessageInfo:
    """What publish() of paho returns."""

    def __init__(self, hardware):
        self.hardware = hardware
        self.rc = 0
        self.mid = 0
        self.waited = []

    def wait_for_publish(self, timeout=None):
        self.waited.append(timeout)
        if self.hardware.broker_down:
            raise RuntimeError("Message publish failed: The client is not currently connected.")

    def is_published(self):
        return not self.hardware.broker_down


class Published:
    def __init__(self, time, sample, topic, payload, retain, info):
        self.time = time
        self.sample = sample
        self.topic = topic
        self.payload = payload
        self.retain = retain
        self.info = info


class FakeClient:
    """Records what the program does with the MQTT client."""

    def __init__(self, hardware, *args):
        self.hardware = hardware
        self.published = []
        self.shutdown = []          # published while a simulation was being ended
        self.subscriptions = []
        self.callbacks = {}
        self.connected_to = None
        self.on_connect = None
        self.on_publish = None

    def connect(self, host, port, keepalive):
        self.connected_to = (host, port)

    def message_callback_add(self, topic, callback):
        self.callbacks[topic] = callback

    def subscribe(self, topic):
        self.subscriptions.append(topic)

    def loop_start(self):
        self.on_connect(self, None, {}, 0)

    def loop_stop(self):
        pass

    def disconnect(self):
        pass

    def publish(self, topic, payload=None, qos=0, retain=False):
        info = MessageInfo(self.hardware)
        self.published.append(Published(self.hardware.clock.now, self.hardware.sample,
                                        topic, payload, retain, info))
        return info

    def deliver(self, topic, payload, retain=False):
        """A message from the broker, only for subscribed topics."""
        assert topic in self.subscriptions, f"program did not subscribe to {topic}"
        if isinstance(payload, str):
            payload = payload.encode()
        message = types.SimpleNamespace(topic=topic, payload=payload, retain=retain, qos=0)
        self.callbacks[topic](self, None, message)

    def payloads(self, topic, after_sample=-1):
        return [m.payload for m in self.published
                if m.topic == topic and m.sample > after_sample]


class Scheduler:
    """The part of the 'schedule' package that the program uses, on the fake clock."""

    def __init__(self, clock):
        self.clock = clock
        self.jobs = []

    def every(self, interval):
        def do(function, *args):
            self.jobs.append([self.clock.now + interval, interval, function, args])
        return types.SimpleNamespace(seconds=types.SimpleNamespace(do=do))

    def run_pending(self):
        for job in self.jobs:
            if self.clock.now >= job[0]:
                job[2](*job[3])
                job[0] = self.clock.now + job[1]


class Hardware:
    """ADC inputs, MQTT clients, scheduler and clock of one simulated Pi."""

    def __init__(self):
        self.clock = Clock()
        self.sample = 0
        self.inputs = {1: lambda sample: 0.0, 2: lambda sample: 0.0}
        self.clients = []
        self.scheduler = Scheduler(self.clock)
        self.adc_reference = None
        self.broker_down = False

    def modules(self):
        hardware = self

        class ADCDACPi:
            def __init__(self, gain):
                pass

            def set_adc_refvoltage(self, voltage):
                hardware.adc_reference = voltage

            def read_adc_voltage(self, channel, mode):
                assert mode == 0, "the dividers are wired single-ended"
                return hardware.inputs[channel](hardware.sample)

        def new_client(*args):
            client = FakeClient(hardware, *args)
            hardware.clients.append(client)
            return client

        adc = types.ModuleType("ADCDACPi")
        adc.ADCDACPi = ADCDACPi
        paho = types.ModuleType("paho")
        paho.mqtt = types.ModuleType("paho.mqtt")
        client = types.ModuleType("paho.mqtt.client")
        client.Client = new_client
        client.CallbackAPIVersion = types.SimpleNamespace(VERSION1=1)
        paho.mqtt.client = client
        schedule = types.ModuleType("schedule")
        schedule.every = self.scheduler.every
        schedule.run_pending = self.scheduler.run_pending
        return {"ADCDACPi": adc, "paho": paho, "paho.mqtt": paho.mqtt,
                "paho.mqtt.client": client, "schedule": schedule}


class Project:
    """A temporary copy of the program with its own settings and offset files."""

    def __init__(self, root, monkeypatch):
        self.root = root
        self.monkeypatch = monkeypatch
        self.hardware = Hardware()
        skip = shutil.ignore_patterns("__pycache__", "collector_config_local.py", "ADCDACPi.py")
        shutil.copytree(REPO / "src", root / "src", ignore=skip)
        shutil.copytree(REPO / "tools", root / "tools", ignore=skip)
        self.set_config(**CONFIG)
        self.set_offset("Roof", "0.0")
        self.set_offset("Tank", "0.0")

    # -- files ----------------------------------------------------------------
    @property
    def local_config(self):
        return self.root / "src" / "collector_config_local.py"

    def set_config(self, **values):
        current = dict(getattr(self, "_config", {}))
        current.update(values)
        self._config = current
        self.local_config.write_text(
            "".join(f"{name} = {value!r}\n" for name, value in current.items()),
            encoding="utf-8")

    def offset_file(self, sensor):
        return self.root / "src" / "main" / f"{sensor}Offset.txt"

    def set_offset(self, sensor, text):
        self.offset_file(sensor).write_text(text, encoding="utf-8")

    # -- loading --------------------------------------------------------------
    def load(self, name="HeatCollectorMain"):
        """Import a program module freshly, as after a restart."""
        forget_program_modules()
        for module_name, module in self.hardware.modules().items():
            self.monkeypatch.setitem(sys.modules, module_name, module)
        src = self.root / "src"
        self.monkeypatch.setattr(sys, "path", [str(src / "main"), str(src),
                                               str(self.root / "tools")] + sys.path)
        self.monkeypatch.chdir(src / "main")
        importlib.invalidate_caches()
        return importlib.import_module(name)

    def simulation(self):
        return Simulation(self, self.load())


class Simulation:
    """Runs the real main loop for a number of samples on the fake hardware."""

    def __init__(self, project, main):
        self.project = project
        self.main = main
        self.hardware = project.hardware
        self.clock = project.hardware.clock
        self.client = None

    def _source(self, value, r_fixed_name):
        """A number is a temperature in C, ('volts', u) a raw voltage, a function
        gets the sample number and returns one of the two."""
        r_fixed = self.project._config[r_fixed_name]
        supply = self.project._config["DIVIDER_SUPPLY_V"]

        def read(sample):
            v = value(sample) if callable(value) else value
            if isinstance(v, tuple):
                return v[1]
            return divider_volts(v, r_fixed, supply)

        return read

    def _wire(self, roof, tank):
        self.hardware.inputs[1] = self._source(roof, "ROOF_FIXED_RESISTOR_OHM")
        self.hardware.inputs[2] = self._source(tank, "TANK_FIXED_RESISTOR_OHM")

    def _fake_time(self, after_sample):
        """Replace the program's clock; after_sample() runs between two samples."""
        def sleep(seconds):
            assert seconds == SAMPLE_SECONDS
            self.clock.now += seconds
            self.hardware.sample += 1
            after_sample()

        self.main.time = types.SimpleNamespace(sleep=sleep, monotonic=self.clock.monotonic)

    def run(self, samples, roof, tank, events=None):
        """events: {sample number: function(client)}, called between two samples.

        What the program publishes while being ended (the pump off on shutdown)
        is moved from client.published to client.shutdown."""
        events = events or {}
        hardware = self.hardware
        self._wire(roof, tank)
        mark = []

        def after_sample():
            if hardware.sample in events:
                events[hardware.sample](hardware.clients[-1])
            if hardware.sample >= samples:
                mark.append(len(hardware.clients[-1].published))
                raise StopSimulation

        self._fake_time(after_sample)
        try:
            self.main.main()
        except (StopSimulation, SystemExit):
            pass
        assert hardware.sample >= samples, "the program stopped on its own"
        self.client = hardware.clients[-1]
        self.client.shutdown = self.client.published[mark[0]:]
        del self.client.published[mark[0]:]
        return self.client

    def run_until_stopped(self, at, how, roof, tank):
        """Run, then stop the program at sample 'at' by 'ctrl-c', 'sigterm' or
        'spi-error'. Returns (messages published from then on, the exception
        that ended main() or None)."""
        hardware = self.hardware
        self._wire(roof, tank)
        state = {"mark": None, "no_handler": False, "overran": False}

        def broken_spi(sample):
            raise OSError(5, "SPI transfer failed")

        def after_sample():
            if hardware.sample == at:
                state["mark"] = len(hardware.clients[-1].published)
                if how == "ctrl-c":
                    raise KeyboardInterrupt
                if how == "spi-error":
                    hardware.inputs[1] = broken_spi
                elif callable(signal.getsignal(signal.SIGTERM)):
                    signal.raise_signal(signal.SIGTERM)
                else:
                    # Raising the signal now would end the test run itself.
                    state["no_handler"] = True
                    raise StopSimulation
            if hardware.sample >= at + 500:
                state["overran"] = True
                raise StopSimulation

        self._fake_time(after_sample)
        ended_with = None
        try:
            self.main.main()
        except AssertionError:
            raise
        except BaseException as error:          # KeyboardInterrupt, SystemExit, ...
            ended_with = error
        assert not state["no_handler"], "main() installed no SIGTERM handler"
        assert not state["overran"], "the program kept running"
        self.client = hardware.clients[-1]
        return self.client.published[state["mark"]:], ended_with


def raw(volts):
    """Mark a value of Simulation.run as a voltage instead of a temperature."""
    return ("volts", volts)


def switch_at(sample_number, before, after):
    """A source that changes from 'before' to 'after' at a sample number."""
    return lambda sample: before if sample < sample_number else after
