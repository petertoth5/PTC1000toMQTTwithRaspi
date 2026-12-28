# RESUME.md

## Most recent change

- First release: controller code, settings, divider and wiring tools, tests, Home
  Assistant package and the guided skill.
- Only the owner can change `main`. Contributors fork and open a pull request, which
  needs the owner's review (`.github/CODEOWNERS`).

## Current state

- Tests with fake hardware pass. The current safety behaviour and the setup steps
  are **not yet verified on a physical installation**.
- Known limitations: `skills/solar-thermal-pump-controller/3-measurement.md`.

## Continuation prompt

> Read CLAUDE.md, then `skills/solar-thermal-pump-controller/SKILL.md`. Ask whether
> the user builds from scratch or develops an existing system, and guide the stages
> from there. Ask before changing pump control logic or thresholds, and before
> committing. Changes to this repository go through a pull request. Run tests with
> `python -m pytest tests` (needs pytest and pyyaml).
