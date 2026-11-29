# AUDIT: ledger night-anchor probe (D0), 2026-11-29

Plan: `docs/planning/PLANNING_census_vision_comparison_and_ledger_availability.md` §5 D0 (gate for D2b and the D2a
defaults). Script: `scripts/probes/ledger_night_anchor_probe.py` (read-only; `ssh ha "python3 -" < ...`). Run
2026-11-29 15:16 CST, window 2026-11-22 15:16 -> 11-29 15:16 (recorder holds 7 days), sustain 1800 s.

Attribution is by config and registry only: bedrooms and their sensors from the URA room entries
(`room_type = bedroom`), room occupancy by entity-registry unique id `{entry_id}_occupied`, residents' own rooms from
the CM `person_profiles` option, resident location from the `..._person_<id>_location` sensors. Not modelled: the
BLE-only / override exclusion (R4; the recorder has no per-tick occupancy source) and the latch exit grace.

Resolved live: bedrooms Master, Jaya, Ziri, Guest Bedroom 1, Guest Bedroom 2; own rooms: Master (Oji, Ezinne), Jaya,
Ziri; candidates (no owner): Guest Bedroom 1, Guest Bedroom 2. That equals the two `room_is_guest_room` rooms.

## (i) Night anchor `L = R + G`

| Night | Fire | G (GB2, GB1) | Anchor L | Camera guests at fire | Labelled G (GB1) | Match |
|---|---|---|---|---|---|---|
| 11-22 | no (no sustained qualifying run; window starts 15:16) | | | | 0 | n/a |
| 11-23 | 00:48 | 0, 0 | 4 | 0 | 0 | yes |
| 11-24 | 01:13 | 0, 1 | 5 | 0 | 1 | yes |
| 11-25 | 01:52 | 0, 1 | 5 | 0 | 1 | yes |
| 11-26 | 02:40 | 0, 1 | 5 | 0 | 1 | yes |
| 11-27 | 00:42 | 0, 1 | 5 | 0 | 1 | yes |
| 11-28 | no: `resident_away` (348 samples) | | | | 1 | correctly not fired |
| 11-29 | no (night not over at run time) | | | | | n/a |

Fires on 5 of 7 complete nights, matches the labelled fixture on 5 of 5 fired nights, GB2 = 0 on every fire.
**Go/no-go (>= 3 of 7 and every fired night matches): GO for D2b.** Same result as the §4.1 approximate probe, now
with registry attribution.

## (ii) Dead / unknown bedroom inputs inside night windows (sample counts)

| Room | Input | Samples |
|---|---|---|
| Guest Bedroom 1 | `binary_sensor.occupancy_lux_temp_humidity_hobeian_downguestroom_presence_2` | 1 |
| Guest Bedroom 2 | `binary_sensor.occupancy_lux_temp_humidity_hobeian_upguestroom_presence_2` | 1 |
| Jaya Bedroom | `binary_sensor.mmwave_zigbee_jayabedroom_presence` | 1 |
| Master Bedroom | `binary_sensor.mmwave_temp_hum_lux_zigbee_masterbedroom_presence` | 1 |
| Master Bedroom | `binary_sensor.screek_human_sensor_l13_b38b24_presence` | 8 |
| Master Bedroom | `binary_sensor.switch_mmwave_inovelli_occupancy` | 1 |
| Ziri Bedroom (Bedroom 5) | `binary_sensor.mmwave_zigbee_ziribedroom_presence` | 1 |

Isolated single samples (boot-time `unknown`, most likely) plus the Master Bedroom Screek with 8. None blocked a fire
night above; the dead-input block rule costs little here.

## (iii) Restarts: census gap and door-guard changes in it

Guard set (14 entities: security entry sensors, garage entities incl. two covers, egress-room door sensors). One
member is NOT in the recorder: `binary_sensor.openclose_zigbee_garageadoor_contact`, so INV-RESTORE-NO-INVENT
check 4 (`guard_not_recorded`) would reject every restart until that is fixed (recorder exclude or a dead entity).

| Boot | Gap (s) | Guard state rows in gap |
|---|---|---|
| 11-22 21:49 | 437 | 28 |
| 11-24 22:39 | 835 | 58 |
| 11-24 22:46 | 835 | 58 |
| 11-24 23:30 | 501 | 29 |
| 11-27 02:43 | 424 | 29 |
| 11-27 11:48 | 436 | 29 |

Gaps 424-835 s, all under the planned `RESTORE_MAX_GAP_S` 900. Every gap shows 28-58 guard state rows: the boot
itself writes `unavailable` / restored rows for each guard entity. **Finding for D2a (Ship 2):** "any state change on
a guard entity" as written in D2a step 4 would reject every restart. The D2a build must count only real transitions
(exclude `unavailable` / `unknown` legs and the restore rows) and this probe should be re-run with that rule before
the D2a defaults are fixed. Not acted on in Ship 1.
