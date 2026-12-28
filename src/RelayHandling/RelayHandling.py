#!/usr/bin/env python

import paho.mqtt.client as mqtt
import collector_config as config

pump_on = False         # last decision, repeated between the two thresholds
tank_too_hot = False

def temperature_control(rooftemp, tanktemp, mqttc):
    global pump_on, tank_too_hot
    try:
        # Function to control relay based on temperature difference
        if tanktemp is not None:
            if tanktemp >= config.TANK_MAX_C:
                tank_too_hot = True
            elif tanktemp < config.TANK_RESUME_C:
                tank_too_hot = False

        if rooftemp is None or tanktemp is None or tank_too_hot:
            pump_on = False     # never run on a missing temperature
        elif rooftemp > tanktemp + config.PUMP_ON_DELTA_C:
            pump_on = True
        elif rooftemp < tanktemp + config.PUMP_OFF_DELTA_C:
            pump_on = False

        # Sent every time, so the switch can turn itself off when commands stop.
        command = config.RELAY_ON_PAYLOAD if pump_on else config.RELAY_OFF_PAYLOAD
        mqttc.publish(config.RELAY_COMMAND_TOPIC, command)
        print("Relay state: ", command)
        return "Relay ON" if pump_on else "Relay OFF"
    except Exception as e:
        print(f"An unexpected error occurred: {e}")

def pump_off(mqttc):
    """Send off and wait until it has left; used when the program stops."""
    global pump_on
    pump_on = False
    try:
        mqttc.publish(config.RELAY_COMMAND_TOPIC, config.RELAY_OFF_PAYLOAD).wait_for_publish(2)
    except (RuntimeError, ValueError) as e:
        print(f"Could not send pump off: {e}")
