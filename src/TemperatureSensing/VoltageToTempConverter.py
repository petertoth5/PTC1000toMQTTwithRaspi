#!/usr/bin/env python

import collector_config as config

A_COEFF             = config.SENSOR_OHM_PER_C
B_COEFF             = config.SENSOR_OHM_AT_0C
U_IN                = config.DIVIDER_SUPPLY_V
ERROR_RETURN_VALUE  = 1000
ADC_LIMIT_FRACTION  = 0.995     # a reading this close to the ADC reference is not a measurement

# Converts the voltage to temperature in Celsius.
# Calculation is based on resistance divider equation. We know that the measured voltage value is calculated based on the following equation: Uout = Uin * (R2 / R1 + R2)
# From the calculation above we are curious about R1 resistance and it can be calculated R1 = ((Uin * R2) / Uout) - R2
# Since the PTC sensor is a linear sensor so it's resistance changes linearly to the temperature changes and we know the characteristics of it, then we can do an extrapolation based on the linear lines equation we derive from the sensor's known characteristics.
# A linear line's equation is y = a * x + b. In our case x is the temperature value y is the measured resistance. If we know the resistance then we can calculate the x temperature via the following equation: x = (y - b) / a.
# a and b can be calculated based on the sensor's characteristics.
# a, b, Uin and R2 come from collector_config.py. R2 is measured per channel.
def convertADCMeasurementToTemperature(ADCmeasurementValue, r_fixed):
    
    # 0 V is an open circuit, a reading at the ADC limit is a short or a wrong divider.
    if 0 < ADCmeasurementValue < config.ADC_REFERENCE_V * ADC_LIMIT_FRACTION:
        calculatedResistance    = ((U_IN * r_fixed) / ADCmeasurementValue) - r_fixed
        calculatedTemperature   = (calculatedResistance - B_COEFF) / A_COEFF
        if config.SENSOR_MIN_C <= calculatedTemperature <= config.SENSOR_MAX_C:
            return calculatedTemperature

    # In case the measured value by the ADC is not plausible return a defined erroneous value.
    return ERROR_RETURN_VALUE

