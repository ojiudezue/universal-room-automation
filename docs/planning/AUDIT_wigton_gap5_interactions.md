# AUDIT: Wigton thermostat gap 5 - interactions (read-only, 2026-12-27 11:12 CST)

Read first, completely: `docs/Coordinator/HVAC_ARCHITECTURE_STATE_OF_PLAY.md` (806 lines, header entries, §0-§12, §10 ledger C1-C43).
Code lines are `domain_coordinators/` on develop @6ed25b250.

## 1. What to set: gap AND ranges (both, in one save per zone)

URA does NOT widen a stored pair to satisfy the gap for the zone's own comfort values. It rejects it.
- `zone_range_pair_error` (`hvac_zones.py:137`): `cool - heat < max(BASELINE_MIN_DEADBAND 3, gap)` -> `zone_range_gap_too_small`.
- `_finalize_preset_ranges` (`hvac_zones.py:168-174`) then IGNORES that pair for the preset (INFO once) and the zone falls back to the HOUSE seasonal baseline. Read on every full S1 pass (`refresh_preset_ranges`, `hvac_zones.py:~698-715`), so raising the gap to 5 with 71/75 left in place silently swaps Master Suite Home to the house value on the next full tick.
- `wire_range` (`hvac_strategy.py:1400-1421`) does widen at write time (heat kept, cool raised to heat+ceil(gap)), but that is a wire safety net, not the stored value.

Live read (Zone Manager `01M1XYWYYD8Q2KQ72QW3FRR9FX`, options `zones`; options override data, `merged = {**data, **options}`, `hvac_zones.py:~685`). All four: `hvac_thermostat_min_delta_f` 4.0, `hvac_thermostat_hold_style` `range`. Stored today -> set to:

| Zone (thermostat) | Home | Sleep | Away |
|---|---|---|---|
| Master Suite (`study_hallway_ecobee_master_suite`) | 71/75 -> **71/76** | 69/73 -> **69/74** | 67/77 (keep) |
| Upstairs Zone (`game_room_ecobee_upstairs`) | 72/76 -> **72/77** | 71/75 -> **71/76** | 68/78 (keep) |
| Back hallway (`master_closet_ecobee_downstairs`) | 72/76 -> **72/77** | 71/75 -> **71/76** | 68/78 (keep) |
| Entertainment Zone (same thermostat as Back hallway) | 72/76 -> **72/77** | 71/75 -> **71/76** | 68/78 (keep) |

Gap = **5.0** on all four. Back hallway and Entertainment share a thermostat: they must carry identical pairs or the preset is a sibling conflict (house value + Repair, `_finalize_preset_ranges`), and the gap is the max across siblings (`hvac_zones.py:834`). Save each zone with gap and ranges in the same submit (the form validates the pair against the submitted gap, `config_flow.py:12268`). (Format: heat/cool.)

## 2. Interactions checked

| Check | Code | Verdict |
|---|---|---|
| Where the gap applies | `wire_range` `hvac_strategy.py:1400-1421`; every ecobee raw write (`set_setpoints` :2326, hold :1438/:1452, `set_preset_range` :2404) goes through it; `_ctx_min_delta` `:1161-1172` reads `ZoneState.thermostat_min_delta_f` (`hvac_zones.py:341`, refreshed per full tick :701-706). Heat kept, cool raised. | safe |
| Pre-heat / pre-cool `MIN_DEADBAND` 2 | `hvac_const.py:474`; `hvac_predict.py:1681,1765` run BEFORE the adapter, which then widens to 5 (`set_setpoints`, `hvac_predict.py:1570,1888,2246`). Ring records the widened values (`hvac_setpoint.py:493`, after `call_kw` rewrite `hvac_strategy.py:2336-2338`). Nothing writes below 5 to an ecobee. | safe (no re-nudge) |
| Funnel guard | `apply_setpoint_guards` `hvac_setpoint.py:159` (high >= low+2) is a floor only; 5 is stricter, so it never fires. | safe |
| Within-manual detection | `classify_manual_setpoint_change` `hvac_override.py:196-253`, tol 0.5 (`hvac_strategy.py:1776`); writes are already >=5 so the unit does not rewrite them, so no changed leg appears. | safe |
| Arrester reference / hold match | `reference_setpoints`/`effective_range` use the same widened values (`hvac_strategy.py:1445-1452`). | safe |
| Nudge / AC ramp | S5 raises `target_high` only (doc §6, via `set_setpoints`): widens, never narrows. | safe |
| Energy pre-heat, arrival pre-heat | `hvac_predict.py:2157,1888`: low +2 with high unchanged gives gap 3, widened to cool +2 (e.g. Home 73/78). Same behaviour as at gap 4 (77), cool leg 1 degree higher. | cosmetic |
| **Pre-cool (energy and pre-arrival)** | Target cool = live/base cool + (-2) (`hvac_const.py:108,500`) but cannot go below live heat + 5. With the zone already on Home 71/76 the target 74 is lifted back to 76: the write equals the baseline and does nothing. From Away (heat 67-68) it still works (67/74). At gap 4 it was 75, i.e. already 1 degree of effect lost; at 5 it is zero for Home/Sleep holds. | **RISK (efficacy only, no loop)** |
| Unit rewrites at exactly 5 | Wigton `ura_activity_log` (read-only, 12-22 00:54Z to 12-27): `climate_write` rows by gap, count / followed by `override_detected` on same entity within 10 s: gap 3 71/13, gap 4 51/8, **gap 5 34/0**, gap 10 82/0. Proxy, but gap 5 shows no rewrite; consistent with C42 and unit Min Delta 5. | safe (supports the change) |

## 3. Doc claims vs code
- `hvac_const.py:474` comment `MIN_DEADBAND ... Ecobee auto mode minimum` is wrong for the Wigton units (their own minimum is 5, SoP §5b). The adapter, not this constant, enforces the gap.
- SoP §5b/C42 "9 of 40 sub-5 writes rewritten" and my proxy (21 of 122 sub-5 writes followed by an override row) are different measures, not a contradiction; neither contradicts the code.
- SoP §4.2 (line ~156) still says the gap field is 5-10; the same bullet and the 12-22 header correct it to 3-10 (code `hvac_const.py:798` = 3). No code conflict.
- No doc claim says a stored 71/75 is auto-widened; the code says the opposite (section 1).
- `entry.data["zones"]` differs from `entry.options["zones"]` on Wigton; options win. Edit through the UI, not the `data` copy.
