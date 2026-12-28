# Stage 4: MQTT, pump switch and Home Assistant

## Topics

| Topic | Direction | Content |
|---|---|---|
| `TemperatureRoof`, `TemperatureTank` | Pi publishes | °C, about every 4 s |
| `SunCollectorPower` | Pi publishes | W, every 300 s |
| `RoofOffsetCurrent`, `TankOffsetCurrent` | Pi publishes, retained | offset in use |
| `RELAY_COMMAND_TOPIC` | Pi publishes | on or off payload, about every 4 s |
| `tempRoofOffsetByUser`, `tempTankOffsetByUser` | Pi listens | new offset, -30 to 30 |
| `tempRoofReference`, `tempTankReference` | Pi listens | true temperature, -20 to 120, not retained |

Check (Pi): `mosquitto_sub -h BROKER -v -t '#'` while the program runs.

## Pump switch

For the Pi the pump is only an MQTT message. Anything that listens on the command
topic works: a smart switch with MQTT, a microcontroller, Home Assistant.

Contract:

- Topic and payloads come from `RELAY_COMMAND_TOPIC`, `RELAY_ON_PAYLOAD`,
  `RELAY_OFF_PAYLOAD`. For a ready-made switch use the topic and payloads from its
  documentation.
- Sent about every 4 s, always on or off, also while nothing changes.
- Not retained. Do not retain it either.

### Auto-off on the switch (required)

If the Pi freezes or loses power or network while the pump is on, no off arrives.
**Set the switch to turn itself off after 60 s without a command.** A repeated on
must restart that timer, which not every device does.

Updating an existing system: update the program on the Pi first. Older versions
sent nothing between the thresholds, so an auto-off would stop the pump there.

Shelly (Gen2 and newer): set Auto OFF to 60 s in the device settings, or use
`RELAY_ON_PAYLOAD = "on,60"`. Shelly's documentation does not say whether a repeated
command restarts the timer, so do this check.

Check, **with the pump disconnected** and the program stopped. Use your own on
payload (`on` here; `on,60` if you set that):

```bash
while true; do mosquitto_pub -h BROKER -t TOPIC -m on; sleep 4; done
```

1. The switch stays on without a break for 3 minutes.
2. Stop with Ctrl+C: it turns off within about 60 s.
3. Start the loop again, stop it once the switch is on and publish your off payload
   right away: it turns off at once.

## Home Assistant

1. In Home Assistant, add the MQTT integration and point it at the same broker.
2. Copy `homeassistant/heat_collector.yaml` next to `configuration.yaml` and add:

```yaml
homeassistant:
  packages:
    heat_collector: !include heat_collector.yaml
```

3. Check the configuration (Developer tools), then restart.

This gives both temperatures, their difference, power, energy, offsets and reference
inputs. A temperature shows as unavailable when its sensor fails or the Pi is silent. If Home Assistant already has these entities, do not add the file a second
time, and do not change any `unique_id`: it creates new entities and orphans
dashboards and automations.

Check: the temperature entities follow the values the Pi prints.

### Home Assistant as the pump switch

If the pump hangs on a Home Assistant switch (here `switch.solar_pump`), with the
command topic `solar/pump/set`, add this to `configuration.yaml`. Keep the name
`automation solar_pump:`: a second plain `automation:` key would silently replace
the automations you already have.

```yaml
automation solar_pump:
  - alias: "Solar pump follows controller"
    mode: restart
    triggers:
      - trigger: mqtt
        topic: "solar/pump/set"
    conditions:
      - condition: template
        value_template: "{{ trigger.payload in ['on', 'off'] }}"
    actions:
      - action: "switch.turn_{{ trigger.payload }}"
        target:
          entity_id: switch.solar_pump
      # Each new command restarts this automation: 60 s of silence switches off.
      - delay: "00:01:00"
      - action: switch.turn_off
        target:
          entity_id: switch.solar_pump
  - alias: "Solar pump off when Home Assistant starts"
    triggers:
      - trigger: homeassistant
        event: start
    actions:
      - action: switch.turn_off
        target:
          entity_id: switch.solar_pump
```

This is the auto-off for this setup. It does not help if Home Assistant itself stops
while the pump is on; an auto-off in the switch device covers that too.

Check, with the pump disconnected: the 3 minute test above.

## Troubleshooting

| Symptom | Cause |
|---|---|
| `ConnectionRefusedError` at start | No broker at `MQTT_BROKER:MQTT_PORT` |
| `MQTT connection failed with rc=5` | Broker requires a login |
| Messages on the broker, nothing in Home Assistant | Home Assistant uses another broker, or the package is not included |
| Switch does not react | Topic or payload differs from what the switch expects |
| Switch goes off about once a minute | Its auto-off timer does not restart on a repeated on. Try `RELAY_ON_PAYLOAD = "on,60"` instead of the device's Auto OFF (or the other way round), else use another switch |
