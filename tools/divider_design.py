#!/usr/bin/env python3
"""Voltage divider calculator: supply -> sensor -> ADC input -> fixed resistor -> GND.

Give the sensor resistance at the coldest and hottest temperature you expect:

    python3 tools/divider_design.py --supply 5.0 --cold -40 842.7 --hot 200 1758.6

Add --r-fixed to check a resistor you already have.
"""
import argparse
import math

E24 = [1.0, 1.1, 1.2, 1.3, 1.5, 1.6, 1.8, 2.0, 2.2, 2.4, 2.7, 3.0,
       3.3, 3.6, 3.9, 4.3, 4.7, 5.1, 5.6, 6.2, 6.8, 7.5, 8.2, 9.1]
ADC_BITS = 12


def v_out(supply_v, r_fixed, r_sensor):
    return supply_v * r_fixed / (r_sensor + r_fixed)


def analyse(supply_v, adc_ref_v, r_fixed, cold, hot):
    """cold and hot are (temperature in C, sensor resistance in ohm)."""
    volts = [v_out(supply_v, r_fixed, r) for _, r in (cold, hot)]
    v_min, v_max = min(volts), max(volts)
    counts = (v_max - v_min) / adc_ref_v * 2 ** ADC_BITS
    # current and sensor self-heating, worst of the two ends
    currents = [supply_v / (r + r_fixed) for _, r in (cold, hot)]
    powers = [i * i * r for i, (_, r) in zip(currents, (cold, hot))]
    warnings = []
    if v_max > adc_ref_v:
        warnings.append(f"reading clips: {v_max:.2f} V is above the {adc_ref_v} V ADC range")
    if supply_v > adc_ref_v + 0.6:
        warnings.append(f"a short of the sensor or cable puts {supply_v} V on the ADC input "
                        "and can damage it")
    return {
        "v_min": v_min,
        "v_max": v_max,
        "v_short": supply_v,
        "counts": counts,
        "deg_c_per_count": abs(hot[0] - cold[0]) / counts,
        "current_ma": max(currents) * 1000,
        "sensor_mw": max(powers) * 1000,
        "warnings": warnings,
    }


def suggest_r_fixed(supply_v, adc_ref_v, r_low, r_high):
    """E24 resistor with the widest voltage span that keeps 2 % below the ADC limit."""
    limit_v = 0.98 * adc_ref_v
    limit = r_low * limit_v / (supply_v - limit_v) if supply_v > limit_v else math.inf

    def span(r_fixed):
        return v_out(supply_v, r_fixed, r_low) - v_out(supply_v, r_fixed, r_high)

    values = [round(step * 10 ** decade) for decade in range(1, 6) for step in E24]
    usable = [r for r in values if r <= limit]
    if not usable:
        raise ValueError("no resistor keeps this divider inside the ADC range")
    return max(usable, key=span)


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--supply", type=float, required=True, help="measured divider supply, V")
    parser.add_argument("--adc-ref", type=float, default=3.3, help="ADC reference, V")
    parser.add_argument("--cold", type=float, nargs=2, required=True, metavar=("TEMP", "OHM"))
    parser.add_argument("--hot", type=float, nargs=2, required=True, metavar=("TEMP", "OHM"))
    parser.add_argument("--r-fixed", type=float, help="fixed resistor to check, ohm")
    args = parser.parse_args()

    r_low, r_high = sorted((args.cold[1], args.hot[1]))
    r_fixed = args.r_fixed
    if r_fixed is None:
        r_fixed = suggest_r_fixed(args.supply, args.adc_ref, r_low, r_high)
        print(f"Suggested fixed resistor (E24): {r_fixed} ohm")
    result = analyse(args.supply, args.adc_ref, r_fixed, tuple(args.cold), tuple(args.hot))

    print(f"ADC input range     {result['v_min']:.3f} to {result['v_max']:.3f} V")
    print(f"ADC steps used      {result['counts']:.0f} of {2 ** ADC_BITS}")
    print(f"Average resolution  {result['deg_c_per_count']:.3f} C per step")
    print(f"Sensor current      {result['current_ma']:.2f} mA, self-heating {result['sensor_mw']:.1f} mW")
    print(f"Open sensor reads   0 V, shorted sensor puts {result['v_short']} V on the input")
    for warning in result["warnings"]:
        print(f"WARNING: {warning}")


if __name__ == "__main__":
    main()
