# AUDIT: ura-v9 Energy page facts (read-only probe)

Run: Mon 2026-12-07 03:14 CST (HA state timestamps below are UTC; 09:14 UTC = 03:14 CST).
Sources: `ssh ha` `.storage/core.entity_registry`, `core.config_entries`, live `get_states` via `scripts/ura_v9/generate.py:42 ws_run` (run with `.venv-ha/bin/python`; system python lacks aiohttp), repo files cited. No HA state changed.

## 1. Energy ground-truth doc
- There is no single "topology / microgrid" doc. The canonical energy reference is `docs/Coordinator/ENERGY_COORDINATOR_MANUAL.md`. Its section 4.3 is titled "Money and forecast maths - ground truth" (line 489), and its section 4 header lists the SPAN/Emporia series (line ~605-615). Supporting: `docs/ENERGY_MANAGEMENT_EXPLAINER.md` (entity table line ~498-501 lists all four Moes sockets as "L1 charger socket 1..4"), `docs/planning/AUDIT_ev_sensor_surface.md` (L1 plug measurement, lines 77-106), `docs/SPAN_REMAP_WORKSHEET.md`.
- EV charging per the manual: EVSEs = Garage A and B (L2, Emporia), plus "L1 plugs"; "L1 and L2 EVSEs are on parity" (manual:172). Per-charger options are switch / power / energy today / energy month / SPAN breaker / current limit for A and B, plus "L1 plugs" (manual:381-382). Precedence of who may start/stop a charger is in section 2.4b (manual:204). EV source series for history: `span_panel_car_charger_consumed_energy`, then `garage_a_evse`; `garage_b_evse` is junk (manual:614-615). Note `sensor.span_panel_car_charger_consumed_energy` no longer exists in live states (renamed per SPAN worksheet:24).

## 2. Third EV charger = the Moes L1 smart-plug bank
Representation (registry, not names):
- Platform `tuya` (config entry title `offers@udezue.com`), device_id `8a7a304e85906e4b7363133d565d8fdf`, four switches `switch.smartplug_moes_wifi_garagealeftfront_socket_1..4`, unique_ids `tuya.eb01dc5fc3007fc0b7hfrqswitch_1..4`. The device has NO power or energy entities (registry lists only the "Socket" switches). Confirmed by `AUDIT_ev_sensor_surface.md:77-78`.
- URA config (CM entry `core.config_entries`, options): `energy_l1_charger_entities = [socket_1, socket_2]`, each with `<entity>_self_modulates=false`. Sockets 3 and 4 are NOT configured as chargers (live state: socket_3/4 `on` since 2026-12-06T22:53:53, socket_1/2 `off` 09:14:32).
- URA knows it: `SmartPlugController` (`domain_coordinators/energy_pool.py:3686`, "L1 chargers", peers of EVSEs for TOU, drain, fill-priority, onset gate). Power is an estimate only: `estimated_power = L1_ESTIMATED_POWER_W if is_on else 0` (`energy_pool.py:4779`), `L1_ESTIMATED_POWER_W = 1440` (`energy_const.py:1845`), `power_source: "switch_status"`. No measured circuit, no SPAN circuit, no Emporia channel is wired to it (AUDIT_ev_sensor_surface.md:94 proposes wiring an Emporia garage circuit; not done).
- URA entity: `binary_sensor.ura_energy_coordinator_l1_charger_garage_a` (unique_id `universal_room_automation_energy_l1_charger_garage_a`, class `EnergyL1ChargerBinarySensor` `binary_sensor.py:3229`; on when any configured socket on via `energy.l1_charger_active`). Live: `off` (09:14:52 UTC). Fire evidence: `AUDIT_ev_battery_soc_settings.md:86` shows 6 drain-pause onsets in 7 days all on sockets 1/2 and zero on garage_a/garage_b, so the L1 plugs are the most-used chargers in practice.
- v9 Energy page does NOT show it. `pages.py:354-357` EV card reads only `ev_charge_rate_garage_a`/`_b` (live 0.0 / 0.0, last_updated 2026-12-06T22:54:34), the EV status/plan sensors, and fill/resume numbers; template `EN_EV` (pages.py:203-211) prints "Chargers A x kW | B y kW". Nothing for L1.
- Two existing L2 chargers: Emporia `charger.emporia_vue.428771` = `switch.garage_a` (off) with power `sensor.garage_a_power_minute_average` (0.0), energy `sensor.garage_a_energy_today` (0.0), current limit `number.garage_a_evse_emporia_wifi_garagea_current_limit`, SPAN breaker `switch.span_panel_car_charger_breaker`; B likewise (`switch.garage_b`, `sensor.garage_b_power_minute_average`, breaker `switch.span_panel_garage_b_evse_breaker`). SPAN circuit sensors also exist: `sensor.span_panel_garage_a_evse_power` 0.0 W, `sensor.span_panel_garage_b_evse_power` 188.5 W (idle draw, B switch off, 09:14:55 UTC).
- Cars: Mazda CX-90 PHEV is platform `mazda_cs` (VIN `JM3KKBHA5S1206494`): `sensor.garage_a_2025_cx_90_phev_preferred_charge_level` = 14 (last_updated 2026-12-06T23:11:39), `..._fuel_distance_remaining` = 170.26, `binary_sensor.garage_a_2025_cx_90_phev_preferred_plugged_in` = off, `switch.garage_a_2025_cx_90_phev_preferred_charging` = off, `device_tracker.garage_a_2025_cx_90_phev_preferred_device_tracker` = home (GPS 30.313958,-98.015417). The "garage_a" in the entity name is the HA area/device name, not a charger link. BMW X5 xDrive50e is platform `bmw_connected_drive` (VIN `5UX43EU03R9T70088`): entities are only controls (charging switch, target SOC, AC limit select, charging mode, climate, buttons, device_tracker), no SOC/range/plug sensors exist; ALL are `unavailable` since 2026-12-06T22:54:42 (HA restart time). The v9 EV card hard-codes "BMW X5 - not connected / placeholder" (pages.py EN_EV).
- Which car is where: no entity says. The Mazda tracker only says `home`; nothing maps a car to a plug or garage bay. The operator statement (Mazda on L1 beside BMW in Garage A) cannot be confirmed from any entity.
- Gap summary: (a) L1 power/energy is unmeasured (estimate 1440 W per on socket); (b) v9 shows no L1 row; (c) sockets 3/4 are on but unconfigured.

## 3. Savings semantics (producers read)
Posture cells (pages.py:158-169, entities at 312-315):
| Cell | Entity | Live (UTC stamp) | Producer |
|---|---|---|---|
| Spent today | `sensor.ura_energy_coordinator_energy_cost_today` | 0.8094 (09:14:51) | `EnergyCoordCostTodaySensor` sensor.py:11933 -> `energy.cost_today` energy.py:13692 -> `CostTracker` (energy_billing.py:782). Net = import cost - export credit; attrs billing_source_today "counters" (Emporia), import_kwh 9.334. |
| Saved today | `sensor.ura_energy_coordinator_energy_savings_total_today` | 0.0 (06:04:17) | `EnergySavingsTotalTodaySensor` sensor.py:12620 = arbitrage today + peak-avoidance today |
| This cycle saved | `..._energy_savings_total_this_cycle` (class `...TotalBillingCycleSensor` sensor.py:12654, unique_id `..._billing_cycle`) | 45.48 (03:00:12) | arbitrage 14.0882 + peak-avoidance 31.3931 |
| This cycle spent | `sensor.ura_energy_coordinator_energy_cost_this_cycle` | 48.2013 (09:14:51) | `EnergyCostCycleSensor` sensor.py:12038; DB cycle net_cost + today (energy_billing.py:573). Cycle start 2026-11-24, import 601.27 kWh, export 89.60 kWh. Excludes the fixed charge. |
| Bill forecast | `sensor.ura_energy_coordinator_predicted_bill` | 137.30 (09:04:21) | `EnergyPredictedBillSensor` sensor.py:12082; source "utility": actual_to_date 41.83 + remainder_cost 62.97 + fixed_charge 32.5 (attrs). Includes the fixed charge; the cycle-spent cell does not. |

Meaning of "saved" (answer to the question): it is NOT "cost avoided versus no URA". It is a counterfactual versus no solar plus battery:
- Peak-avoidance (31.39 of 45.48 this cycle; 699.70 of 775.65 lifetime): per tick, `solar-served-locally kW x dt x effective_import_rate(now)`; battery-served energy earns $0 here (`PeakAvoidanceTracker.accumulate`, energy_billing.py:1049-1160; METHODOLOGY energy_billing.py:1224: "Display-only; not billing-grade"). This credits all solar used directly by the house, which would happen without URA's control.
- Arbitrage (14.09 cycle): discharge in mid-peak/peak earns `effective_rate(now) - basis/RTE` (manual 4.3), signed, can be negative.
- So "this cycle without URA would have cost 45.48 + 48.20 = 93.68" is loose: it is roughly "without solar and battery", before export credit and fixed charge differences. The sensor's own attribute `predicted_bill_without_solar_battery` (sensor.py:12255) is the intended counterfactual bill name. The posture sub-label "$X without URA" = cost+saved (pages.py:167) inherits that looseness. Today's value ($0.81 + $0.00) is consistent: it is 03:14 CST and nothing has been served locally yet (peak-avoidance only accrues from solar/discharge).
- Not summed into these totals: HVAC AC-ramp savings (separate family, "rough_estimate", `sensor.ura_hvac_coordinator_76_ac_ramp_savings_today` 0.0, `_77_..._this_cycle` 0.41, `_78_..._lifetime` 0.54).

All-time (lifetime) entities exist:
| Entity | Live | Meaning |
|---|---|---|
| `sensor.ura_energy_coordinator_energy_savings_total_lifetime` | 775.65 | arbitrage lifetime 75.95 + peak-avoidance lifetime 699.70 (class sensor.py:12688; arbitrage = live `SUM(savings)` of `arbitrage_cycles` table when rows exist, else baseline; fence comment at sensor.py:12700-12715) |
| `sensor.ura_energy_coordinator_arbitrage_savings_total` | 75.95 | 113 cycles, 2692 accrual rows, mixed history (pre-cutover charge-time credit, post-cutover discharge-time) |
| `sensor.ura_energy_coordinator_energy_savings_peak_avoidance_lifetime` | 699.70 | baseline_usd 699.70 since 2026-07-26T23:37:57Z, delta_since_baseline 0.0 (rolled into baseline daily) |
Other savings/cost entities: `..._arbitrage_savings_today` 0.0, `..._arbitrage_savings_this_cycle` 14.09, `..._energy_savings_peak_avoidance_today` 0.0, `..._peak_avoidance_this_cycle` 31.39, `..._energy_kwh_avoided_this_cycle` 685.44 kWh, `sensor.universal_room_automation_predicted_cost_tomorrow` 7.3. The v9 Saved card already reads the lifetime entity (pages.py:368); the posture strip does not show it.
Falsifier checked: lifetime 775.65 = 75.95 + 699.70 matches attrs; cycle 45.48 = 14.0882 + 31.3931 matches.
Caveat: the lifetime peak-avoidance figure starts 2026-07-26, so "lifetime" is since that date, not since install.

## 4. ura-v8 "Top draws now"
- Source: `/config/.storage/lovelace.ura_v8`, view `energy` (views/3), section 0, card index 6, a `markdown` card (`_ura_addon: house_draw` section). Template in full: iterate `integration_entities('span_panel') | select('match','sensor\\.span_panel_.*_power$')`, skip unknown/unavailable, drop any whose friendly_name (lowercased) contains one of `['battery','current power','feed through','mains','metering','off grid','unmapped','unknown','generator']`, strip "Span Left "/"Span Right "/" Power" from the name, sort by watts descending, show `[:5]` as a two-column table "Circuit | kW" (2 decimals), heading "Top draws now". No auto-entities involved.
- Shows 5 items.
- Defect found by evaluating the same filter on live states: the exclusion list does not drop "Grid Power" / "Site Power". Live top of the list: Span Left Grid Power 2.76 kW, Span Right Site Power 1.75, Span Right Grid Power 1.75, Span Left Site Power 1.01, then A/V Main Power 0.73, Subpanel Power 0.60 (37 sensors matched, 0 excluded by state). So v8 shows panel-level aggregates in its top 4 and real circuits only at slot 5 right now. Whoever ports it to v9 should add `grid`, `site` to the exclude list (or select circuit-only sensors via the registry).

## 5. Dead / unknown entities read by the v9 energy page
Extracted every entity id from the generated energy views in `scripts/ura_v9/out/ura_v9.json` and checked live state. No entity is `unknown`, `unavailable` or missing (the one regex hit `button.press` is a service name, not an entity). Degraded but alive:
- `sensor.generac_2325624_status_2` = "Stopped"; `..._status_text_2` = "The generator has experienced an overload fault ... (E2100)" (last_updated 2026-12-06T22:53:34). Real fault text; the Microgrid card row shows it in orange.
- `sensor.phalanxu8_423_ups_my_ups_status` = `COMMLOST` (22:53:38); the card already maps this to "Not reporting".
- `sensor.envoy_482543015950_current_power_production` = 0.0 and `..._production_ct_power` = 0.0 with last_updated 05:38:51 UTC: night, expected.
- Stale-ish car data: CX-90 charge level/range last updated 2026-12-06T23:11:39 UTC (about 10 h old).
- `button.ura_energy_coordinator_evse_force_charge_30_min` state is a timestamp string (normal for a button).
- BMW entities are not referenced by the page (hard-coded placeholder).

## Open items for the dashboard owner
1. Add an L1 row (sockets 1 and 2 state, estimated 1.44 kW each, labelled estimate) to `EN_EV`; entities: the two switches or `binary_sensor.ura_energy_coordinator_l1_charger_garage_a`.
2. Decide on the "without URA" wording (it means without solar and battery, mostly solar self-use).
3. Optional: show lifetime savings on the posture strip; entity exists.
