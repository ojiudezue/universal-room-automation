# URA v5.109.9: ecobee holds URA's numbers by default, hold trip-wire, and the v9 Setup tab

Card DPM-PER-ZONE-HEAT-1, Build 1 of `docs/planning/PLANNING_ecobee_hold_and_per_zone_heat.md` (Tier 3). Build 2
(per-zone comfort ranges) is not in this release.

## Why
At Wigton on 2026-12-21, URA selected the ecobee comfort setting (option C, Branch S). Upstairs and Master Suite then
held their own Home comfort of 70/75, not URA's Home baseline of 72/77, and URA believed it held Home (§10 C40).

## What
- New Zone → Thermostat field, Advanced section: "ecobee hold" (`hvac_thermostat_hold_style`). It is mirrored to zones
  that share the thermostat. `range` (the default) is "Hold URA's numbers". `select` is "Use the thermostat's comfort
  settings", which is option C exactly. Carrier and Generic thermostats never read it.
- `_branch_for` gains one rung: freeze → stored composition → **style `range` → range hold** → then the option-C
  ladder (vacation, unmapped, no select) for `select` only.
- A persisted (or in-memory) comfort-select hold is kept under `range`, so the zone reads its preset and S1 re-holds a
  range on the first full tick. One style-aware read (`_reference_held`) keeps its device-comfort numbers out of the
  arrester reference: the arrester measures against URA's baseline, not the device's comfort.
- First enable: an ecobee URA holds nothing on reads "no claim", never `manual`. URA writes its range on the first
  full tick (even with the arrester off), and the arrester books no override, compromise or grace for it. After that
  write a person's change at the wall is booked as before. A person's hold (immune hold, TAO, arrester grace, a live
  borrow) always wins: the first write waits until those are clear.
- The hold style is re-read from the Zone Manager config on every full tick, so a change in the form takes effect
  on the next tick with no restart.
- Trip-wire D3 (`note_hold_mismatch`):
  - Each full S1 tick counts an ecobee that reads something other than its S1 target.
  - It does not count while any of these hold: a §9e gate (a/b, c, d, e), freeze, egress pause, observation mode, an
    unreadable thermostat, or a mode other than heat_cool. The arrester being off is NOT an excuse: then a
    mismatch is exactly what the Repair is for (URA does not undo a change made at the thermostat).
  - At `ECOBEE_HOLD_MISMATCH_TICKS` = 3 it raises Repair `thermostat_not_holding` and sends one HIGH NM per thermostat
    per local day.
  - A matched tick clears it. Setting the knob to 0 turns it off. Carrier and Generic do nothing.

## Also in this release: v9 Setup tab (DECISION-TRAINING-MODE-1 D5)
- A Setup tab in the v9 dashboard replaces the separate `/ura-training` page. It is organized by Rooms, Zones, House and
  then coordinators, and lists only the items that need training. It shows five progress states (0, 25, 50, 75, 100%),
  and at 100% reads "URA is set up".
- New switch "Show setup page" (`switch.ura_coordinator_manager_show_setup_page`, unique_id
  `universal_room_automation_show_setup_page`): default ON, restores across restarts, display-only. From 75% the page
  offers a hide control that turns it off, and the phone bar then drops the Setup button.
- The Setup button, the hide tile and Undo show for the owner only. If setup data is unavailable, the page says
  "Setup data unavailable." with no percentage and no hide control. A house with nothing to train (Wigton today) says
  "Nothing to set up at this house yet."
- Static verdict rows are scoped by house and by whether the room exists, and they carry the measured figures (lights on
  when dark: 2 of 273 turn-ons undone, 99.3% right; lights off when empty: 0.7% re-entered within 2 min).
- The D0 exposure matrix in `test_cm_rebind_on_parent_reload.py` lists the switch as display-only (no coordinator copy).

## Review
- Ecobee Build 1 is Tier 3. Plan reviews ran first (completeness, then adversarial build-prediction, plus goal fidelity).
  The build then had four framing-disjoint reviews:
  - A (local correctness): SHIP.
  - B (integration and state machine): findings fixed in fix-ups 1 to 3.
  - C (per-site source mutation, 79 sites): 73 sites went RED. Five were test gaps, now covered by tests and RED. One
    GREEN site is provably equivalent, a duplicate unreadable check in the trip-wire gate.
  - D (adversarial completeness): SHIP.
- Orchestrator check: narrowing the first-enable gate to `("c","e")` (dropping `a_b`) made 3 named tests fail. The source
  was then restored.
- Full-suite name-diff against develop: 28 new names. 26 pass in isolation (the run crossed local midnight, and these
  tests depend on the clock or on run order). 2 were stale field-set pins in `test_zone_house_advanced_fields.py`, updated
  for the new per-zone field.
- Setup tab: Tier 2, reviews A and B. The fixes are in `b2f244363`: the off bar uses `state_not: "on"`, plus the
  data-unavailable and nothing-to-set-up states, the scoped verdicts, owner-only controls, and the null point guard. Of
  12 mutation drills, 11 went RED. The 1 GREEN is a duplicate `pct != null` guard.
- Operator Tier-3 go: 2026-12-22, "Go: Madrone now, Wigton ~08:00".
- Review record: `docs/reviews/code-review/v5.109.9_ecobee_hold_style_and_setup_tab.md`.

## Tests
`quality/tests/test_ecobee_hold_style.py` (78 tests). The option-C suite `test_hvac_w1c_p2_ecobee_rev4.py` now runs
under `select` style with all of its test bodies unchanged. The option-B suite and the 168 W1-C P1 Carrier goldens pass
unedited.

## Validated 2026-12-22 (Madrone restart 02:06 CST; Wigton restart 07:06, heating on 07:08, restart 07:10)

| # | Result | Evidence |
|---|---|---|
| L1 | PASS | 07:14: `climate.game_room_ecobee_upstairs` and `climate.master_closet_ecobee_downstairs` `heat_cool` 72/77 (both zones occupied). `climate.study_hallway_ecobee_master_suite` 68/78: Master Suite empty since 06:54, URA logged `preset_change home -> away reason=vacant_past_grace`, the Away baseline (68/78), as designed. No arrester override row; arrester status `monitoring`, Manual changes today 0. |
| L2 | PASS | `ura_activity_log` 13:11:15Z: `set_hvac_mode site=B1_heat_cool_enforcer` for zone_0/1/2, then `set_temperature site=S1_reason_ladder` for each. Zero `select_option` in the log since boot. |
| L3 | PENDING | Next Wigton Sleep (~23:00 12-22): Downstairs and Upstairs at 71/76. |
| L6 | PENDING | 24 h after enable (07:10 12-23): no hold Repairs; arrester ledger has no override at an ecobee schedule step. |
| S1 | PASS | `switch.ura_coordinator_manager_show_setup_page` on at both houses after restart. |
| S2 | PARTIAL | Wigton v9 saved 07:16 (37 views); Climate flipped to the zone/range page (`Holding 72–77°` per zone, Puppet screenshot 430x1600). Madrone save still blocked by the SSH tunnel reset (DECISION-TRAINING-MODE-1). |
| Madrone no-change | PASS | Madrone HVAC kept running Carrier presets after 02:06; no Repair; no Carrier code path touched. |

Seen, not a failure: the `55_hvac_zone_preset_zone_N` sensors lag the zone decision on ecobee zones (zone_1 shows `home` while the zone is Away; zone_0 shows `none` after `-> home`). The dashboard reads the zone status sensor and is correct. Recorded on DPM-PER-ZONE-HEAT-1.

## Live acceptance (Wigton, Build 1 alone; per plan §9)
| # | One-shot read | Pass | Discriminates against |
|---|---|---|---|
| L1 | Climate states of Upstairs, Downstairs and Master Suite ≤ 10 min after enable, house Home | All three read 72/77 in `heat_cool`, and the arrester ledger has no `override_detected` / revert row for them in that window | the bug: Upstairs / Master Suite at 70/75; or a phantom first-enable override |
| L2 | `climate_write` rows since enable | B1 `set_hvac_mode`, then S1 `set_temperature`; zero `select.select_option` | Branch S still live |
| L3 | House Sleep + 15 min | Downstairs and Upstairs (and Master Suite) at the Sleep baseline 71/76 | Sleep on the device's own comfort |
| L6 | 24 h after enable | No `thermostat_not_holding` or `thermostat_heat_cool_not_reached` Repair, AND a one-shot read of the arrester ledger (`ura_activity_log` arrester rows for the three Wigton zones) shows no override booked at a schedule time with no person at the thermostat | schedule fight. D3 cannot see a device schedule step under a range hold (the arrester books it as a person's change), so the arrester ledger, not the absence of a Repair, is the signal |

Madrone: a one-shot read after deploy. Zone 1-3 `climate_write` rows in the first hour have the same shape as the same
hour on the day before. No Repair from this release.

Setup tab, live:
- S1: `switch.ura_coordinator_manager_show_setup_page` exists at both houses and reads on.
- S2: the v9 dashboard, regenerated and saved, shows the Setup tab at Madrone and "Nothing to set up at this house yet."
  at Wigton (Puppet screenshot).
