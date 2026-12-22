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
- At boot, a persisted comfort-select hold is dropped under `range` (one INFO line, and a save is requested). With
  nothing held, the arrester measures against the Seasonal Baseline, not the device's stale comfort, while a §9e gate
  keeps S1 off.
- Trip-wire D3 (`note_hold_mismatch`):
  - Each full S1 tick counts an ecobee that reads something other than its S1 target.
  - It does not count while any of these hold: a §9e gate (a/b, c, d, e), freeze, egress pause, observation mode, an
    unreadable thermostat, or a mode other than heat_cool.
  - At `ECOBEE_HOLD_MISMATCH_TICKS` = 3 it raises Repair `thermostat_not_holding` and sends one HIGH NM per thermostat
    per local day.
  - A matched tick clears it. Setting the knob to 0 turns it off. Carrier and Generic do nothing.

## Tests
`quality/tests/test_ecobee_hold_style.py` (55 tests). The option-C suite `test_hvac_w1c_p2_ecobee_rev4.py` now runs
under `select` style with all of its test bodies unchanged. The option-B suite and the 168 W1-C P1 Carrier goldens pass
unedited.

## Live acceptance (Wigton, Build 1 alone; per plan §9)
| # | One-shot read | Pass | Discriminates against |
|---|---|---|---|
| L1 | Climate states of Upstairs, Downstairs and Master Suite ≤ 10 min after enable, house Home | All three read 72/77 in `heat_cool` | the bug: Upstairs / Master Suite at 70/75 |
| L2 | `climate_write` rows since enable | B1 `set_hvac_mode`, then S1 `set_temperature`; zero `select.select_option` | Branch S still live |
| L3 | House Sleep + 15 min | Downstairs and Upstairs (and Master Suite) at the Sleep baseline 71/76 | Sleep on the device's own comfort |
| L6 | 24 h after enable | No `thermostat_not_holding` or `thermostat_heat_cool_not_reached` Repair | schedule fight |

Madrone: a one-shot read after deploy. Zone 1-3 `climate_write` rows in the first hour have the same shape as the same
hour on the day before. No Repair from this release.
