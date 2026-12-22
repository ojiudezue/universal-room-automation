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
  Linking a zone to a thermostat that already has values copies them.
- One helper, `HVACCoordinator.zone_baseline(zone, preset)`, is the zone baseline for every reader: the arrester
  reference, the startup audit, Custom Preset Ranges (S10), the predictor's release range, the ecobee adapter's held
  range and unsettled-select reference, Dynamic Preset's Home anchor, and the active-overrides sensor.
- An ecobee zone with its own pair for the preset being held is always held as a range, even under the `select`
  hold style (the comfort select would hold the device's numbers).
- Repairs: siblings on one thermostat that disagree on a preset (that preset uses the house value), and a Carrier
  zone with per-zone values outside the Custom Preset Ranges rollout.
- Zone status sensor attribute `comfort_ranges`: per preset, heat, cool and `source` (zone or house).

No per-zone values anywhere = byte-identical to v5.109.10 (Madrone).

## Tests
`quality/tests/test_hvac_zone_baseline.py` (67), plus the Build 1 test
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
| L4 | Master Suite zone status sensor attr `comfort_ranges` (resolve through the registry by unique_id) | `home: {heat 71, cool 76, source zone}`; Upstairs shows `source house` |
| L5 | first dial change on Master Suite | `override_detected` `delta_f` against 71/76 or 69/74 |
| L5b | the save itself | no `override_detected` row for Master Suite in the pass that moved 72/77 to 71/76 |
| L6 | 24 h after enable | no `thermostat_not_holding`, `thermostat_heat_cool_not_reached` or `zone_comfort_range_conflict` Repair |

Madrone: zones 1-3 `climate_write` rows in the first hour have the same shape as the same hour the day before; no
Repair from this release.

## Not in this release
- No adapter-context teardown was added (none exists; carded earlier as D LOW-3).
