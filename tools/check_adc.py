#!/usr/bin/env python3
"""Show what both ADC channels read, to verify wiring. Run on the Raspberry Pi:

    python3 tools/check_adc.py

Temperatures are shown without the calibration offsets. Stop the main program first.
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

import collector_config as config
from TemperatureSensing import VoltageToTempConverter


def describe(volts, r_fixed):
    """Summarise a list of voltages from one channel."""
    mean = sum(volts) / len(volts)
    result = {"volts": mean, "spread_v": max(volts) - min(volts), "ohm": None, "temp_c": None}
    if mean < 0.05:
        result["status"] = "no signal"      # sensor open or not connected
    elif max(volts) >= config.ADC_REFERENCE_V * VoltageToTempConverter.ADC_LIMIT_FRACTION:
        result["status"] = "at ADC limit"   # sensor shorted or divider output too high
    elif result["spread_v"] > 0.1:
        result["status"] = "unstable"       # loose contact or bad joint
    else:
        result["ohm"] = config.DIVIDER_SUPPLY_V * r_fixed / mean - r_fixed
        temp_c = VoltageToTempConverter.convertADCMeasurementToTemperature(mean, r_fixed)
        if temp_c == VoltageToTempConverter.ERROR_RETURN_VALUE:
            result["status"] = "out of range"
        else:
            result["status"] = "ok"
            result["temp_c"] = temp_c
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--samples", type=int, default=50)
    args = parser.parse_args()

    from SensorManagement import ADCHandler  # needs the ADCDACPi library
    adc = ADCHandler.initADC()
    channels = (("IN1 roof", 1, config.ROOF_FIXED_RESISTOR_OHM),
                ("IN2 tank", 2, config.TANK_FIXED_RESISTOR_OHM))
    for name, channel, r_fixed in channels:
        volts = []
        for _ in range(args.samples):
            volts.append(ADCHandler.readADCChannelSingle(adc, channel))
            time.sleep(0.05)
        r = describe(volts, r_fixed)
        line = f"{name}: {r['volts']:.3f} V (spread {r['spread_v']:.3f} V) {r['status']}"
        if r["ohm"] is not None:
            line += f", {r['ohm']:.0f} ohm"
        if r["temp_c"] is not None:
            line += f", {r['temp_c']:.1f} C"
        print(line)


if __name__ == "__main__":
    main()
