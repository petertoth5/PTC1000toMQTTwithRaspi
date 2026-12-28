# Stage 3: measuring and filtering

The program is `src/main/HeatCollectorMain.py`. Read the code before explaining or
changing it.

## Signal chain

```
ADC voltage -> resistance -> temperature -> plausible? -> + offset -> circular buffer
            -> average -> publish and pump decision
```

| Step | Where | Value |
|---|---|---|
| Read both channels | `src/SensorManagement/ADCHandler.py` | about 6 times per second |
| Voltage to temperature | `src/TemperatureSensing/VoltageToTempConverter.py` | `R = U*Rf/u - Rf`, `T = (R - b) / a` |
| Plausibility | `VoltageToTempConverter.py` | outside `SENSOR_MIN_C` to `SENSOR_MAX_C` (-45 to 205 °C) or at the ADC limit: bad sample |
| Calibration offset | `src/main/RoofOffset.txt`, `TankOffset.txt` (0 until calibrated) | added per sample |
| Noise filter | `src/TemperatureSensing/TemperatureFilter.py` | 200 samples, about 30 s |
| Publish and decide | main loop | every 25 samples, about 4 s |
| Pump rule | `src/RelayHandling/RelayHandling.py` | see below |
| Power estimate | `src/AuxiliaryFeatures/EnergyProductionCalculation.py` | every 300 s from the tank temperature rise |

## Pump rule

About every 4 s the program sends on or off, decided in this order:

| Condition | Command |
|---|---|
| A temperature is missing (sensor fault) | off |
| Tank reached `TANK_MAX_C` (90 °C) and is not yet below `TANK_RESUME_C` (85 °C) | off |
| Roof above tank + `PUMP_ON_DELTA_C` (7 °C) | on |
| Roof below tank + `PUMP_OFF_DELTA_C` (3 °C) | off |
| In between | the previous command again; off after a start |

When the program stops (Ctrl+C, service stop, error) it sends off. A frozen or
unpowered Pi cannot send anything: the switch's own auto-off in
[stage 4](4-mqtt-ha.md) covers that.

## Sensor faults

A bad sample is ignored. When bad samples outnumber good ones by 50 (about 8 s of a
dead sensor), that sensor's average is discarded: its temperature is no longer
published, the screen shows `Sensor problem` and the pump is off. It recovers by
itself once the sensor has been good for about 8 s.

## Run it (Pi)

```bash
cd ~/PTC1000toMQTTwithRaspi/src/main
../../.venv/bin/python HeatCollectorMain.py
```

Check: both temperatures appear and refresh, and no MQTT error is shown. Start it
from `src/main`: the program finds its files relative to that folder. Stop with
Ctrl+C.

| User check | Expected |
|---|---|
| Hold one sensor in the hand | Its temperature rises within about 30 s; the other does not |
| Unplug the Pi, disconnect a sensor, power on, run again. Afterwards reconnect it the same way | `Sensor problem`, that temperature `None`, pump command off |

## Calibrate

Do this once both temperatures are stable. Use a good thermometer next to the sensor.

- Send the true temperature and let the Pi compute the offset:
  `mosquitto_pub -h BROKER -t tempRoofReference -m "24.3"` (tank: `tempTankReference`).
  Accepted range -20 to 120 °C, at most one correction per sensor every 30 s.
- Or set the offset directly: `tempRoofOffsetByUser`, `tempTankOffsetByUser`.

Offsets beyond ±30 °C (`MAX_OFFSET_C`) are refused. A reference is ignored when it
is retained, or within 30 s of the previous change of that offset.

Offsets are saved to the files and applied at once. A large offset (more than a few
degrees) points to a wrong supply or resistor value in the settings. Fix that
first: an offset is exact at only one temperature.

Check: the shown temperature matches the thermometer after 30 s, and survives a restart.

## Known limitations of the current code

Tell the user these. Changing them changes pump behaviour: ask first, then meet the
definition of done.

| Limitation | Effect |
|---|---|
| A fault that still gives a believable value is not detected | Corrosion, damp or a partial short shifts the temperature inside the plausible window |
| Straight-line sensor fit | Up to about 2.4 °C from a Pt1000 table, before calibration |
| Power estimate uses only the tank temperature rise | Drawing hot water or another heat source distorts it |
| No collector overheat or frost protection | With the pump off (sensor fault, hot tank) the collector stagnates. Decide with the user what the installation needs |
| MQTT without login | Anyone on the network can send offsets and pump commands |
