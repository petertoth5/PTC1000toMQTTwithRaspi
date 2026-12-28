# PTC1000toMQTTwithRaspi

Solar heat collector control with a Raspberry Pi. It reads the collector and tank
temperatures from PTC1000 (Pt1000) sensors through an AB Electronics ADC-DAC Pi,
switches the circulation pump with an MQTT command, and reports to Home Assistant.

Build it from scratch or develop it further, with an AI agent guiding you.

## Start here

Clone the repository, open it with your AI agent and say:

> Read skills/solar-thermal-pump-controller/SKILL.md and guide me.

Without an agent, follow the stage files yourself:

| Stage | Contents |
|---|---|
| [1. Hardware](skills/solar-thermal-pump-controller/1-hardware.md) | Parts list, divider design, schematic, multimeter checks |
| [2. Setup](skills/solar-thermal-pump-controller/2-setup.md) | Raspberry Pi, SSH, SPI, libraries, MQTT broker, your settings |
| [3. Measurement](skills/solar-thermal-pump-controller/3-measurement.md) | Sampling, filtering, calibration, pump rule, known limitations |
| [4. MQTT and Home Assistant](skills/solar-thermal-pump-controller/4-mqtt-ha.md) | Topics, pump switch, automations |
| [5. Testing](skills/solar-thermal-pump-controller/5-testing.md) | Tests, service, review |

## How it works

```
sensors -> voltage dividers -> ADC -> Raspberry Pi -> MQTT broker -> pump switch
                                                                  -> Home Assistant
```

The pump turns on when the collector is 7 °C warmer than the tank and off below
3 °C. It stays off while the tank is too hot (from 90 °C until below 85 °C), when a
sensor fails and when the program stops. These values, and the rest of the
installation settings, are in `src/collector_config.py`. Put your own values in
`src/collector_config_local.py`.

## Repository

```
src/main/HeatCollectorMain.py   program
src/collector_config.py         settings
src/...                         ADC, conversion, filter, pump rule, offsets, power
tools/divider_design.py         choose and check the divider resistor
tools/check_adc.py              verify wiring on the Pi
tests/                          tests with fake hardware: python -m pytest tests
homeassistant/                  Home Assistant package
skills/                         guide for people and agents
```

## Safety

- The reference build feeds the dividers with **5 V**. A shorted sensor or cable then
  puts 5 V on a 3.3 V input and can damage the ADC board and the Raspberry Pi.
  A 3.3 V option is described in the hardware stage.
- Set the pump switch to turn off after 60 s without a command, so a dead Pi cannot
  leave the pump running. See the MQTT stage.
- A stopped pump lets the collector stagnate: there is no collector overheat or frost
  protection. See known limitations.
- Mains wiring of the pump is work for a qualified electrician.

## License

[MIT](LICENSE).
