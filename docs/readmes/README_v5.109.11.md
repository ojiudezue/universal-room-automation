# URA v5.109.11: per-zone comfort ranges (Wigton Master Suite runs its own numbers)

Card DPM-PER-ZONE-HEAT-1, Build 2 (deliverable D2) of `docs/planning/PLANNING_ecobee_hold_and_per_zone_heat.md`
(Tier 3). Build 1 shipped in v5.109.9.

## Why
Wigton's Master Suite should run Omonele's numbers (Home 71/76, Sleep 69/74, Away 67/77) instead of the house-wide
72/77, 71/76 and 68/77, without changing the other zones or Madrone.

## What
- New Zone → Thermostat section, collapsed: "Zone comfort ranges (every season)". Eight fields, a heat-to and a
  cool-to per preset (Home, Sleep, Away, Vacation). Blank means the house value. Values apply in every season,
  are mirrored to zones that share the thermostat, and take effect on the next full HVAC pass after
  saving (no restart). The arrester reference and the held target move in the same pass, so the change is not
  booked as a wall change.
- Form checks: both or neither in a pair; heat 55-80 and cool 65-95; cool minus heat at least the larger of 3 °F
  and the thermostat's min heat/cool gap. Clearing both fields of a pair removes it here and on sibling zones.
  Each box's hint shows the house value a blank box uses (e.g. "70 heat / 77 cool"), and an error names the preset.
  The values belong to the THERMOSTAT: linking a zone to a different thermostat makes it take that thermostat's
  values (a preset the new thermostat has none for is cleared); values typed in the same save win and are checked;
  the old thermostat's zones are never changed.
- One helper, `HVACCoordinator.zone_baseline(zone, preset)`, is the zone baseline for every reader: the arrester
  reference, the startup audit, Custom Preset Ranges (S10), the predictor's release range, the ecobee adapter's held
  range and unsettled-select reference, Dynamic Preset's Home anchor, and the active-overrides sensor.
- An ecobee zone with its own pair for the preset being held is always held as a range, even under the `select`
  hold style (the comfort select would hold the device's numbers).
- Repairs: siblings on one thermostat that disagree on a preset (that preset uses the house value), and a Carrier
  zone with per-zone values that Custom Preset Ranges is not sending (outside its rollout, or the switch is off).
  After a coordinator reload, stale zone-comfort Repairs from the previous instance are deleted on the first pass.
- Custom Preset Ranges restore on an ecobee (switch off, or zone out of the rollout) restores the CURRENT zone
  baseline, never a snapshot taken under an older baseline, and drops any stored composition for zones it is not
  applying (this also clears entries an earlier release stored from a stale snapshot).
- Dynamic Preset Sleep on a zone with its own Sleep pair anchors on that pair's cool (no Home-derived floor), plus
  the weather adjustment and zone offset. Without an own Sleep pair it is unchanged.
- Zone status sensor attribute `comfort_ranges`: per preset, heat, cool and `source` (zone or house).

No per-zone values anywhere = byte-identical to v5.109.10 (Madrone).

## Tests
`quality/tests/test_hvac_zone_baseline.py` (113), plus the Build 1 test
`test_build1_range_held_reasserts_to_zone_pair` re-pointed at the per-zone pair. Every reader and the form/discovery
sites were drilled by source mutation; each goes red on a named test.

## Live validation (prospective, plan §9; Wigton)
Setup: set Master Suite Home 71/76, Sleep 69/74, Away 67/77, Vacation 67/77; leave hold style at `range`. No restart
needed (the values apply on the next full HVAC pass).

| # | Check | Pass |
|---|---|---|
| L1 | 3 climate states within 10 min, house Home | Downstairs 72/77, Upstairs 72/77, Master Suite 71/76, all `heat_cool` |
| L2 | `climate_write` rows since the save | S1 `set_temperature`; zero `select.select_option` |
| L3 | house Sleep + 15 min | Downstairs/Upstairs 71/76; Master Suite 69/74 |
| L3b | house Away + 15 min | Master Suite 67/77; Downstairs/Upstairs 68/77 |
| L4 | Master Suite zone status sensor attr `comfort_ranges` (resolve through the registry by unique_id) | `home: {heat 71, cool 76, source zone}`; Upstairs shows `source house` |
| L5 | first dial change on Master Suite | `override_detected` `delta_f` against 71/76 or 69/74 |
| L5b | the save itself | no `override_detected` row for Master Suite in the pass that moved 72/77 to 71/76 |
| L6 | 24 h after enable | no `thermostat_not_holding`, `thermostat_heat_cool_not_reached` or `zone_comfort_range_conflict` Repair |

Before reading L1/L3/L3b: check Dynamic Preset state first (`sensor.ura_hvac_coordinator_active_preset_overrides`,
`resolved_ranges`). With a DPM override active the cool leg reads DPM-shifted (anchor + adjustment), not the bare
number above; the heat leg is unaffected.

Madrone: zones 1-3 `climate_write` rows in the first hour have the same shape as the same hour the day before; no
Repair from this release.

## Not in this release / known residuals (documented, no code)
- No adapter-context teardown was added (none exists; carded earlier as D LOW-3).
- A-L3: the thermostat min heat/cool gap itself is read at discovery only (the comfort refresh uses the gap in config
  for its own check, but `ZoneState.thermostat_min_delta_f` waits for a restart).
- D-LOW-1: a stored Custom Preset Ranges composition lags a comfort-value save by one S10 pass cadence (~10-20 min)
  before it is recomputed from the new baseline.
- D-LOW-2 (review summary: "Carrier first hold after save"): on a Carrier zone, a preset hold made right after a
  comfort-value save holds the device profile as it is until S10 rewrites it (same cadence as D-LOW-1).
- C-G16: the startup audit's resolver-None branch is unreachable in production (the coordinator always wires the
  resolver); kept as the byte-identical fallback, tested directly.

## Validated 2026-12-22 (post-restart, both houses, ~14:25 CT)

| Criterion | Result | Evidence |
|---|---|---|
| Installed at both houses | PASS | manifest `v5.109.11` at Madrone and Wigton after `update.install` |
| Houses back in the right state | PASS | Madrone `sensor.universal_room_automation_house_state` = away; Wigton = home_day |
| Unset path unchanged (INV-C) | PASS | every `sensor.ura_hvac_coordinator_*zone_*_status` `comfort_ranges` source = house for home/sleep/away/vacation at both houses; Wigton ecobees hold 72/77 (house Home), Madrone Carriers on away |
| No new URA errors after restart | PASS | log scan: one Energy `switch.turn_on` failure on a Moes Wi-Fi smart plug (device offline, not this release); no hvac/config_flow tracebacks |
| L1 Master Suite Home 71/76 | PASS | ranges entered 14:36 via the Zone Manager options flow (operator asked me to); `climate.study_hallway_ecobee_master_suite` target 71/76 at 14:41 (next pass); `sensor.ura_hvac_coordinator_50_zone_1_status` comfort_ranges home/sleep/away source=zone, vacation house; other ecobees stayed 72/77; no manual/override log line, no zone_comfort Repairs |
| Explicit ranges on the other zones | PASS (saved) | Upstairs and Downstairs set to Omonele's doc picks 72/77, 71/76, 68/78 (same as house); Downstairs value mirrored to Entertainment Zone (shared thermostat) |
| L3 Sleep 69/74 Master Suite, 71/76 others; L3b Away 67/77 | PASS | 12-23 00:24: Master Suite 69/74, others 71/76. Away: Master Suite 67/77 at 12-23 10:44 and later (zone vacant), others 68/78 |
| House-value hints in the form | PASS | form placeholders returned `house_home` 72 heat / 77 cool etc. for Master Suite |
