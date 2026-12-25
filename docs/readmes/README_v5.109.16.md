# URA v5.109.16: ecobee zone preset match (select the comfort when it carries the zone's numbers)

Card: WIGTON-ECOBEE-ZONE-PRESET-MATCH-1. Plan: `docs/planning/PLANNING_ecobee_zone_preset_match.md` (reviewed,
`docs/planning/REVIEW_plan_ecobee_zone_preset_match.md`). Tier 2-DB (3 framing-disjoint code reviews + framing G +
live validation). Operator rule (O1, 2026-12-23): "Stay if we can set the preset numbers directly. If not hold and flag".

## What
- **Capability, never brand.** New adapter read `can_write_preset_numbers()`: Carrier True (S10 edits the preset's own
  numbers through `set_activity_setpoint`), ecobee over HomeKit and Generic False. All decisions live in `hvac.py`;
  the adapter only answers the capability and reads the device's comfort (`device_comfort`).
- **The match check.** For a thermostat that cannot write preset numbers, under hold style "Use the thermostat's
  comfort settings" (`select`), with a per-zone pair for the preset: URA selects the comfort (Home / Sleep / Away), and
  once the select has settled (180 s window) it compares the unit's legs with the zone's RAW pair (0.5 °F).
  - match: the hold stays a select (preset-driven).
  - mismatch: URA holds the zone's numbers as a range on the same full tick, raises Repair
    `thermostat_comfort_mismatch_<thermostat>_<preset>` (unit vs zone numbers, how to fix) and sends one HIGH
    notification per thermostat per local day (its own per-day dict; the D3 `thermostat_not_holding` notice does not
    suppress it, nor the reverse).
  - unverifiable: a select that never settled within 900 s (unit not in heat_cool) holds the range, INFO only, no
    Repair. It expires once the unit reads heat_cool with both legs and that select is no longer the hold; the next
    S1 tick then selects again.
- **One check per settle.** Every new select (S1, arrester revert, borrow return, recheck) is checked on the first full
  tick after it settles. A mismatch is rechecked after `THERMOSTAT_COMFORT_RECHECK_S` (86400 s), at a restart, and at
  once when the zone's pair changes. Verdicts are RAM only; a hold restored from storage is never a check source
  (`Held.from_storage`), so after a restart S1 re-selects and that select is the check.
- **Producer outside the S1 loop.** `_note_comfort_matches()` runs once per FULL pass at the top of
  `_apply_house_state_presets`, before the per-zone loop and before the Repair evaluator, so no per-zone `continue`
  (egress, row-1 hold, pending-arm, D7) can skip it. Fast runs only read verdicts.
- **S10 downgrade gated.** When S10 turns a held range back into a comfort select (`set_preset_range` step 3), that
  select respects §9e gates a/b, c and e (new `reselect_gate` argument; Carrier and Generic ignore it).
- **Display.** Zone status `comfort_ranges.<preset>.device = {heat, cool, verdict, checked_at}` and
  `comfort_checks_today`, only on a zone where the check applies (never Carrier, never style `range`).
- **Unchanged:** hold style `range` (the default) and Carrier: byte-identical (168 W1-C P1 goldens pass). Generic
  writes are unchanged; the check and its display apply only to an adapter that can report a device comfort
  (`can_report_device_comfort()`: ecobee True, Carrier and Generic False), so a Generic zone saved with style `select`
  shows no `comfort_checks_today`.
- **Review fix-up.**
  - B-M1: a CM reload that rehydrates a hold (`from_storage`) drops that thermostat's last-select record, so R2
    re-selects once and that select is checked (before: an unchecked select could stay until the next preset change).
  - B-M2: the comfort is the pair the unit lands on (the last state at/before issue + `ECOBEE_SELECT_LAND_S` = 10 s,
    rung 1; F1 shows 0-2 s with one transient). If the settle differs from it (a person turned the dial in the
    window), the verdict is `unverifiable` (reason `ambiguous`): no Repair, no notice, and the select is kept, so
    URA writes nothing over the person (pre-cycle behaviour).
  - A-L1: a select whose unit read off heat_cool before the settle (legs later filled from one setpoint by the mode
    enforcer) is `unverifiable` (reason `mode_filled`): no Repair, no notice; the range is held until a clean select.
  - A-L2: the 24 h recheck also clears the checked-settle record, so a select still held is checked again.
  - A-L3 / B-L3: `comfort_checks_today` is counted per thermostat (sibling zones show the same number).

## Knobs (rung 1, `hvac_const.py`)
| Knob | Default | Kill / back-out |
|---|---|---|
| `THERMOSTAT_COMFORT_RECHECK_S` | 86400 | 0 = never recheck by time |
| `THERMOSTAT_COMFORT_VERIFY_DEADLINE_S` | 900 | — |
| hold style (`hvac_thermostat_hold_style`, rung 2, existing) | `range` | `range` = feature off |

## Live acceptance (prospective, Wigton; plan §9)
Order: deploy (no restart while the house sleeps); leave per-zone values (O3); set hold style "Use the thermostat's
comfort settings" on Upstairs, Downstairs, Master Suite; Omonele's app edits (each unit's Home/Sleep/Away comfort = the
zone's numbers; Heat/Cool Min Delta 3 if the app refuses the gap; Hold Action "Until I change it") land before or after.

| # | One-shot read | Pass |
|---|---|---|
| L1 | `climate_write` rows for the first S1 preset change after the style change | one `select.select_option` per thermostat |
| L2 | a unit whose comfort does not match yet (expected: Upstairs Home 70/75 vs 71/74) | `set_temperature` with the zone pair within 2 full ticks of the select; Repair `thermostat_comfort_mismatch_*` naming 70/75 vs 71/74; one HIGH NM |
| L3 | after the app edits (or a preset that already matches) | legs == zone pair, no `set_temperature` for that preset, verdict `match`, Repair cleared |
| L4 | zone status `comfort_ranges` on Master Suite (sensor resolved by unique_id) | `home.device` shows the unit's numbers and verdict; `comfort_checks_today` > 0 after a preset change |
| L5 | 24 h after the style change: `select.select_option` rows per thermostat per preset | ≤ 1 per preset change + ≤ 1 recheck + ≤ 1 per other-writer select |
| L6 | first wall change on a select-held unit | `override_detected` with `delta_f` against the zone pair; no comfort Repair |
| Madrone | zone 1-3 `climate_write` rows, first hour after deploy | same shape as the same hour the day before; no new Carrier attribute; no new Repair |

## Validated
Partial, 2026-12-25 09:40. Madrone restarted 07:38 on v5.109.16; Wigton restarted 09:32 with the house awake.

| # | Result | Evidence |
|---|---|---|
| Install | PASS | manifest v5.109.16 at both houses |
| Boot, Madrone | PASS | 243 `sensor.ura_*`, 3 unavailable: the three `85_ac_reset_last_outcome_*` sensors, which have never fired since 2026-08-23 (not new); climates came back on their Away ranges |
| Madrone (Carrier unaffected) | PASS | `ura_activity_log` `climate_write` rows: 0 from 07:38 to 09:40, and 0 in the same hours on 12-24 (house away, presets steady); 0 comfort-mismatch entries |
| Boot, Wigton | PASS | no URA ERROR/traceback; the 3 ecobees came back on the range hold (Upstairs/Downstairs Home 70/74, Master Suite 69/73), preset_mode None |
| L1-L6 | PENDING | need the hold style switched to "Use the thermostat's comfort settings", which waits on Omonele's ecobee steps (Min Delta 3, then Home/Sleep/Away comfort numbers). Until then the cycle is dark at Wigton by design (style is `range`); tracked on WIGTON-ECOBEE-PRESET-DRIVEN-1 |

## Known limits
- B-L2: verdicts and the one-per-day notice de-dup live in RAM. A mismatching unit may re-send its HIGH notice once
  per HA restart or CM reload that day, and each restart/reload costs one extra select + range per targeted preset.
- B-M2: the person's dial change inside the echo window is kept (no range write), but the arrester does not book it
  as an override (it read the held label inside the window); same as before this cycle.

## Builder notes (deviations from the plan, for review)
- **E10:** the `refresh_preset_ranges()` result is still discarded. Each verdict instead stores the pair it was checked
  against, and the producer expires it whenever `zone_own_pair` differs (level-triggered: catches a ZM save and any
  other pair change; a gap-only change does not cost a re-select). A matched select whose pair changes is re-checked
  against the new pair in the same pass.
- **Unverifiable expiry** adds "and that select is no longer the hold": expiring while the late select is still held
  would let a late settle (B1-filled legs, not the comfort echo) be checked, or leave the unit unchecked with no new
  state to settle from. A late settle of a select already judged unverifiable is never checked.
- `test_hvac_zone_baseline.py::test_style_x_per_zone_matrix[select-home]` now expects `select` (unchecked) and
  `test_select_style_with_zone_pair_writes_range` seeds a mismatch verdict: the Build 2 rule this card supersedes.
  `test_hvac_w1c_p2_rev4_lint.py` `HELD_READERS` gains `device_comfort`.
