# v5.109.1 — Energy coordinator for a house with a charger and no home battery ("charger-only profile")

**Cards:** WIGTON-EVSE-EVIQO-1 (Tier 2-DB, regression-prone; 4 reviews), EC-FUNCTION-ISOLATION-1 (disposed here).
**Plan:** `docs/planning/PLANNING_ec_charger_only_profile.md`. Review record: `docs/reviews/code-review/v5.109.1_ec_charger_only_profile.md`.

## Why

Wigton has an EV charger (Eviqo, over MQTT) and no home battery, solar or rate plan. Turning on the energy coordinator
there would have run Madrone's battery strategy against entities that do not exist: "battery level unknown" pages before
each rate change, the PEC peak schedule driving the charger, and HVAC pre-cooling for peaks the house does not have.
Operator 2026-12-20: "A (recommended): turn on the energy coordinator at Wigton for the charger only. ... Yes", and
"maybe more decoupling and isolation for key energy functionality? Toggles?"

## What

- **Battery-absent profile (D1).** With no Envoy / battery configured (`battery_configured: false`), the EC sends no
  battery, Envoy, SOC, grid-fill, export or storm-guard pages, never engages the blind-window guard or drain precedence
  on a charger, and never calls a battery entity. Battery presence is read from 13 option keys.
- **Rate-plan source (D2).** New option **Rate plan**: Legacy (today's behaviour), Rate file, Built-in PEC, or **No rate
  plan**. Under No rate plan URA never starts, stops or throttles the charger on its own: no peak pause, no grid import
  cap, no excess-solar charging, no load shedding of the charger or pool, and the HVAC energy constraint is neutral.
  Safety-hazard load sheds still apply (held up to `HAZARD_SHED_HOLD_NO_RATE_PLAN_S` = 30 min, then released).
  - A backstop in `_execute_service_action` drops any charger / plug / current-limit command under No rate plan,
    whichever owner produced it.
  - Switching to No rate plan hands back, once, any charger pause or solar-follow throttle URA itself placed before
    (retried if the call fails). Only at a house with **no battery**: at a battery house nothing is released.
  - **No rate plan is refused when a battery is configured** (form error); a stored `none` meeting a battery resolves
    to Legacy with one warning. A battery house whose rate file fails to load keeps its battery strategy and nothing
    is handed back.
  - Absent key: Legacy if a battery is configured or the rate-file toggle is on, otherwise No rate plan (one rule,
    shared by runtime and the form). The rate-file toggle defaults on, so Wigton sets No rate plan explicitly.
- **Madrone unchanged (D2b).** A recorded Madrone day (Legacy, Envoy, rate file) replays byte-identical through the new
  code (`test_madrone_golden_day_byte_identical`). It covers the decision tick's action list, NM sends and the sensor
  states the replay drives; it does not cover every HA listener path.

## Tests

Cycle + wiring + 19 sibling files: 707 passed. Per-site mutation drills: every load-bearing site RED (builder: 65 + 33 +
fix-up drills; orchestrator re-ran two on 8fd65fce5: backstop off → 4 failed, battery-house guard removed → 6 failed;
restored → 204 passed). Full-suite name-diff vs 958796cd7: see the validation table below. A test-fixture leak (module
re-import left parent-package bindings stale, breaking ~90 later `test_ec_*` tests in some orders) was found by the
name-diff and fixed in 8fd65fce5.

## Live validation (prospective; replaced by the validated table after restart)

- **Madrone:** `rate_plan_source` legacy, `battery_configured: true`, `evse_control_permitted: true` on the EC
  diagnostic sensor; battery strategy and reserve unchanged; next TOU boundary still switches `switch.garage_a` with URA
  context; no new WARNING/ERROR from the energy coordinator.
- **Wigton (after enabling the EC with the Eviqo slot A and Rate plan = No rate plan):** EC entities exist,
  `battery_configured: false`, `rate_plan_source: none`, `tou_file_status` disabled; zero EC NM pages; zero URA service
  calls to `switch.evipower_dfk9_charging` / `number.evipower_dfk9_current_limit`; HVAC energy constraint neutral.

## Not done / deferred

- Winter morning pre-heat (fixed 05-06 window) at Wigton: decided with the HVAC enablement (card WIGTON-URA-REENABLE-1).
- DPM per-zone heating: DPM-PER-ZONE-HEAT-1.
