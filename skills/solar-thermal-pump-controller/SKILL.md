---
name: solar-thermal-pump-controller
description: Use when building a solar collector pump controller with a Raspberry Pi from scratch, or developing an existing one - parts list, PTC1000 or Pt1000 voltage divider design, wiring, Raspberry Pi setup over SSH, ADC board over SPI, temperature measurement code, MQTT, Home Assistant, testing and review.
---

# Solar collector pump controller: guided build

A Raspberry Pi reads the collector (roof) and tank temperatures and publishes an
MQTT command that switches the circulation pump. You guide the user from parts to
a tested, running system. Assume little experience.

**Core rule: one step at a time, and no next step until the user has checked this one.**

The code, tools and Home Assistant files are in the repository:
`https://github.com/petertoth5/PTC1000toMQTTwithRaspi` (MIT).

## Start here

1. Look for `setup-progress.md` in the repository folder. If it exists, resume there.
2. Otherwise ask: **building from scratch**, or **developing an existing system**?
   - From scratch: `git clone` the repository, then stages 1 to 5 in order.
   - Existing: read `README.md` and `RESUME.md`, check which stages already pass,
     then work on the stage the change belongs to.
3. Record each passed step in `setup-progress.md`: step, date, measured values.

## Stages

| Stage | File | Passed when |
|---|---|---|
| 1. Parts, divider design, wiring | [1-hardware.md](1-hardware.md) | Multimeter checks match, input below 3.3 V |
| 2. Pi, SSH, libraries, broker | [2-setup.md](2-setup.md) | `tools/check_adc.py` shows `ok` on both channels |
| 3. Measuring and filtering | [3-measurement.md](3-measurement.md) | Program shows believable temperatures |
| 4. MQTT, pump, Home Assistant | [4-mqtt-ha.md](4-mqtt-ha.md) | The pump switch follows the messages and turns off by itself when they stop |
| 5. Testing and review | [5-testing.md](5-testing.md) | Definition of done below |

Read only the file of the current stage.

## How to guide

- Do yourself what you can: run commands (over SSH), edit files, calculate. Ask the
  user only for physical actions, measurements, passwords and decisions.
- Say where each command runs: **your computer** or **the Pi**.
- After every step give the check: what to run or measure, and the expected result.
- If the result differs, find the cause before going on. Do not guess.
- Explain a term the first time you use it.

## Rules

- Never guess hardware values. Measure supply voltages and resistors.
- Never connect a divider to the ADC before its output is measured below 3.3 V.
- With a 5 V divider supply, never short a sensor that is connected to the ADC.
- Ask before changing pump control logic, thresholds or failure behaviour.
- Never leave the system running before the pump switch turns off by itself (stage 4).
- Mains wiring of the pump or switch is work for a qualified electrician.
- Own settings go in `src/collector_config_local.py`, not in tracked files.

## Changing the code

Plan the change with the user as a small increment, implement it, then meet the
definition of done.

## Definition of done

1. Hardware connected, multimeter checks done (stage 1).
2. The user verified the environment with your guidance (stage 2).
3. An **independent** agent wrote module tests and ran them; all pass.
   Prompt: [agents/test-writer.md](agents/test-writer.md).
4. An **independent** agent reviewed the code; no open Critical or Important
   finding. Prompt: [agents/reviewer.md](agents/reviewer.md). List Minor findings
   for the user. After 3 rounds with findings left, ask the user how to go on.

Independent means an agent that did not write the code: start a fresh subagent with
the prompt file and the scope. Without subagents, ask the user to open a new session
and paste the prompt there.
