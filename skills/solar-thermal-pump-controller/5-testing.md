# Stage 5: testing, going live, review

## 1. Code tests (no hardware needed)

Start the independent test agent with [agents/test-writer.md](agents/test-writer.md).
It writes tests under `tests/` and runs them:

```bash
python -m pip install pytest pyyaml   # on the Pi: .venv/bin/pip
python -m pytest tests -v         # on the Pi: .venv/bin/python
```

Passed when all tests pass. A test that fails because the code is wrong is a
finding: show it to the user and agree on the fix. Do not weaken the test.

## 2. Hardware tests

| Test | How | Expected |
|---|---|---|
| Supply, reference, divider outputs | Stage 1 table | As recorded, below 3.3 V |
| Both channels | `tools/check_adc.py` | `ok` |
| Noise | `tools/check_adc.py` with steady temperature | Spread below about 0.02 V (about 4 °C). More: check ground, joints, cable route. `unstable` above 0.1 V |
| Open sensor | Unplug the Pi, disconnect one sensor, power on, run `check_adc.py`. Afterwards reconnect it the same way | `no signal` on that channel only |
| Accuracy | Thermometer next to each sensor, cold and warm | Within a few °C before calibration |

**Do not short a sensor connected to the ADC on a 5 V build.** Short circuit
behaviour is covered by the code tests.

## 3. Together (pump disconnected)

| Test | How | Expected |
|---|---|---|
| Messages | `mosquitto_sub -h BROKER -v -t '#'` | Temperatures every few seconds |
| Warm the roof sensor | Hold it, watch | Value rises |
| Pump on | Set `PUMP_ON_DELTA_C = -100`, `PUMP_OFF_DELTA_C = -101`, restart | On payload, switch turns on |
| Program stop | Ctrl+C while the switch is on | Off payload, switch turns off at once. Start the program again |
| Silent controller | While the switch is on, in a second terminal `pkill -9 -f HeatCollectorMain.py` | No off is sent; the switch turns off by itself within about 60 s. Start the program again |
| Pump off | Set `101` and `100`, restart | Off payload, switch turns off |
| Restore | Remove both lines, restart | Normal thresholds |
| Sensor fault | Unplug the Pi, disconnect one sensor, power on, start the program. Afterwards reconnect it the same way | `Sensor problem`, off payload |
| Broker restart | `sudo systemctl restart mosquitto` | Messages return without restarting the program |
| Home Assistant | Compare with the Pi's screen | Same values |

Then connect the pump and watch one full heating cycle on a sunny day.

## 4. Run as a service (Pi)

`sudo nano /etc/systemd/system/heatcollector.service`, replacing `USER`:

```ini
[Unit]
Description=Solar collector controller
After=network-online.target mosquitto.service
Wants=network-online.target

[Service]
Type=simple
User=USER
Environment=PYTHONUNBUFFERED=1
WorkingDirectory=/home/USER/PTC1000toMQTTwithRaspi/src/main
ExecStart=/home/USER/PTC1000toMQTTwithRaspi/.venv/bin/python HeatCollectorMain.py
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now heatcollector.service
```

Check: `systemctl status heatcollector` shows `active (running)`, also after
`sudo reboot`. Logs: `journalctl -u heatcollector -f`.

## 5. Review

Start the independent review agent with [agents/reviewer.md](agents/reviewer.md).
Fix Critical and Important findings with the user's approval, repeat tests and
review. The increment is done when the definition of done in [SKILL.md](SKILL.md)
is met.
