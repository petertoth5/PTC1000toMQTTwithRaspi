# Stage 2: software environment

`USER` and `HOST` are the names chosen in step 1. Do the steps in order. Once step 3
works, run the Pi commands yourself over SSH, with the user's permission. If `sudo`
asks for a password, give the user the command to run.

## 1. Flash the Pi (your computer)

With Raspberry Pi Imager choose Raspberry Pi OS Lite. In the settings set hostname,
user name, password, Wi-Fi, and **enable SSH**. Put the card in the Pi and power on.

## 2. First login (your computer)

```bash
ssh USER@HOST.local
```

Check: a prompt `USER@HOST` appears. If not: wait two minutes, or use the Pi's IP
address from the router.

## 3. SSH key, so the agent can run commands (your computer)

If `~/.ssh/id_ed25519` already exists, keep it and skip `ssh-keygen`. When asked
for a passphrase press Enter for none (or load the key into `ssh-agent`), else the
agent cannot run commands.

```bash
ssh-keygen -t ed25519
ssh-copy-id USER@HOST.local
```

Windows PowerShell has no `ssh-copy-id`; use:

```powershell
Get-Content $env:USERPROFILE\.ssh\id_ed25519.pub | ssh USER@HOST.local "mkdir -p ~/.ssh && cat >> ~/.ssh/authorized_keys"
```

Check: `ssh USER@HOST.local echo ok` prints `ok` without asking for a password.

## 4. Update and install packages (Pi)

```bash
sudo apt update && sudo apt full-upgrade -y
sudo apt install -y git python3-venv python3-build python3-installer python3-spidev mosquitto-clients
```

Check: the command ends without errors.

## 5. Enable SPI, the bus of the ADC board (Pi)

`sudo raspi-config` → Interface Options → SPI → Yes, then `sudo reboot`.

Check: `ls /dev/spidev0.*` shows `/dev/spidev0.0` and `/dev/spidev0.1`.

## 6. Get the code (Pi)

```bash
cd ~
git clone https://github.com/petertoth5/PTC1000toMQTTwithRaspi.git
```

## 7. ADC board library (Pi)

It is **not** on PyPI:

```bash
cd ~
git clone https://github.com/abelectronicsuk/ABElectronics_Python_Libraries.git
cd ABElectronics_Python_Libraries
python3 -m build
sudo python3 -m installer dist/*.whl
```

Check: `cd ~ && python3 -c "from ADCDACPi import ADCDACPi; print('ok')"` prints `ok`.
(Inside the library's folder it would print `ok` even when nothing is installed.)
If the install fails, copy `ADCDACPi.py` from that repository into
`~/PTC1000toMQTTwithRaspi/src/`.

## 8. Python packages, including MQTT (Pi)

```bash
cd ~/PTC1000toMQTTwithRaspi
python3 -m venv --system-site-packages .venv
.venv/bin/pip install -r requirements.txt
```

Check:

```bash
.venv/bin/python -c "import paho.mqtt.client as m, schedule; print(m.CallbackAPIVersion.VERSION1)"
```

prints a version name without an error.

## 9. MQTT broker

The broker passes messages between the Pi, the pump switch and Home Assistant.

> The program connects **without user name or password**. The broker must allow
> that. Home Assistant's Mosquitto add-on normally requires a login: then run the
> broker on the Pi and point Home Assistant to it, or plan a code change.

Broker on the Pi:

```bash
sudo apt install -y mosquitto
sudo systemctl enable --now mosquitto
```

By default it accepts only the Pi itself. If Home Assistant or the pump switch must
reach it, create `/etc/mosquitto/conf.d/listener.conf`:

```
listener 1883 0.0.0.0
allow_anonymous true
```

then `sudo systemctl restart mosquitto`. Anyone on that network can then publish,
including pump commands: use only on a trusted home network.

Check, two terminals:

```bash
mosquitto_sub -h localhost -t test          # terminal 1
mosquitto_pub -h localhost -t test -m hello # terminal 2: terminal 1 shows hello
```

If it is not running: `systemctl status mosquitto` and `journalctl -u mosquitto`.
For a clean reinstall:
`sudo apt remove --purge mosquitto && sudo rm -rf /etc/mosquitto /var/lib/mosquitto /var/log/mosquitto`
(this deletes the broker configuration).

## 10. Your settings (Pi)

Create `~/PTC1000toMQTTwithRaspi/src/collector_config_local.py`. Set only what
differs from `src/collector_config.py`, using the values measured in stage 1:

```python
MQTT_BROKER = "localhost"
RELAY_COMMAND_TOPIC = "solar/pump/set"
RELAY_ON_PAYLOAD = "on"
RELAY_OFF_PAYLOAD = "off"
DIVIDER_SUPPLY_V = 5.0            # measured
ROOF_FIXED_RESISTOR_OHM = 1200.0  # measured
TANK_FIXED_RESISTOR_OHM = 1200.0  # measured
ADC_REFERENCE_V = 3.3             # measured
WATER_VOLUME_LITRES = 200         # your tank
TANK_MAX_C = 90                   # pump off at this tank temperature; below your tank's rating
TANK_RESUME_C = 85                # and allowed again below this
```

Calibration offsets start at 0. The program saves them in `src/main/`
(`RoofOffset.txt`, `TankOffset.txt`, not tracked by git) once you calibrate in
stage 3; until then it warns at start that the files are missing.

## 11. Check the ADC (Pi)

```bash
cd ~/PTC1000toMQTTwithRaspi
.venv/bin/python tools/check_adc.py
```

Expected, at room temperature:

```
IN1 roof: 2.632 V (spread 0.000 V) ok, 1080 ohm, 22.3 C
IN2 tank: 2.632 V (spread 0.000 V) ok, 1080 ohm, 22.3 C
```

Voltages depend on the divider. A few °C difference from a thermometer is normal
before calibration.

| Shows | Meaning |
|---|---|
| `no signal` | Sensor open, wire missing, or wrong input |
| `at ADC limit` | Short, or divider output too high: unplug the Pi and repeat stage 1 |
| `unstable` | Loose contact or bad joint |
| `out of range` | Open or shorted sensor or cable, or wrong settings |
| Plausible voltage, wrong temperature | Wrong supply, resistor or sensor curve in the settings |
| Error opening SPI | Step 5 |
