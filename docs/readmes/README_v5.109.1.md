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

## Validated 2026-12-20 (post-restart, both houses on v5.109.1 via Marketplace install)

| Criterion | Result | Evidence |
|---|---|---|
| Install | PASS | `update.universal_room_automation_update` installed v5.109.1 at both houses; manifest `v5.109.1`; HA RUNNING after restart (19:55) |
| Madrone unchanged (D2b/INV-3) | PASS | `sensor.ura_energy_coordinator_tou_period` attrs `rate_plan_source: legacy`, `battery_configured: true`, `evse_control_permitted: true`, `tou_file_status: ok`; battery strategy `self_consumption`; no URA WARNING/ERROR in the error log after restart |
| Madrone TOU boundary still drives `switch.garage_a` | as-expected, not yet observable | next boundary after restart; the golden-day test covers it in-suite |
| Wigton EC on, charger only | PASS | Coordinator Manager options: energy coordinator enabled, slot A = `switch.evipower_dfk9_charging` / `sensor.evipower_dfk9_power` / `number.evipower_dfk9_current_limit`, rate-file toggle off, no Envoy/storage entities; 82 EC entities created |
| Wigton profile flags | PASS | `rate_plan_source: none`, `battery_configured: false`, `evse_control_permitted: false`, `tou_file_status: disabled` |
| Wigton HVAC constraint neutral (INV-2b) | PASS | `sensor.ura_energy_coordinator_hvac_constraint` = `normal`, offset 0.0, reason "no rate plan configured" |
| Wigton no EC pages (INV-1) | PASS | `notification_log` since enable: perimeter alerts only, zero energy/battery pages |
| Wigton no charger commands (INV-2a) | PASS | `switch.evipower_dfk9_charging` off, last changed 19:57:51 by a non-URA context (restart), untouched after enable |
| Wigton charger meters | PASS | utility_meter helpers `sensor.evipower_dfk9_wigton_charger_energy_today` / `_month` (source `sensor.evipower_dfk9_session_power`, periodically resetting) wired into slot A today/month |

Notes:
- The options form stores No rate plan as an absent key at Wigton, because it equals the absent-key default (no battery, rate-file toggle off) and untouched defaults are not written. Runtime resolves `none`. Turning the rate-file toggle ON later would resolve Legacy; set Rate plan explicitly if that toggle is ever changed (card WIGTON-EVSE-EVIQO-1 residual).
- The battery-strategy sensor at Wigton reads "Envoy unavailable — holding (no commands issued)". That is display text only, with no page and no command; card residual to show "No battery" instead.

## Not done / deferred

- Winter morning pre-heat (fixed 05-06 window) at Wigton: decided with the HVAC enablement (card WIGTON-URA-REENABLE-1).
- DPM per-zone heating: DPM-PER-ZONE-HEAT-1.
