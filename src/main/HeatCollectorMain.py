#!/usr/bin/env python

"""
================================================
AB Electronics UK ADC DAC Pi 2-Channel ADC, 2-Channel DAC | ADC Read Demo

run with: python demo_adcread.py
================================================

this demo reads the voltage from channel 1 on the ADC inputs
"""

from __future__ import absolute_import, division, print_function, \
                                                    unicode_literals
                                                    
from statistics import mean

import math
import time
import paho.mqtt.client as mqtt
import random
import schedule
import signal

import sys
sys.path.append('../')

import collector_config as config
from SensorManagement import ADCHandler
from TemperatureSensing import VoltageToTempConverter
from TemperatureSensing import TemperatureFilter
from RelayHandling import RelayHandling
from AuxiliaryFeatures import EnergyProductionCalculation
from AuxiliaryFeatures import OffsetCalculationAndStorage

# Define Variables
MQTT_BROKER = config.MQTT_BROKER
MQTT_PORT = config.MQTT_PORT
MQTT_KEEPALIVE_INTERVAL = 45
MQTT_ROOFTEMP_TOPIC = "TemperatureRoof"
MQTT_TANKTEMP_TOPIC = "TemperatureTank"
MQTT_SUNCOLLECTOR_POWER_TOPIC = "SunCollectorPower"
MQTT_ROOFOFFSET_TOPIC = "tempRoofOffsetByUser"
MQTT_TANKOFFSET_TOPIC = "tempTankOffsetByUser"
MQTT_ROOFREFERENCE_TOPIC = "tempRoofReference"
MQTT_TANKREFERENCE_TOPIC = "tempTankReference"
MQTT_ROOFOFFSETCURRENT_TOPIC = "RoofOffsetCurrent"
MQTT_TANKOFFSETCURRENT_TOPIC = "TankOffsetCurrent"
ROOF_OFFSET_FILE = "RoofOffset.txt"
TANK_OFFSET_FILE = "TankOffset.txt"
WATER_VOLUME = config.WATER_VOLUME_LITRES
INTEGRATION_TIME_SECONDS = 300

# Global variables for temperatures tobe able to pass them to scheduled job.
TankTempInit = 0
TankTempEnd = 0
PowerCalculationInitialized = False
SunCollectorGenerating = False

TankTemp = None
RoofTemp = None

def offset_in_range(offset):
    return math.isfinite(offset) and abs(offset) <= config.MAX_OFFSET_C

def load_offset(file_path):
    offset = OffsetCalculationAndStorage.read_and_convert(file_path)
    if not offset_in_range(offset):
        print(f"Warning: offset {offset} in {file_path} is out of range, using 0.")
        return 0.0
    return offset

TankOffset = load_offset(TANK_OFFSET_FILE)
RoofOffset = load_offset(ROOF_OFFSET_FILE)

# Fault counter of a sensor: +1 per bad sample, -1 per good one. At this value
# (about 8 s of a dead sensor) its average is thrown away, and the sensor counts
# as faulty until the counter is back at 0.
SENSOR_FAULT_SAMPLES = 50

MqttConnectionError = None

# Minimum spacing between accepted reference corrections per sensor (seconds).
# The 200-sample circular buffer takes ~30s to fully reflect an offset change
# at the ~7 samples/sec sampling rate, so correcting faster than that would
# apply a second correction against a still-stale average.
MIN_REFERENCE_CORRECTION_INTERVAL_SECONDS = 30

RoofLastCorrectionTime = None
TankLastCorrectionTime = None

# Define on_connect event Handler
def on_connect(mosq, obj, flags, rc):
	global MqttConnectionError
	if rc != 0:
		MqttConnectionError = f"Error: MQTT connection failed with rc={rc}, not subscribing."
		print(MqttConnectionError)
		return
	MqttConnectionError = None
	print ("Connected to MQTT Broker")
	mosq.subscribe(MQTT_ROOFOFFSET_TOPIC)
	mosq.subscribe(MQTT_TANKOFFSET_TOPIC)
	mosq.subscribe(MQTT_ROOFREFERENCE_TOPIC)
	mosq.subscribe(MQTT_TANKREFERENCE_TOPIC)
	# Republish the currently-applied offsets, retained, on every (re)connect
	# so a freshly (re)subscribed HA dashboard sees the real value immediately
	# rather than waiting for the next offset change on the Pi.
	mosq.publish(MQTT_ROOFOFFSETCURRENT_TOPIC, RoofOffset, retain=True)
	mosq.publish(MQTT_TANKOFFSETCURRENT_TOPIC, TankOffset, retain=True)

# Define on_publish event Handler
def on_publish(client, userdata, mid):
	print ("Message Published...")

# Define on_message handler for user-supplied roof offset updates
def on_roof_offset_message(client, userdata, msg):
	global RoofOffset, RoofLastCorrectionTime
	try:
		new_offset = float(msg.payload.decode().strip())
	except ValueError:
		print("Error: received roof offset payload is not a valid number.")
		return
	if not offset_in_range(new_offset):
		print(f"Error: roof offset must be a number within +/-{config.MAX_OFFSET_C} C.")
		return
	RoofOffset = new_offset
	RoofLastCorrectionTime = time.monotonic()
	OffsetCalculationAndStorage.write_value(RoofOffset, ROOF_OFFSET_FILE)
	client.publish(MQTT_ROOFOFFSETCURRENT_TOPIC, RoofOffset, retain=True)

# Define on_message handler for user-supplied tank offset updates
def on_tank_offset_message(client, userdata, msg):
	global TankOffset, TankLastCorrectionTime
	try:
		new_offset = float(msg.payload.decode().strip())
	except ValueError:
		print("Error: received tank offset payload is not a valid number.")
		return
	if not offset_in_range(new_offset):
		print(f"Error: tank offset must be a number within +/-{config.MAX_OFFSET_C} C.")
		return
	TankOffset = new_offset
	TankLastCorrectionTime = time.monotonic()
	OffsetCalculationAndStorage.write_value(TankOffset, TANK_OFFSET_FILE)
	client.publish(MQTT_TANKOFFSETCURRENT_TOPIC, TankOffset, retain=True)

# Define on_message handler for reference roof temperature corrections
def on_roof_reference_message(client, userdata, msg):
	global RoofOffset, RoofLastCorrectionTime
	if msg.retain:
		# would be applied again after every restart or reconnect
		print("Error: retained roof reference message ignored.")
		return
	try:
		reference_temp = float(msg.payload.decode().strip())
	except ValueError:
		print("Error: received roof reference payload is not a valid number.")
		return
	if not math.isfinite(reference_temp):
		print("Error: received roof reference payload is not a finite number.")
		return
	if reference_temp < -20 or reference_temp > 120:
		print("Error: received roof reference payload is outside plausible range (-20 to 120 C).")
		return
	if RoofTemp is None:
		print("Error: no roof temperature average yet, ignoring reference message.")
		return
	if RoofLastCorrectionTime is not None and (time.monotonic() - RoofLastCorrectionTime) < MIN_REFERENCE_CORRECTION_INTERVAL_SECONDS:
		print("Error: roof reference correction ignored, last correction was less than 30s ago.")
		return
	new_offset = round(OffsetCalculationAndStorage.compute_corrected_offset(reference_temp, RoofTemp, RoofOffset), 2)
	if not offset_in_range(new_offset):
		print(f"Error: roof reference needs an offset of {new_offset} C, too large. Check sensor and settings.")
		return
	RoofOffset = new_offset
	RoofLastCorrectionTime = time.monotonic()
	print(f"Roof reference {reference_temp}, current avg {RoofTemp}, new offset {RoofOffset}")
	OffsetCalculationAndStorage.write_value(RoofOffset, ROOF_OFFSET_FILE)
	client.publish(MQTT_ROOFOFFSETCURRENT_TOPIC, RoofOffset, retain=True)

# Define on_message handler for reference tank temperature corrections
def on_tank_reference_message(client, userdata, msg):
	global TankOffset, TankLastCorrectionTime
	if msg.retain:
		# would be applied again after every restart or reconnect
		print("Error: retained tank reference message ignored.")
		return
	try:
		reference_temp = float(msg.payload.decode().strip())
	except ValueError:
		print("Error: received tank reference payload is not a valid number.")
		return
	if not math.isfinite(reference_temp):
		print("Error: received tank reference payload is not a finite number.")
		return
	if reference_temp < -20 or reference_temp > 120:
		print("Error: received tank reference payload is outside plausible range (-20 to 120 C).")
		return
	if TankTemp is None:
		print("Error: no tank temperature average yet, ignoring reference message.")
		return
	if TankLastCorrectionTime is not None and (time.monotonic() - TankLastCorrectionTime) < MIN_REFERENCE_CORRECTION_INTERVAL_SECONDS:
		print("Error: tank reference correction ignored, last correction was less than 30s ago.")
		return
	new_offset = round(OffsetCalculationAndStorage.compute_corrected_offset(reference_temp, TankTemp, TankOffset), 2)
	if not offset_in_range(new_offset):
		print(f"Error: tank reference needs an offset of {new_offset} C, too large. Check sensor and settings.")
		return
	TankOffset = new_offset
	TankLastCorrectionTime = time.monotonic()
	print(f"Tank reference {reference_temp}, current avg {TankTemp}, new offset {TankOffset}")
	OffsetCalculationAndStorage.write_value(TankOffset, TANK_OFFSET_FILE)
	client.publish(MQTT_TANKOFFSETCURRENT_TOPIC, TankOffset, retain=True)

def average_or_none(buffer):
    average = TemperatureFilter.calculate_average(buffer)
    return None if average is None else round(average, 1)

def power_calc_job(mqttc):

    global TankTempInit, TankTempEnd, PowerCalculationInitialized, SunCollectorGenerating

    if TankTemp is None:
        return

    if (PowerCalculationInitialized == False):
        TankTempInit                = TankTemp
        TankTempEnd                 = TankTemp
        PowerCalculationInitialized = True
    else:
        TankTempInit    = TankTempEnd
        TankTempEnd     = TankTemp

    power_generation = EnergyProductionCalculation.calculate_energy(WATER_VOLUME, TankTempInit, TankTempEnd, INTEGRATION_TIME_SECONDS, SunCollectorGenerating)
    
    # Publish message to MQTT Topic 
    mqttc.publish(MQTT_SUNCOLLECTOR_POWER_TOPIC, power_generation)

    SunCollectorGenerating = False  # set again by the next "on" command

try:
    from ADCDACPi import ADCDACPi
except ImportError:
    print("Failed to import ADCDACPi from python system path")
    print("Importing from parent folder instead")
    try:
        import sys
        sys.path.append('..')
        from ADCDACPi import ADCDACPi
    except ImportError:
        raise ImportError(
            "Failed to import library from parent folder")


def main():
    '''
    Main program function
    '''
    
    # "systemctl stop" sends SIGTERM: leave through the finally below.
    signal.signal(signal.SIGTERM, lambda signum, frame: sys.exit(0))

    # Initiate MQTT Client
    client_id = f'python-mqtt-{random.randint(0, 1000)}'
    mqttc = mqtt.Client(mqtt.CallbackAPIVersion.VERSION1, client_id)

    # Register Event Handlers
    mqttc.on_publish = on_publish
    mqttc.on_connect = on_connect

    # Connect with MQTT Broker
    mqttc.connect(MQTT_BROKER, MQTT_PORT, MQTT_KEEPALIVE_INTERVAL)

    # Register message callbacks for user-supplied offset updates.
    # Subscriptions themselves are (re-)issued in on_connect, since they
    # need to run again after every reconnect, not just the first connect.
    mqttc.message_callback_add(MQTT_ROOFOFFSET_TOPIC, on_roof_offset_message)
    mqttc.message_callback_add(MQTT_TANKOFFSET_TOPIC, on_tank_offset_message)
    mqttc.message_callback_add(MQTT_ROOFREFERENCE_TOPIC, on_roof_reference_message)
    mqttc.message_callback_add(MQTT_TANKREFERENCE_TOPIC, on_tank_reference_message)

    # Run paho's network loop in a background thread so subscribed
    # messages are delivered; publish() alone doesn't require this,
    # but subscribe callbacks never fire without it.
    mqttc.loop_start()

    schedule.every(INTEGRATION_TIME_SECONDS).seconds.do(power_calc_job, mqttc)

    # create an instance of the ADC DAC Pi with a DAC gain set to 1
    adcdac = ADCHandler.initADC()

    try:
        sample_forever(mqttc, adcdac)
    finally:
        # do not leave the pump running with nobody watching the temperatures
        RelayHandling.pump_off(mqttc)

def sample_forever(mqttc, adcdac):
    global TankTemp
    global RoofTemp
    global SunCollectorGenerating
    global PowerCalculationInitialized

    circularBufferRoof = TemperatureFilter.CircularBuffer(200)
    circularBufferTank = TemperatureFilter.CircularBuffer(200)
    
    faultCountRoof = 0
    faultCountTank = 0
    faultRoof = False
    faultTank = False

    while True:

        for x in range(100):
            
            uInRoof = ADCHandler.readADCChannelSingle(adcdac,1)
            tempRoof = VoltageToTempConverter.convertADCMeasurementToTemperature(uInRoof, config.ROOF_FIXED_RESISTOR_OHM)
            uInTank = ADCHandler.readADCChannelSingle(adcdac,2)
            tempTank = VoltageToTempConverter.convertADCMeasurementToTemperature(uInTank, config.TANK_FIXED_RESISTOR_OHM)
            
            if tempRoof != VoltageToTempConverter.ERROR_RETURN_VALUE:
                faultCountRoof = max(faultCountRoof - 1, 0)
                if faultCountRoof == 0:
                    faultRoof = False
                if not faultRoof:
                    circularBufferRoof.enqueue(tempRoof + RoofOffset)
            
            else:
                faultCountRoof = min(faultCountRoof + 1, SENSOR_FAULT_SAMPLES)
                if faultCountRoof == SENSOR_FAULT_SAMPLES:
                    faultRoof = True
                    circularBufferRoof = TemperatureFilter.CircularBuffer(200)
            
            if tempTank != VoltageToTempConverter.ERROR_RETURN_VALUE:
                faultCountTank = max(faultCountTank - 1, 0)
                if faultCountTank == 0:
                    faultTank = False
                if not faultTank:
                    circularBufferTank.enqueue(tempTank + TankOffset)
            
            else:
                faultCountTank = min(faultCountTank + 1, SENSOR_FAULT_SAMPLES)
                if faultCountTank == SENSOR_FAULT_SAMPLES:
                    faultTank = True
                    circularBufferTank = TemperatureFilter.CircularBuffer(200)
                    PowerCalculationInitialized = False  # no power from a jump across the fault
                
            if x % 10 == 0:

                # clear the console (ANSI escape, avoids spawning a subprocess like os.system('clear'))
                print("\033[H\033[J", end="")

                if MqttConnectionError:
                    print(MqttConnectionError)

                if faultCountTank:
                    print("Sensor problem in tank!")
                    
                if faultCountRoof:
                    print("Sensor problem on roof!")
                
                print("Measurements:" if faultCountRoof or faultCountTank else "Everything OK, measurements:")

                RoofTemp = average_or_none(circularBufferRoof)
                print("Roof Temp:")
                print(RoofTemp, " Celsius")

                TankTemp = average_or_none(circularBufferTank)
                print("Tank Temp:")
                print(TankTemp, " Celsius")
                
            if x % 25 == 0:
                # Recompute averages here too: 25 is not a multiple of 10, so relying on the
                # x % 10 block alone would publish stale Roof/TankTemp values on these iterations.
                RoofTemp = average_or_none(circularBufferRoof)
                TankTemp = average_or_none(circularBufferTank)

                # Publish message to MQTT Topic, only while there is a temperature
                if RoofTemp is not None:
                    mqttc.publish(MQTT_ROOFTEMP_TOPIC, RoofTemp)

                # Publish message to MQTT Topic
                if TankTemp is not None:
                    mqttc.publish(MQTT_TANKTEMP_TOPIC, TankTemp)

                # Republish the currently-applied offsets on the same cadence,
                # so the HA dashboard keeps them fresh independently of the
                # on_connect/on-change publishes (e.g. if a broker restart
                # dropped the retained message without the Pi reconnecting).
                mqttc.publish(MQTT_ROOFOFFSETCURRENT_TOPIC, RoofOffset, retain=True)
                mqttc.publish(MQTT_TANKOFFSETCURRENT_TOPIC, TankOffset, retain=True)

                if "Relay ON" == RelayHandling.temperature_control(RoofTemp, TankTemp, mqttc):
                    SunCollectorGenerating = True

                schedule.run_pending()
                    
            time.sleep(0.15)

if __name__ == "__main__":
    main()
