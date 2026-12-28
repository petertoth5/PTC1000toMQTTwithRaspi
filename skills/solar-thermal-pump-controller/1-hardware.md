# Stage 1: hardware

## Parts list (BOM)

| Part | Qty | Notes |
|---|---|---|
| Raspberry Pi 3 Model B or newer | 1 | Needs the 40-pin header |
| microSD card, 8 GB or more | 1 | |
| Power supply for that Pi | 1 | |
| AB Electronics ADC-DAC Pi board | 1 | 12-bit, 2 inputs, SPI. May ship without its header soldered |
| 40-pin header for the ADC board | 1 | If not fitted |
| Temperature sensor, PTC1000 / Pt1000 type | 2 | Collector and tank. Cable rated for collector temperature |
| Fixed resistor, 0.1 % or 1 % | 2 | Value from the design below, typically 1.2 to 1.5 kΩ |
| Perfboard, terminals, jumper wires | 1 set | |
| Two-core sensor cable | as needed | |
| Multimeter | 1 | Required for the checks |
| Soldering iron and solder | 1 | |
| MQTT-controlled switch for the pump | 1 | Listens on an MQTT topic, is rated for the pump's motor load and can turn off by itself after a time |
| Enclosure | 1 | |

Ask what the user already owns before listing purchases.

## Know the sensor

"PTC1000" covers different sensors. The default code settings fit a **Pt1000**
curve. Check with the multimeter (sensor disconnected):

| Temperature | Pt1000 resistance |
|---|---|
| 0 °C | 1000 Ω |
| 20 °C | about 1078 Ω |
| 100 °C | about 1385 Ω |

Around 1000 Ω at **25 °C** with a much steeper rise (KTY type), or a resistance that
**falls** when warmed (NTC), is a different curve. The divider design below still
works; the conversion in the code must be changed first.

## Design the voltage divider

The sensor's resistance changes with temperature. A fixed resistor turns that into
a voltage the ADC can read:

```
supply ---[ sensor ]---+---[ R fixed ]--- GND
                       |
                    ADC input (IN1 or IN2)
```

`U_in = U_supply * R_fixed / (R_sensor + R_fixed)`

Requirements, in this order:

1. `U_in` stays below 3.3 V over the whole temperature range.
2. The voltage span is wide. It is widest for `R_fixed ≈ sqrt(R_cold * R_hot)`.
3. Current stays low, so the sensor does not heat itself.

Calculate it with the resistance at the coldest and hottest expected temperature
(from the sensor's datasheet). Run it in the repository folder on your computer or
the Pi; on Windows type `py` instead of `python3`:

```bash
python3 tools/divider_design.py --supply 5.0 --cold -40 842.7 --hot 200 1758.6
```

```
Suggested fixed resistor (E24): 1200 ohm
ADC input range     2.028 to 2.937 V
ADC steps used      1129 of 4096
Average resolution  0.213 C per step
Sensor current      2.45 mA, self-heating 5.0 mW
Open sensor reads   0 V, shorted sensor puts 5.0 V on the input
WARNING: a short of the sensor or cable puts 5.0 V on the ADC input and can damage it
```

Add `--r-fixed 1500` to check a resistor the user already has.

## Choose the supply

| | 5 V (reference build) | 3.3 V (option) |
|---|---|---|
| ADC input, 1.2 kΩ, -40 to 200 °C | 2.03 to 2.94 V | 1.34 to 1.94 V |
| Resolution | about 0.21 °C per step | about 0.32 °C per step |
| Signal against noise on long cables | larger | smaller |
| Shorted sensor or cable | **5 V on the input** | 3.3 V, within limits |

> **WARNING (5 V):** the ADC runs on 3.3 V and the board has no documented input
> protection. A crushed or shorted sensor cable can damage the ADC board and the
> Raspberry Pi. Choose 5 V only if you accept that. A series resistor plus a
> Schottky clamp to 3.3 V is a common protection; it is not tested in this project.
> Never plug or unplug a sensor while the Pi's power plug is in.

Cable resistance adds the **same error in °C at both voltages** (about 3.8 Ω is
1 °C). A higher supply does not reduce it; the calibration offset corrects it.

Tell the user both options and let them choose.

## Schematic

```
                Raspberry Pi with the ADC board on its 40-pin header

 supply o----+-------------------------------+
             |                               |
        sensor cable                    sensor cable
             |                               |
      [ roof sensor ]                 [ tank sensor ]
             |                               |
        sensor cable                    sensor cable
             |                               |
             +------o IN1                    +------o IN2
             |                               |
         [ R roof ]                      [ R tank ]
             |                               |
 GND    o----+-------------------------------+
```

| Signal | Connect to |
|---|---|
| Supply, 5 V build | Pi physical pin 2 or 4 (some board revisions also have a `5V` pad) |
| Supply, 3.3 V option | `3.3V` pad on the ADC board, or Pi physical pin 1 |
| GND | `GND` on the ADC board, or Pi physical pin 6 |
| Roof divider midpoint | `IN1` |
| Tank divider midpoint | `IN2` |

## Build and check

Before changing any wire, shut the Pi down (`sudo poweroff`) **and pull its power
plug**: the 5 V pins stay live while the plug is in. "Unplug the Pi" in these files
means both. Record every value.

| Step | Do | Check with the multimeter |
|---|---|---|
| 1 | Fit the ADC board on the header, pin 1 to pin 1 | No bent or skipped pins |
| 2 | Power on, nothing else connected | Supply pin to GND: 4.75 to 5.25 V (or about 3.3 V) |
| 3 | | `3.3V` to GND: about 3.3 V. This is the ADC reference |
| 4 | Resistors, not yet soldered | Each value; note roof and tank separately |
| 5 | Sensors with cable, disconnected | About 1080 Ω at room temperature, rising when warmed |
| 6 | Build both dividers and connect the sensors. **Do not connect `IN1` / `IN2` yet.** Power on | Each midpoint to GND: below 3.3 V, close to the formula's value |
| 7 | Unplug the Pi, disconnect one sensor, power on | That midpoint reads 0 V |
| 8 | Unplug the Pi, reconnect that sensor, connect midpoints to `IN1` and `IN2` | Continuity as in the table above |

**Stop if step 6 reads 3.3 V or more.** Look for a short or a wrong resistor.

The measured supply, reference and resistor values go into the configuration in
[stage 2](2-setup.md).
