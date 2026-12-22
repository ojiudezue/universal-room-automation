# v5.109.12 — Thermostat min heat/cool gap may go down to 3 °F

Card: WIGTON-NARROW-RANGES-1 (Tier 1).

## What changed
- Zone → Thermostat → Advanced → "Min heat/cool gap" (`hvac_thermostat_min_delta_f`) now accepts **3–10 °F** (was 5–10).
  The default is still **5 °F**, so nothing changes for any thermostat until an operator lowers the value.
- One constant: `HVAC_THERMOSTAT_MIN_DELTA_MIN_F` 5.0 → 3.0 (`domain_coordinators/hvac_const.py`, rung 1). It must
  never go below `BASELINE_MIN_DEADBAND` (3). The form selector now reads the min/max constants instead of literals.
- A stored value below 3 is clamped to 3 when read (was 5). The per-zone comfort range check and the ecobee wire range
  use the stored gap, so with a 3 °F gap a 72/75 pair is accepted and a 71/74 range is sent as 71/74.
- Helper text: "3–10 °F. Must be at least the thermostat's own Heat/Cool Min Delta setting (ecobee: Installation
  Settings → Thresholds). Lower the setting on the unit first."

## Why
Omonele's Wigton questionnaire asked for narrower heat/cool ranges than 5 °F apart.

## Operator actions (per ecobee, in this order)
1. On the unit: Installation Settings → Thresholds → Heat/Cool Min Delta → set to the gap you want (3 or 4 °F).
2. Then in URA: Zone → Thermostat → Advanced → Min heat/cool gap → the same value.
Doing step 2 without step 1 makes the unit rewrite URA's narrower range, and the hold reads `manual`.

## Acceptance criteria
- **Test:** `test_hvac_w1c_p2_ecobee.py::test_narrow_gap_3_reaches_the_ecobee_wire_range` (stored 3 → 71/74 sent;
  absent / 5 → 71/76), `::test_fix_min_delta_stored_value_is_clamped_to_3_to_10`,
  `test_hvac_zone_baseline.py::test_form_gap_reads_through_min_delta_from` (gap 3: 72/75 ok, 72/74 rejected; gap 5:
  72/75 rejected), `test_zone_house_advanced_fields.py::test_zone_hvac_min_delta_field_range_is_3_to_10_default_5`.
- **Live:** after restart, every Wigton zone still reads gap 5 (no stored value changed) and the held ranges do not
  change (no new `climate_write` rows caused by this release).
- **Live:** the Zone → Thermostat form shows the gap field with min 3.
