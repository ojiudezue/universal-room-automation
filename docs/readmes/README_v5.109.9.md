# URA v5.109.9 (DRAFT) — ecobee holds URA's numbers by default + hold trip-wire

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

## Tests
`quality/tests/test_ecobee_hold_style.py` (78 tests). The option-C suite `test_hvac_w1c_p2_ecobee_rev4.py` now runs
under `select` style with all of its test bodies unchanged. The option-B suite and the 168 W1-C P1 Carrier goldens pass
unedited.

## Live acceptance (Wigton, Build 1 alone; per plan §9)
| # | One-shot read | Pass | Discriminates against |
|---|---|---|---|
| L1 | Climate states of Upstairs, Downstairs and Master Suite ≤ 10 min after enable, house Home | All three read 72/77 in `heat_cool`, and the arrester ledger has no `override_detected` / revert row for them in that window | the bug: Upstairs / Master Suite at 70/75; or a phantom first-enable override |
| L2 | `climate_write` rows since enable | B1 `set_hvac_mode`, then S1 `set_temperature`; zero `select.select_option` | Branch S still live |
| L3 | House Sleep + 15 min | Downstairs and Upstairs (and Master Suite) at the Sleep baseline 71/76 | Sleep on the device's own comfort |
| L6 | 24 h after enable | No `thermostat_not_holding` or `thermostat_heat_cool_not_reached` Repair, AND a one-shot read of the arrester ledger (`ura_activity_log` arrester rows for the three Wigton zones) shows no override booked at a schedule time with no person at the thermostat | schedule fight. D3 cannot see a device schedule step under a range hold (the arrester books it as a person's change), so the arrester ledger, not the absence of a Repair, is the signal |

Madrone: a one-shot read after deploy. Zone 1-3 `climate_write` rows in the first hour have the same shape as the same
hour on the day before. No Repair from this release.
