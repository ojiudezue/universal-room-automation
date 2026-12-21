# AUDIT: Garage arc completion, B0 probe (Madrone live, Wigton for one item)

Run 2026-12-20 18:44-19:10 CST by `ura-prober`, read-only. Spec: `PLANNING_garage_arc_completion.md` §3 and §7 B0; methods from
`AUDIT_garage_d0_t0_probe_2026_12_20.md`. Recorder opened `mode=ro` over `ssh ha`; one `sudo cat` of `/config/.storage/*`
for read (no writes, no service calls, no Bermuda diagnostics, no profiler). Entities resolved through
`core.entity_registry` / `core.device_registry` (platform, device_id) and `.storage/person`. I did NOT read the PRESENCE
state-of-play doc or `SENSOR_FLEET_CLASSES.md` for this probe (only the plan, the D0 audit and `arrival_approach.py`);
every claim below comes from live data or cited code.

## 0. Answer first (gates)

| Gate | Outcome | Numbers |
|---|---|---|
| **B2a** (un-skip iCloud3) | **GO** | share of arrivals with a near-or-approach phone decision >= 15 s before the manual open: (i) HA-app trackers only **5/27 = 19 %**, (ii) app + iCloud3 **18/27 = 67 %** (+48 points, gate asks +10). Jaya 0/7 to 4/7, Ziri 0/13 to 9/13 (both gain coverage). |
| **T2 inputs** | numbers in §2 | After the in-car gate: **0 rings in 7.29 d** (zero false, zero true). Without in-car, speed gate only: <= 500 m 14 rings, 0 false; 1-1.5 km 16 rings, 1 false = 4.1/month = 12 exposure min/month. |
| **B2g iOS zones** | **NOT EVALUATED** | No passive zone exists, none can be added read-only; history shows iOS region triggers only for the home region. Needs an operator live test. |

Three findings the plan does not yet state (each changes B2a/B2d/B2g wiring):

1. **No iCloud3 tracker and not even Ezinne's HA-app tracker is attached to any `person.*`.** `.storage/person` item
   trackers: Oji = bermuda + private_ble + `phalanxiphone15promaxcflare` (app) + samsung_a73 + two Mac/iPad `_2` trackers;
   Ezinne, Ziri, Jaya = BLE only. `ArrivalApproachProducer.resolve()` reads `person.*` `device_trackers`
   (`arrival_approach.py:286-296`), so today the phone_gps group exists for Oji alone, and Oji's app tracker never sent a fix
   inside 8 km for either of his 2 arrivals. Un-skipping the platform alone adds nothing until iCloud3 trackers are attached
   to the person (B2g's "iCloud3 tracker on each person"); that attachment is the real B2a prerequisite.
2. **iCloud3 for Oji/Ezinne is not an independent source.** Their iCloud3 trackers carry attribute `mobile_app` naming the
   app tracker and `location_source: MobApp` on 538/848 (Oji) and 111/628 (Ezinne) rows; app-vs-iCloud3 fix separation
   median 0.0 m (Oji, n=202) and 0.002 m (Ezinne, n=97) versus 54.5/159.2 m cross-person (ownership check). For Jaya and
   Ziri `mobile_app: None`, `location_source: iCloud` on 100 % of rows: iCloud3 is their only phone location. The whole
   (ii) gain at the arrival level is Jaya/Ziri (and cadence for Ezinne).
3. **In-car on-state set misses most Oji audio values.** `GARAGE_IN_CAR_ON_STATES` (`const.py:4607-4609`) contains
   `carplay` but not `bluetooth a2dp` / `bluetooth hfp`; see §3.

## 1. Replay over every manual open (B0 #1)

**Method.** Opens = cover transition `closed -> opening|open` on either Madrone door, 12-13 04:12 to 12-20 18:44 CST
(7.29 d, 56 opens; the recorder keeps 7 days, `purge_keep_days: 7`). Residents = `person.*` minus
`security_lockout_excluded_persons = ["person.wall_kiosk"]` (CM entry options): Oji, Ezinne, Jaya, Ziri. Platforms resolved
by registry: `mobile_app` (Oji `device_tracker.phalanxiphone15promaxcflare`, Ezinne `device_tracker.zinny_s_iphone_15`),
`icloud3` (`phalanx_iphone`, `zinny_iphone`, `jaya_iphone`, `ziri_iphone`), BLE `bermuda`/`private_ble_device` (two each).
Owner of each phone tracker is from the device registry device name, validated by fix separation (above); not from entity
slugs. iPads/Macs excluded. **Arrival** = a home edge (fused `person.*`, BLE, or phone) in [-120, +30] s of the open, with
the person away >= 15 min (`AUTO_OPEN_MIN_AWAY_MIN`) at open-120 s: 27 arrivals (Ziri 13, Jaya 7, Ezinne 5, Oji 2; D0 had
24 over a slightly shorter window). All 27 also carry a BLE edge, so the BLE-labelled subset equals the full set (no
phone-selection bias). The shipped pure helpers `phone_gps_state` and `haversine_m` were copied in; closing speed and the
300 s staleness drop follow `signals()` (`arrival_approach.py:413-431`: best distance across the set, speed from the last
change of that distance). A per-tracker-closing variant (the B2a text) gave identical numbers. Decision = first fix with
state approach (<= 1500 m and closing >= 20 km/h), near (<= 500 m) or home; lead = open time minus that fix time; look-back
900 s (`AUTO_OPEN_EPISODE_MAX_S`). BLE home edge = last `not_home -> home` of a BLE tracker in [open-900, open+30].

| Set | Arrivals | Decision before open | >= 15 s lead | Median lead (those with a decision) |
|---|---|---|---|---|
| (i) app trackers by owner | 27 | 5 | **5 (19 %)** | 36.6 s |
| (ii) app + iCloud3 | 27 | 18 | **18 (67 %)** | 249.7 s |
| iCloud3 only | 27 | 17 | 17 (63 %) | 271.0 s |
| BLE home edge | 27 | 27 | 3 (11 %) | 8.0 s |
| phone (ii) OR BLE | 27 | 27 | 18 (67 %) | n/a |
| (i) as shipped (attached to `person.*`) | 27 | Oji only: 0 | 0 (0 %) | n/a |

"Near" alone (<= 500 m): (i) 5 fixes, 3 with >= 15 s (median 18.1 s); (ii) 17, 12 with >= 15 s (median 23.1 s).

Per person (>= 15 s phone decision, n arrivals):

| Person | n | (i) app | (ii) app + iCloud3 | BLE >= 15 s |
|---|---|---|---|---|
| Oji | 2 | 0 | 0 (no fix within 900 s; last fix about 8 km out, about 27 min earlier) | 0 |
| Ezinne | 5 | 5 | 5 | 1 |
| Jaya | 7 | 0 (no app tracker) | **4** | 2 |
| Ziri | 13 | 0 (no app tracker) | **9** | 0 |

9 of 27 arrivals (33 %) have no phone decision >= 15 s even with iCloud3 (Oji 2, Jaya 3, Ziri 4: no fix inside 1.5 km in
the last 900 s); for them BLE (median 8 s, max 18.6 s except one -24.9 s) is the only input. Look-back 1800 s gives 19/27
(70 %); look-back 3600 s 20/27 (74 %), the extra reach being loitering near home. No accuracy filter is applied, as shipped.

**Caveats.** n = 27 over one week; evaluation only at fix times (the shipped interval tick between fixes could only add a
later decision, never an earlier one); closing speed uses 2 fixes so a first fix inside 500 m reads `near` without speed.
The arrival label requires a home edge, so arrivals with no edge in the window are invisible (as in D0).

**Gate B2a: GO.** (ii) - (i) = 67 % - 19 % = +48 points >= 10, and Jaya/Ziri gain coverage. Prerequisite from finding 1:
attach each iCloud3 tracker (and Ezinne's app tracker) to its `person.*`, otherwise `resolve()` never sees them.

## 2. False side after gates (B0 #2)

**Method.** Same trackers (ii), per resident, whole window. Ring candidate = away >= 15 min and a fix in a band with closing
>= 20 km/h; episodes merged within 900 s, first fix per band counted; **false = no garage open (either door) in the next
600 s**. Exposure = false x 180 s (`AUTO_OPEN_NO_ENTRY_S`) = 3 min. Month scaling x 30/7.29 = 4.11.
In-car gate: only `sensor.phalanxiphone15promax_audio_output` (Oji, same device as the app tracker, registry
`device_id 4d7ae96c...`) exists; `person_in_car_entities` is **unset** in the CM options (§5) so the shipped gate has no
entity for anybody. I applied the shipped on-set (`carplay` only) and a looser one (CarPlay or Bluetooth A2DP/HFP).

| Band | Raw (away >= 15 min only) | + closing >= 20 km/h | + in-car (CarPlay) | + in-car (CarPlay or BT) |
|---|---|---|---|---|
| <= 500 m: episodes / false | 64 / 49 | 14 / **0** | 0 / 0 | 0 / 0 |
| 1-1.5 km: episodes / false | 20 / 5 | 16 / **1** | 0 / 0 | 1 / 0 |

| Band | False per month (speed gate, no in-car) | Exposure min/month | After in-car gate |
|---|---|---|---|
| <= 500 m | 0.0 | 0 | 0 observed (not measurable: 0 rings) |
| 1-1.5 km | 4.1 (1 episode, Ziri) | 12 | 0 observed |

Raw pre-gate, context only: <= 500 m 49 false = about 202/month = 605 exposure min/month (Jaya 21, Ziri 26: slow or
stationary fixes near home; 2 Oji); 1-1.5 km 5 false = 20.6/month = 62 min. After the in-car gate **no ring existed at
all** (0 of 14/16 speed-passing episodes had in-car on: the gate has no entity for Ezinne, Jaya, Ziri, and Oji had no
ring-band episode with a speed fix), so "zero false" is a zero-denominator result, not evidence the false rate is low; it
discriminates nothing about the gate. The speed-only row is the usable T2 input: every <= 500 m episode that passed the
speed filter was followed by a garage open within 600 s (14/14); the one 1-1.5 km false was a Ziri pass. Opening on
"phone <= 500 m with closing >= 20 km/h" alone is therefore supported by 14/14 in this week; opening at 1-1.5 km would have
been wrong 1 time in 16.

## 3. Live entity shapes (B0 #3)

- **iCloud3 tracker** (`device_tracker.phalanx_iphone`, `jaya_iphone`, `ziri_iphone`, `zinny_iphone`; platform `icloud3`):
  attributes include `latitude`, `longitude`, `gps_accuracy` (3-12 m seen), `source_type: gps`, `zone`, `trigger`
  (e.g. `iCloud@6:43:39a`, `retry@5:23:09p`), `location_source` (`iCloud` | `MobApp`), `mobile_app` (entity id or `'None'`),
  `home_distance`, `distance_to`, `waze_distance`, `last_timestamp`, plus
  banner keys (`----- DEVICE CONFIGURATION ... -----`); full key list from the latest row of `phalanx_iphone`. Fix cadence
  are in D0 §5.
- **Oji's `sensor.phalanxiphone15promax_audio_output`** (7.3 d, 316 rows): Built-in Speaker 124, unavailable 123, Bluetooth
  A2DP 50, **CarPlay 11**, Bluetooth HFP 5, Built-in Receiver 3. With `GARAGE_IN_CAR_ON_STATES` only the 11 CarPlay rows
  read `on` (`in_car_state` lower-cases and compares, `arrival_approach.py:140-151`); A2DP/HFP read `off`. `..._activity` is
  `unavailable` on 252/252 rows (Ezinne's 24/24, `..._activity` for `zinny_s_iphone_15` is also unavailable); her
  `sensor.zinny_s_iphone_15_audio_output` is disabled by integration.
- **Omonele (Wigton, reachable, recorder only since 12-10, restart today 11:52 CST).** `sensor.omonele_android_bluetooth_connection`
  state is a device COUNT (`0`, `1`; `unavailable`/`unknown` at boot), `state_class: measurement`. Names live in
  **`connected_paired_devices`** (list of `"MAC (name)"`, e.g. `"14:13:0B:5C:8D:39 (fenix 7S)"`), also
  `connected_not_paired_devices` (list, empty in all rows) and `paired_devices` (all pairings, includes
  `"1C:D3:AF:2B:EE:00 (Palisade)"`). Across her 11 rows the car was never in `connected_paired_devices` (only the watch):
  the in-car value has not been observed yet. `binary_sensor.omonele_android_android_auto`: `off`, attribute
  `connection_type: Disconnected` (4 rows). `sensor.omonele_android_detected_activity`: registry-disabled
  (`disabled_by: integration`), 3 rows `unavailable`/`unknown`/null, no values. Madrone's Android phone
  (`sm_a736ba`/`samsung_a73`): bluetooth, android_auto, detected_activity entities all disabled by integration, 0 rows.

## 4. Garage room cameras and vehicle legs (B0 #4)

All four garage-family room entries (Garage A `01KH050K3F...`, Garage B `01KMQQ2A41...`, Garage Hallway `01KM7E0N5G...`,
Kitchen Hallway Garage `01KK0NSJX3...`) have `room_cameras = []` (null for Kitchen Hallway Garage): **zero room-camera
vehicle legs reach the open score today**. Neither cover's registry device exposes an in-bay vehicle/laser sensor (entities
on the two devices: motion, motor, obstruction, button, dry-contact for the ratgdo; motion, motor, obstruction, wall button
for the GDO blaQ). Garage cameras that exist but are not room cameras: UniFi Protect `garage_a`/`garage_b` (device
`f84347c3...`/`da2ea2728...`) with `binary_sensor.garage_a_vehicle_detected`, `garage_b_vehicle_detected`; Frigate `_2` twins
`camera.garage_a_2`/`garage_b_2` with only person/all occupancy and motion legs (no car/vehicle binary_sensor). Parked-car
dwell, 7.3 d: `garage_a_vehicle_detected` 45 on-spells, median 46 s, p90 86 s, **max 111 s**, 0.5 h total on;
`garage_b_vehicle_detected` 0 spells. A vehicle leg is a pulse (not held while a car sits), so steady-on is not observed on
the Protect leg at Madrone; the ratgdo32 laser case (INV-C6) cannot be measured here. `camera.garage_b_2` is in the
integration entry's `perimeter_cameras` list (§5) although it is a garage-interior camera: B1b's "perimeter AND not any
room's camera" rule would not catch it (it is in no room's camera list); decide it explicitly.

## 5. Live config (B0 #5)

CM entry `01KJEC3FYPYAGBQKZWC94CR8GR` options: **no key** `garage_open_required_signals`, `security_auto_open_enabled`,
`security_auto_open_persons`, `person_in_car_entities`, `auto_open_approach_radius_m`, `garage_confirm_entities` is stored
(searched for `auto_open`, `garage`, `in_car`, `required`, `approach`). So effective: required signals = default
`("in_car",)` (`const.py:4568`), allowlist = empty (`persons()` returns `[]`, `arrival_approach.py:266-270`), no in-car
entity, approach radius 1500. Stored: `security_garage_entities = [cover.ratgdov25i_dbfe2a_door,
cover.konnected_f0f5bd523b00_garage_door]`, `security_lockout_approach_zone = zone.home`, `security_lock_check_interval =
60.0` (the plan assumes the 30-min default; live value is 60 min or 60 s, unit not checked), `security_auto_follow false`.
Calibrator (`.storage/universal_room_automation.decision_calibration`, read via sudo): `garage_open` state **training**,
threshold null, accepted_t null, exposure_months 0.0027, table_version 1, `episodes: []`, `misses: []`, `ledger: []`,
registered 2026-12-20 22:21:58 UTC (recently reloaded; this is zero accrued evaluations, consistent with plan §3).
Integration entry `01KAYV8P69B381KCK3516YVM76` `perimeter_cameras` (12): `camera.reolinkstudybporchptz`,
`camera.rear_ptz_high_resolution_channel`, `camera.utilities_ptz_high_resolution_channel`, `camera.front_side_ptz`,
`camera.armcrest`, `camera.hot_tub`, `camera.pool_equipment`, `camera.g5_bullet`, `camera.back_yard`,
`camera.madroneptultra`, `camera.sonoffwindow`, `camera.garage_b_2`. `doorbell_lite` / `madrone_g6_entry` (D0's driveway
cameras) are NOT in this list.

## 6. Zone wake (B0 #6)

- **Zones:** recorder holds 4 `zone.*` entities (`zone.home`, `zone.ic3_stationary_1/2/3`); `/config/.storage/zone` does not
  exist (no user-defined zones). 4 of the iOS 20-region cap (upper bound: the 3 `ic3_stationary_*` zones are created by
  iCloud3; 1 of 3 has attributes, radius 100 m, `passive: False`; the other two have no attribute rows). **No passive zone
  exists.** The 20-region budget leaves 16, ample for the plan's two approach zones.
- **iOS `last_update_trigger`:** exposed as a sensor, not a tracker attribute (tracker attrs: altitude, battery_level,
  gps_accuracy, in_zones, latitude, longitude, source_type, tracking_type, vertical_accuracy). Oji's
  `sensor.phalanxiphone15promax_last_update_trigger` (same device as his app tracker) shows `Geographic Region Exited` 16 and
  `Geographic Region Entered` 9 in 7.3 d (others: Launch 211, Signaled 167, Background Fetch 64, Significant Location
  Change 48, Push 43, Retry 34, Periodic 11). Example: Entered 12-13 13:51:29 / 13:51:52, open 13:51:43. Ezinne's sensor is
  registry-disabled. Only the home region and iCloud3 stationary zones exist, so these prove region wake for the home
  zone, **not** for a passive approach zone, and crossing-to-fix latency was not computed (a second same-event row 20-60 s
  later is common, and the two registrations' fixes were not matched).
- **B2g iOS geofence-wake gate: NOT EVALUATED** (needs an operator-added passive zone and a crossing).

## 7. Falsification and open items

- A zero ring count after the in-car gate would also appear if the in-car join were broken; I checked the join separately:
  CarPlay rows exist (11) but none inside a ring band with speed >= 20 km/h, and no other resident has an entity at all.
- The (ii) vs (i) delta would vanish if iCloud3 fixes were copies of the app fix; that is true for Oji/Ezinne (0 m
  separation) but they already have app coverage; Jaya/Ziri carry the gain (`location_source: iCloud` 100 %).
- Not done: score-threshold grid and seed-table crossing times (`GARAGE_OPEN_DEFAULT_THRESHOLD` input) since no score
  function replay was requested for B2a; Android High Accuracy ring timing (no Android phone with location at Madrone);
  region-wake latency; `security_lock_check_interval` unit.
- Scratch (local, positions inside): `/private/tmp/claude-501/s/453826036758/scratchpad/{b0_raw.json,b0_arr.json,b0_replay.py,b0_false.py}`.
