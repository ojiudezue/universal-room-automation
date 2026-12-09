# Wigton G5 baseline week, 2026-11-30 .. 2026-12-06 (read-only) - 2026-12-07

Generated 2026-12-07 02:01 CST by ura-prober during the overnight pass (card WIGTON-G5-BASELINE-WEEK-1).
Same method, unit list and mapping as `AUDIT_wigton_sensor_fleet_2026_11_28.md`. Nothing on Wigton was changed;
helper scripts in the SSH add-on `/tmp` were deleted. Gate: `RUNBOOK_wigton_ura_reenable.md` G4/G5.

**Not yet confirmed as THE baseline.** The card asked to confirm with the operator that guests were gone. The data
suggests the house emptied after the long weekend (fleet daily transitions fell from 55 on 12-01 to <= 26 from 12-03),
but that is an inference. Operator confirms or picks the 12-03..12-06 subset.

## Answer first

- **Baseline fleet median: 2.4 re-triggers per unit per day** (median of the 17 units' weekly means; the median of the
  7 daily fleet medians is 1). Thanksgiving week was 2.0, so the ordinary week is about the same. G5 pass line
  (<= 50% of baseline) is about **1.2/day fleet median**.
- **Master Bath is the one outlier, a 2.7-day burst:** 83, 77, 65 re-triggers on 11-30, 12-01, 12-02 (about 24
  transitions an hour round the clock), then 0-2/day after 12-02 ~17:30. No number/switch change, no unavailable gap.
  Cause unknown. Weekly mean 32.6/day, 7.3 sub-5 s flaps/day. Not usable as a baseline value.
- **Game room 3.9/day** (Thanksgiving 14.1; 15 and 9 on 11-30/12-01, then 0-2) and **Grandma 6.7/day** (Thanksgiving
  10.7; steady 4-11). Only Master Bath averages over 10/day.
- **Other G5 flags clear for the 17 units:** max sub-5 s flaps 7.3/day (Master Bath; line 20); longest continuous `on`
  3.9 h (Down Guest; line 12 h).
- **G4 regression: Living Room anti-interference is OFF** since 2026-12-01 11:41:44 CST (recorder and Z2M state.json
  agree). The other 16 are ON. Actor unknown (Z2M log only reaches 11-28). The runbook assumes ON on all 17.
- **Unbound spare Scullery flaps heavily:** 59.3 re-triggers/day, 33.1 sub-5 s flaps/day. Bound to no room, so no URA
  effect.
- Z2M `configuration.yaml` now has `availability: enabled: true` (the 11-28 audit said not configured). Not checked
  whether it is effective or when it changed.

## Per-unit table

`rt` = re-triggers/day: `off` stretches under 30 s between two `on`s, counted on the day the `off` started.

| unit (room) | rt/day | daily rt (11-30 -> 12-06) | transitions/day | flaps <5 s/day | longest on (h) | on-cycles |
|---|---|---|---|---|---|---|
| Down Guest Bedroom | 2.9 | 0,2,10,1,3,0,4 | 59.7 | 0.86 | 3.9 | 209 |
| Up Guest Bedroom | 0.9 | 0,2,1,0,1,2,0 | 32.6 | 0.14 | 0.9 | 114 |
| Kelechi | 0.0 | 0,0,0,0,0,0,0 | 1.1 | 0.00 | 0.2 | 4 |
| Chinenye | 2.6 | 1,0,3,2,2,6,4 | 60.1 | 0.43 | 0.2 | 211 |
| Grandma | 6.7 | 4,4,5,11,7,8,8 | 105.7 | 2.00 | 3.2 | 370 |
| Formal Dining | 2.4 | 7,7,0,1,1,1,0 | 42.6 | 1.00 | 1.6 | 149 |
| Game room | 3.9 | 15,9,2,0,0,0,1 | 28.9 | 0.57 | 3.8 | 101 |
| Gym | 2.1 | 3,3,3,5,0,1,0 | 33.6 | 1.00 | 3.2 | 118 |
| Kitchen | 3.0 | 3,3,5,4,1,5,0 | 57.7 | 0.57 | 1.4 | 202 |
| Laundry | 0.1 | 1,0,0,0,0,0,0 | 10.0 | 0.00 | 0.2 | 35 |
| Living Room (anti-int OFF) | 3.4 | 3,8,8,3,1,0,1 | 60.3 | 0.71 | 0.7 | 211 |
| **Master Bath** | **32.6** | **83,77,65,0,1,2,0** | 240.7 | **7.29** | 0.4 | 843 |
| Master Bath shower | 0.4 | 0,0,0,2,1,0,0 | 19.1 | 0.00 | 0.5 | 67 |
| Master Bedroom | 7.4 | 3,5,5,5,11,14,9 | 128.0 | 2.14 | 1.1 | 448 |
| Media Room | 0.0 | 0,0,0,0,0,0,0 | 0.0 | 0.00 | 0.0 | 0 |
| Receiving Room | 0.0 | 0,0,0,0,0,0,0 | 11.4 | 0.00 | 0.7 | 40 |
| Study | 0.1 | 0,0,0,0,0,0,1 | 13.7 | 0.00 | 1.5 | 48 |
| spare recievingRM (unbound) | 0.1 | 1,0,0,0,0,0,0 | 9.0 | 0.00 | 11.9 | 32 |
| spare MorningRM (unbound) | 2.3 | 0,6,1,3,1,1,4 | 48.4 | 0.57 | 8.6 | 170 |
| spare Scullery (unbound) | 59.3 | 86,92,58,40,47,52,40 | 137.1 | **33.14** | 7.0 | 481 |

## Fleet (17 URA-bound units)

| measure | Thanksgiving (11-21..11-28) | baseline week (11-30..12-06) |
|---|---|---|
| median re-triggers/unit/day (unit weekly mean, then median) | 2.0 | **2.4** |
| daily fleet median re-triggers | n/a | 1, 2, 2, 1, 1, 0, 0 |
| fleet total re-triggers/day | n/a | 123, 120, 107, 34, 29, 39, 28 (Master Bath 83/77/65 of the first three) |
| daily fleet median transitions (info) | 34-68 | 32, 36, 55, 12, 26, 28, 18 |
| weekly median transitions/unit/day | 70.9 | 33.6 |
| max sub-5 s flaps/unit/day | 3.57 (Game room) | 7.29 (Master Bath) |
| max longest continuous `on` | 6.7 h | 3.9 h (Down Guest) |

## G5 re-run targets (if this week is accepted as the baseline)

| unit | baseline rt/day | 50% line |
|---|---|---|
| fleet median | 2.4 | ~1.2 |
| Game room | 3.9 | 1.95 |
| Grandma | 6.7 | 3.35 |
| Master Bath | 32.6 (burst, not usable) | n/a |

## Anti-interference and numbers

| check | result |
|---|---|
| `switch.*_anti_interference`, recorder last value | ON on 16/17; **Living Room OFF** since 12-01 11:41:44 (was `on` 11-28 23:35:39) |
| Z2M `state.json` | agrees: 16 ON, Living Room OFF |
| `number.*` changes in window (68 entities) | none |

## Not verified

- What flipped Living Room anti-interference OFF on 12-01 11:41 (Z2M log ends 11-28).
- Why Master Bath burst for ~2.7 days and stopped 12-02 ~17:30 (no Z2M log/battery/LQI read). Quiet since; unoccupied
  vs silently stuck unknown.
- Household ground truth (guests gone?) - inferred from the transition drop only.
- A separate fleet median for the quieter 12-03..12-06 subset was not computed.
- Kelechi and Media Room saw almost no occupancy, so their 0.0 is not evidence the tuning works.
- Recorder starts 2026-11-26 04:12 CST (~10 days retention): this week's raw data is gone by ~12-10.

## Method

One SSH session to `wigton`, Python `sqlite3` on `file:/config/home-assistant_v2.db?mode=ro`. Entity ids from
`states_meta` via the HA-prefix -> Z2M friendly-name mapping in `/config/zigbee2mqtt/configuration.yaml`. Per presence
`binary_sensor`: carry-in state before the window plus all `on`/`off` rows in `[2026-11-30 00:00, 2026-12-07 00:00)`
CST, unknown/unavailable ignored, repeats collapsed. Re-trigger, transition, flap, longest-on as defined above and in the
11-28 audit. Fleet medians over the 17 URA-bound units.
