# Wigton light-up audit (read-only), 2026-12-19

Generated 2026-12-19 12:35 CST by ura-prober. Wigton (HA 2026.12.2, 192.168.17.243) was only read: `ssh wigton`, recorder opened `file:/config/home-assistant_v2.db?mode=ro`, `.storage/*` and `/config/zigbee2mqtt/*` read by Python. No service calls, no config writes, no restarts, no Bermuda diagnostics, no profiler. Helper scripts ran from stdin (nothing left in the add-on `/tmp`; `ls /tmp` there shows only `.bashio`). Method and gates: `RUNBOOK_wigton_ura_reenable.md:11-19`, `AUDIT_wigton_sensor_fleet_2026_11_28.md`, `AUDIT_wigton_g5_baseline_week_2026_12_07.md`, `SENSOR_FLEET_CLASSES.md` (ZG-204ZX = presence radar). The recorder only holds 2026-12-09 04:12 CST onward (`min(last_updated_ts)` in `states`), about 10 days.

## Answer first

| Gate | Verdict today | One-line evidence |
|---|---|---|
| G2 switch-lookup fix installed | **PASS** | `update.universal_room_automation_update` installed `v5.108.62` = latest `v5.108.62` (recorder 12-19 12:19:34; `custom_components/universal_room_automation/manifest.json` version `v5.108.62`). Runbook needs >= v5.103.48. |
| G3 room configs clean | **PASS for devices; 2 URA-own sensors in the House pseudo-room** | 147 entity ids across 19 room entries, merged `{**data, **options}` (options win, `coordinator.py:386` per the 11-28 audit): zero entity_category config/diagnostic, zero names matching anti_interference/detach/indicator/child_lock/led/relay_mode, zero ids missing from the registry. Only flags: `House` room entry lists `binary_sensor.universal_room_automation_anyone_home` and `sensor.universal_room_automation_climate_delta` (URA's own entities, sensors not switches). |
| G4 sensor fleet tuned | **FAIL, anti-interference only: 4 of 17 OFF** | OFF: Kelechi, Chinenye, Grandma, Living Room. All numeric targets pass on all 17 (motion <= 6, static <= 6, fading 120, distance <= 4 except Master Bedroom 5 and Living Room 5; Master Bath 3). Kelechi, Chinenye, Grandma regressed to OFF on 12-16 (see section 1c). |
| G5 flicker down | **FAIL** | Fleet median 1.86 re-triggers/unit/day over 12-12..12-18 vs pass line ~1.2 (baseline 2.4). Game room 3.00 (line 1.95), Grandma 9.43 (line 3.35). Sub-5 s flap and stuck-on clauses pass. **Master Bath burst has recurred and is ongoing** (24.7/day; ~18 transitions/hour round the clock since 12-13 ~14:00). |
| G11 Omonele enrolled | **NOT MET** | An IRK device (Private BLE `Omonele`) exists, created today 11:51 CST, but it is not on `person.omonele` (`.storage/person` lists 6 mobile_app trackers only, none the Private BLE one), and there is no house state to compare against (URA off). Only one person exists. |

G1 (stall vector) was not in scope and was not checked. Things the operator should know first:

1. IRKs are real now. Four `private_ble_device` entries were created 2026-12-19 11:51-12:14 CST: Omonele, Chienye, Grandma Joe, Kelechi. Bermuda is installed (custom component + entry created 2026-09-06) with a parallel `*_bermuda_tracker` for each. Nobody but Omonele has a `person.*`.
2. Only `person.omonele` exists, and its `device_trackers` list includes five Madrone-owner devices (MadroneAir, M4 Desktop, M1 Air, OkosisiPadMini6, PhalanxiPhone15ProMax). These all read `unknown` (no GPS), so the person is driven solely by `device_tracker.omonele_android`. That is harmless today but wrong for identity work.
3. Security surface is thin: no locks, no door/window contacts, no garage door cover, no siren, no smoke/leak sensors; the one alarm panel entity (`alarm_control_panel.wigton_udmp_alarm_manager_2`) is disabled (`disabled_by: config_entry`). Nine Protect cameras (no Frigate) are the whole perimeter.
4. Master Bath sensor (`0xa4c1382395767723`, ZG-204ZX) has been flapping continuously for ~6 days; a G5 re-run cannot pass while it does.
5. HA Core restarted today 12:19:21 (stop 12:19:02) and Z2M restarted 12:17:04; a Repairs issue `bermuda scanner_without_area` appeared at 12:26 CST. Someone was working on the box minutes before this audit; boot-time `unavailable` rows are in the recorder at 12:17-12:20 and were excluded from the findings.

## 1. Gates

### 1a. G2 (done above)

Source: recorder `update.universal_room_automation_update` state `off`, attributes `installed_version v5.108.62`, `latest_version v5.108.62`, `auto_update false`.

### 1b. G3 room entries

All 22 URA config entries are `disabled_by: user` (Counter of `core.config_entries`: `universal_room_automation, user = 22`). Entry types: `integration` (Home), `zone_manager`, `coordinator_manager`, 19 `room` (18 real rooms + `House`). Every entity id in every list/scalar of each room entry's merged config was resolved in `core.entity_registry` (entity_category, platform, name regex). Result: 147 ids, 2 flagged (both on `House`, platform `universal_room_automation`, section 3). Per-room device lists (counts): Chinenye (auto_switches 4, covers 2, lights 1), Down Guest Bedroom (1, 0, 1), Down Guest hallway (2 incl. `switch.all_house_guest_bed_hallway`, motion 1), Formal Dining (1), Game room (2, covers 2, lights 1, motion 1, occ 1), Grandma (2, 2, 1), Gym (4, 5, 1), Kelechi (1, 3, 1), Kitchen (1, lights 2), Laundry (1, lights 1), Living Room (2, covers 4), Master Bathroom (auto_switches 8, covers 1, occ 2), Master Bedroom (2, 2, 1), Media Room (lights 1), Receiving Room (occ only), Study (2, 2), Study Hallway (1 + Ecobee motion), Up Guest (1, 3, 1).

Observations (not gate failures):
- Down Guest hallway and Study Hallway have `motion_sensors` = the Ecobee `*_motion` only; their Ecobee `*_occupancy` sensors are not in the effective lists (options modified 2026-10-18, as in the 11-28 audit). Game room keeps `binary_sensor.game_room_ecobee_upstairs_motion` as motion and the mmWave as occupancy.
- `cover.all_house_primary_bath` (Master Bathroom) and `cover.all_house_chinenye_2` (Chinenye) are `unavailable` (Overkiz, section 4), so those rooms' blind actions would no-op.
- Spare-sensor rooms with lights but no URA entry: Morning room (2 dimmer lights, MorningRM spare sensor), Scullery Kitchen (1 dimmer, Scullery spare), Formal Living Room (1 dimmer + 1 switch), Mudroom, Powder room, Garage, Balcony, etc. (section 3).

### 1c. G4 live values (recorder last value, cross-checked with `/config/zigbee2mqtt/state.json`; agree for all 17)

| unit | room | motion | static | fading | dist | anti-int | G4 |
|---|---|---|---|---|---|---|---|
| 0xa4c138422c672df2 | Down Guest Bedroom | 6 | 6 | 120 | 3.5 | on | PASS |
| 0xa4c138500115ac92 | Up Guest Bedroom | 5 | 6 | 120 | 4 | on | PASS |
| 0xa4c1386323f3a289 | Kelechi room | 5 | 6 | 120 | 4 | **off** | FAIL |
| 0xa4c138a55ceaf91b | Chinenye | 5 | 6 | 120 | 4 | **off** | FAIL |
| 0xa4c138e339839ae6 | Grandma | 5 | 6 | 120 | 4 | **off** | FAIL |
| ..._fdining | Formal Dining | 5 | 6 | 120 | 4 | on | PASS |
| ..._gameroom | Game room | 5 | 6 | 120 | 4 | on | PASS |
| ..._gym | Gym | 5 | 6 | 120 | 4 | on | PASS |
| ..._kitchen | Kitchen | 5 | 6 | 120 | 4 | on | PASS |
| ..._laundry | Laundry | 5 | 6 | 120 | 4 | on | PASS |
| ..._livingroom | Living Room | 6 | 6 | 120 | 5 (exempt) | **off** | FAIL |
| ..._masterbath | Master Bath | 5 | 5 | 120 | 3 | on | PASS |
| ..._masterbathshower | Master Bath shower | 5 | 6 | 120 | 4 | on | PASS |
| ..._masterbedroom | Master Bedroom | 6 | 6 | 120 | 5 (exempt) | on | PASS |
| ..._mediaroom | Media Room | 5 | 6 | 120 | 4 | on | PASS |
| ..._receivingroom | Receiving Room | 5 | 6 | 120 | 4 | on | PASS |
| ..._study | Study | 5 | 6 | 120 | 4 | on | PASS |

Z2M `state.json` OFF set: `0xa4c1382084a9ee53` (Living Room), `0xa4c138a55ceaf91b` (Chinenye), `0xa4c138e339839ae6` (Grandma), `0xa4c1386323f3a289` (Kelechi); everything else ON.

Timing of the three new OFFs: the recorder's first (and only pre-restart) row for those entities is `off` at 12-16 06:02:13 (Kelechi), 12-16 06:02:51 (Chinenye), 12-16 16:36:00 (Grandma); the 12-07 audit recorded all 16 non-Living-Room units ON, so these are ON->OFF flips on 12-16. Living Room has been OFF since 12-01 11:41:44 (12-07 audit). Actor unknown: the Z2M log directory rotated, the current files only cover 12-18 22:59 onward and contain no anti-interference value change. No number entity changed value in the recorder window (number-change scan returned nothing). Unbound spares: recievingRM and MorningRM static 8, fading 60, dist 5; Scullery now fading 120 (was 26322), motion 10, static 10, dist 5 (informational).

Both Z2M and HA show the 12:17-12:20 restart: the `unavailable` rows at 12:17:01/12:19:37 are that restart, not a value change.

### 1d. G5 re-trigger metric, 7 full local days 2026-12-12 .. 2026-12-18 (CST)

Method as the 11-28 and 12-07 audits: per presence `binary_sensor.<unit>_presence`, carry-in state before the window plus all on/off rows, unknown/unavailable ignored, repeats collapsed; re-trigger = an `off` shorter than 30 s between two `on`s, counted on the day the `off` started; flap = a transition < 5 s after the previous one; longest on = longest continuous `on` stretch. Fleet = the 17 URA-bound units.

| unit | rt/day (mean) | daily rt 12-12..12-18 | baseline rt/day | 50% line | transitions/day | flaps<5s/day | longest on (h) |
|---|---|---|---|---|---|---|---|
| Down Guest Bedroom | 2.29 | 3,0,5,0,0,0,8 | 2.9 | 1.45 | 30.3 | 1.29 | 1.1 |
| Up Guest Bedroom | 0.71 | 1,0,0,0,1,3,0 | 0.9 | 0.45 | 25.4 | 0.29 | 1.5 |
| Kelechi | 1.86 | 2,0,0,7,4,0,0 | 0.0 | 0 | 44.7 | 0.29 | 1.5 |
| Chinenye | 2.86 | 6,5,1,3,3,0,2 | 2.6 | 1.3 | 74.0 | 0.43 | 0.5 |
| Grandma | **9.43** | 6,3,22,4,9,13,9 | 6.7 | 3.35 | 119.9 | 3.29 | 4.4 |
| Formal Dining | 1.71 | 1,0,0,0,1,3,7 | 2.4 | 1.2 | 48.0 | 0.29 | 0.8 |
| Game room | **3.00** | 0,3,0,4,14,0,0 | 3.9 | 1.95 | 41.1 | 0.43 | 2.0 |
| Gym | 3.43 | 6,5,3,1,7,2,0 | 2.1 | 1.05 | 43.1 | 1.57 | 1.8 |
| Kitchen | 3.43 | 4,2,2,2,3,6,5 | 3.0 | 1.5 | 73.7 | 1.29 | 1.3 |
| Laundry | 0.29 | 1,0,0,0,1,0,0 | 0.1 | 0.05 | 21.4 | 0.00 | 0.2 |
| Living Room (anti-int OFF) | 5.14 | 4,2,2,4,8,9,7 | 3.4 | 1.7 | 81.4 | 1.14 | 1.6 |
| **Master Bath** | **24.71** | 8,12,35,32,23,31,32 | 32.6 (burst, not usable) | n/a | 328.7 | 6.29 | 0.6 |
| Master Bath shower | 0.71 | 0,0,1,2,1,0,1 | 0.4 | 0.2 | 32.9 | 0.14 | 0.8 |
| Master Bedroom | 1.43 | 5,0,3,0,0,2,0 | 7.4 | 3.7 | 22.0 | 0.57 | 0.1 |
| Media Room | 1.00 | 1,6,0,0,0,0,0 | 0.0 | 0 | 9.0 | 0.00 | 0.4 |
| Receiving Room | 1.57 | 0,0,1,0,0,7,3 | 0.0 | 0 | 37.1 | 0.43 | 2.6 |
| Study | 0.86 | 1,0,1,1,0,2,1 | 0.1 | 0.05 | 29.6 | 0.29 | 6.5 |
| spare recievingRM | 2.86 | 0,2,0,0,2,10,6 | | | 42.6 | 0.86 | 18.2 |
| spare MorningRM | 4.29 | 7,1,0,4,3,7,8 | | | 63.4 | 1.00 | 7.6 |
| spare Scullery | 30.14 | 8,51,60,27,26,11,28 | | | 66.3 | 17.0 | 8.0 |

| fleet measure (17 units) | baseline week 11-30..12-06 | now 12-12..12-18 | line | result |
|---|---|---|---|---|
| median of unit weekly-mean rt/day | 2.4 | **1.86** (77% of baseline) | <= ~1.2 | **FAIL** |
| daily fleet median rt | 1,2,2,1,1,0,0 | 2,0,1,1,1,2,1 | | similar |
| max sub-5 s flaps/unit/day | 7.29 (Master Bath) | 6.29 (Master Bath) | <= 20 | PASS |
| max longest continuous on | 3.9 h | 6.5 h (Study) | <= 12 h | PASS |
| units at or under their own 50% line | | 1 of 16 (Master Bedroom 1.43 vs 3.7) | | |

Reading: 15 of the 16 usable units are above their own 50% line. The gate is defined as "<= 50% of the baseline week", but the baseline week was measured after G4 tuning (anti-int ON), so no further tuning step sits between baseline and re-run and the clause asks for a halving that nothing has been done to produce. This is a gate-design observation, not proof of sensor noise. Household occupancy during 12-12..12-18 is unknown (no ground truth), and re-trigger counts rise with use (the 11-28 audit's own finding). Falsifier for "this is real sensor re-trigger": per-unit rt values would track occupancy; Kelechi/Receiving/Media (baseline ~0, rooms with almost no use) jumped on single days (Kelechi 7, Receiving 7, Media 6), which looks like activity bursts, not steady noise.

**Master Bath burst: recurred, and it is not a burst this time but continuous.** Hourly transition counts for `binary_sensor.mmwave_lux_temp_humidity_zigbee_masterbath_presence`: 12-12 sporadic (0-14/h), then from 12-13 14:00 every hour of every day has 8-35 transitions through 12-19 12:xx (e.g. 12-18 per hour: 25,21,12,20,21,18,16,15,13,24,26,18,24,20,22,23,21,20,22,17,17,22,18,20). Longest `on` only 0.6 h, so it is flapping, not stuck on. Z2M state: battery 80, linkquality 148 (state.json `0xa4c1382395767723`), anti-int ON, distance 3. Cause unknown. Master Bath shower unit next to it behaves normally (0.71 rt/day). The room's light actuators (8 Shelly 1PM Mini channels in the room entry) would be driven by this flapping if URA were on.

**Scullery spare:** 30.1 rt/day, 17.0 sub-5 s flaps/day; bound to no room (confirmed: not in any URA entry).

## 2. Presence and identity

Sources: `core.config_entries`, `core.entity_registry`, `.storage/person`, `.storage/bluetooth.remote_scanners`, recorder.

### 2a. Private BLE (IRK) and Bermuda

| config entry (`private_ble_device`) | created (CST) | tracker entity | latest state (12-19) | current source scanner / attrs |
|---|---|---|---|---|
| Omonele (`50:C8:75:D8:E8:D6`) | 11:51 | `device_tracker.master_closet_omonele` | home 12:30:09 | `source_type bluetooth_le`, source `AC:EB:E6:EA:81:8A` |
| Chienye (`64:D2:AA:CD:7B:00`) | 11:52 | `device_tracker.master_closet_chienye` | home 12:28:36 | source `98:A3:16:73:23:66` |
| Grandma Joe (`71:1D:D2:02:AA:81`) | 11:53 | `device_tracker.master_closet_grandma_joe` | home 12:31:07 | source `98:A3:16:6D:5B:CA` |
| Kelechi (`60:46:F5:4E:A7:E3`) | 12:14 | `device_tracker.master_closet_kelechi` | **not_home 12:16** (was home 12:14, unavailable 12:15) | no current address; `sensor.private_ble_device_47a53e_power` unavailable |

(Entry titles are the MAC of the enrolling device; the IRK itself was not read or printed. All four entries have `source: user`.) The tracker ids carry a `master_closet_` prefix because the device area was Master Closet when created. History is 40 minutes old at most (rows: Omonele 48, Chienye 11, Grandma 32, Kelechi 7), so there is no day-scale comparison possible yet.

Bermuda: `bermuda` entry "Bermuda BLE Trilateration" (created 2026-09-06 23:16 UTC, `options {}`), custom component present at `/config/custom_components/bermuda`. 496 entities. Four trackers: `device_tracker.omonele_bermuda_tracker` home, scanner `Shelly 1PM mini g4 Main Kitchen`, area Kitchen (12:30:35); `grandma_joe_bermuda_tracker` home, `Shelly dimmer mini g4 Grandma can lights`, Grandma Room; `chienye_bermuda_tracker` home but scanner/area `null` (12:24:53); `kelechi_bermuda_tracker` not_home, no scanner. Global sensors 12:25-12:31: proxy count 58 total / 58 active, 210 devices total / 155 visible. Repairs issue `bermuda / scanner_without_area` created 12:26:49 CST today. Not touched: Bermuda diagnostics.

BLE scanners: 57 Shelly Gen4 devices registered as `bluetooth` remote scanners (`bluetooth.remote_scanners` has 57 entries + local adapter) + the local Intel USB adapter `A8:59:5F:51:BA:C0` (config entry "Intel Corporate 0029", no area). **No ESPHome devices or ESPHome bluetooth proxies** (no `esphome` config entries). Shelly BLE scanner areas by device-title match (resolved ones): Kitchen 3, Living Room 2, Powder room 2, Upstairs Landing 2, Laundry 2, Game room 2, Formal Living Room 2, Downstairs Guest Bathroom 2, Up Guest Bedroom 2, Morning room 2; 1 each in Balcony, Mudroom, Patio, Master Closet, Formal Dining, Master Bedroom, Down Guest hallway, Upstairs nook, Front Hall way, Gym Hallway, Garage, Kelechi Bathroom, Master Bathroom, Wine Room, Down Guest closet, Gym, Grandma Room, Scullery Kitchen, Chinenye Room, Japanese Toilet; 16 did not match a device name by title so their area is unverified. `ibeacon` integration also present with 4 unavailable beacon trackers (`device_tracker.sad16eadf2fc92284c_18dd` etc.).

### 2b. Persons and trackers

`.storage/person` (mtime 2026-10-04 18:27): one person only.

| person | name | device_trackers listed | note |
|---|---|---|---|
| `person.omonele` | "Omonele " | `phalanxiphone15promax`, `madroneair`, `okosisipadmini6_481`, `m4_desktop`, `m1_air`, `omonele_android` | Private BLE tracker NOT listed; 5 of 6 are Madrone-owner devices |

Runtime: `person.omonele` attributes show `source: device_tracker.omonele_android`, in `zone.home`, accuracy 100 m (coordinates omitted). URA `🏠 Home` entry has `tracked_persons: ['Omonele']`. No person for Chinenye, Kelechi, Grandma Joe even though they have IRK trackers.

Mobile app trackers (all `mobile_app`, `source_type gps`): `omonele_android` **home** (12:29:25); `phalanxiphone15promax` (registered today 11:51 CST, `unknown`, battery 1%), `madroneair` (unknown), `okosisipadmini6_481` (unknown), `m4_desktop` (unknown), `m1_air` (unknown).

Person state history (recorder, 12-09 11:25 first row; 9 transitions, identical to `device_tracker.omonele_android`): home 12-09 11:25; not_home 12-09 16:14; home 12-09 16:52; not_home 12-17 21:05; home 12-17 21:09; not_home 12-18 00:53; home 12-18 00:57; not_home 12-18 23:26; home 12-18 23:39. Tracker freshness: last row 12-19 12:29:25, 964 rows over 10 days (roughly every 15 min). Two of the not_home episodes are 4 minutes long, which looks like GPS flap, not trips (unverified).

G11 as written ("`person.omonele` home <=> house state not away over a day"): not testable, URA off, no house state exists. The only house-state file `.storage/universal_room_automation.house_state` is from 10-10 03:25. Prerequisite gap if G11 means IRK-based presence: the Private BLE tracker is not attached to the person.

## 3. Inventory per HA area and URA entries

### 3a. URA entries (all `disabled_by: user`, modified 2026-10-10 unless noted)

| URA entry | HA area id -> area name | zone (from entry) |
|---|---|---|
| Chinenye Room | `chienye_room` -> Chinenye Room | Upstairs Zone |
| Down Guest Bedroom | `bedroom` -> Down Guest Bedroom | Back hallway |
| Down Guest bedroom hallway (mod 10-18) | `down_guest_bedroom_hallway` -> same | Back hallway |
| Formal Dining | `formal_dining` -> Formal Dining | Master Suite |
| Game room (mod 10-18) | `game_room` -> Game room | Upstairs Zone |
| Grandma Room | `grandma_room` -> Grandma Room | Upstairs Zone |
| Gym | `gym` -> Gym | **none** |
| House | `house` -> House (pseudo-room: anyone_home + climate_delta) | none |
| Kelechi room | `kelechi_room` -> Kelechi room | Upstairs Zone |
| Kitchen | `kitchen` -> Kitchen | Back hallway |
| Laundry | `laundry` -> Laundry | Back hallway |
| Living Room | `living_room` -> Living Room | Entertainment Zone |
| Master Bathroom | `master_bathroom` -> Master Bathroom | Master Suite |
| Master Bedroom | `master_bedroom` -> Master Bedroom | Master Suite |
| Media Room | `media_room` -> Media Room | Upstairs Zone |
| Receiving Room | `receiving_room` -> Receiving Room | Entertainment Zone |
| Study | `study` -> Study | Master Suite |
| Study Hallway (mod 10-18) | `study_hallway` -> Study Hallway | Master Suite |
| Up Guest Bedroom | `up_guest_bedroom` -> Up Guest Bedroom | Upstairs Zone |
| 🏠 Home / URA: Zone Manager / URA: Coordinator Manager | n/a | Home: `domain_coordinators_enabled False`, weather `the NWS weather entity (registry lookup)`, electricity_rate 0.15; CM: every coordinator `*_enabled False`, `coordinators_added []` |

Zones: Back hallway = Down Guest Bedroom, Down Guest hallway, Kitchen, Laundry. Upstairs Zone = Chinenye, Game room, Grandma, Kelechi, Media Room, Up Guest. Master Suite = Formal Dining, Master Bathroom, Master Bedroom, Study, Study Hallway. Entertainment Zone = Living Room, Receiving Room. Gym and House have no zone. HA floors: Second Floor, First Floor, Outside.

### 3b. Entities per HA area (enabled entities, latest recorder state 12-19 12:32)

Totals: 7913 registry entities, 2494 enabled. Real counts by domain (enabled): light 24, switch 329, cover 35, climate 3, camera 9, media_player 54, weather 2, lock 0, fan 0, siren 0, alarm_control_panel 0 enabled (1 disabled), script 8.

Switch "real load" test used: Shelly switch whose own power sensor ever read > 5 W in long-term stats max (recorder/statistics since 09-06). Shelly output switches with max 0.0 W are listed as "no load seen". Plain count of Shelly relay/channel switches enabled: 42 1PM Mini (`switch.shelly1pmminig4_*`) + 34 2PM channels (`switch.shelly2pmg4_*_output_0/1`).

| HA area | lights | real-load switches (Shelly 1PM Mini) | covers (Overkiz) | climate | media players (non-MA) | URA room? |
|---|---|---|---|---|---|---|
| Balcony | 0 | 1 (`...a085e3be5068`, max 89.6 W) | 2 | 0 | 0 | no |
| Chinenye Room | 1 dimmer | 0 | 2 (`_2` unavailable) | 0 | 2 | yes |
| Down Guest Bedroom | 1 | 0 | 0 | 0 | 0 | yes |
| Down Guest bedroom closet | 0 | 1 (10.5 W) | 1 | 0 | 0 | no |
| Down Guest bedroom hallway | 0 | 1 (22.1 W) | 0 | Ecobee `climate.master_closet_ecobee_downstairs` | 0 | yes |
| Downstairs Guest Bathroom | 0 | 1 (9.4 W, currently on) | 0 | 0 | 0 | no |
| Formal Dining | 0 | 1 (68.3 W) | 0 | 0 | 0 | yes |
| Formal Living Room | 1 | 1 (377.3 W) | 0 | 0 | 0 | no |
| Front Hall way | 0 | 1 (45.5 W) | 0 | 0 | 0 | no |
| Game room | 1 | 1 (22.5 W) | 2 | Ecobee `climate.game_room_ecobee_upstairs` | 2 | yes |
| Garage | 0 | 2 (31.8, 22.2 W) | 0 | 0 | 0 | no |
| Grandma Room | 1 | 0 | 2 | 0 | 0 | yes |
| Gym | 1 | 0 | 5 | 0 | 2 | yes |
| Gym Hallway | 0 | 2 (11.0 W + overkiz) | 1 | 0 | 0 | no |
| Japanese Toilet | 0 | 1 (11.1 W) | 0 | 0 | 0 | no |
| Kelechi Bathroom | 0 | 1 (19.3 W) | 0 | 0 | 0 | no |
| Kelechi room | 1 | 0 | 3 | 0 | 2 | yes |
| Kitchen | 2 | 1 (46.7 W) | 0 | 0 | 0 | yes |
| Laundry | 1 | 1 (19.7 W) | 0 | 0 | 0 | yes |
| Living Room | 0 | 2 (68.7, 111.2 W) | 4 | 0 | 2 (all unavailable) | yes |
| Master Bath Toilet 1 | 0 | 2 (9.2, 18.9 W) | 0 | 0 | 0 | no |
| Master Bathroom | 0 | 8 (11-24 W each) | 1 (unavailable) | 0 | 0 | yes |
| Master Bedroom | 1 (on now) | 2 (0.0 W on `...055a8`; 54.4 W on `...07d64`) | 2 | 0 | 2 | yes |
| Master Closet | 4 (UniFi AP LEDs, not room lights) | 1 (22.8 W) | 0 | 0 | 0 | no |
| Media Room | 1 | 0 | 0 | 0 | 2 | yes |
| Morning room | 2 | 0 | 2 | 0 | 0 | no |
| Mudroom | 0 | 1 (44.2 W) | 0 | 0 | 0 | no |
| Patio | 0 | 1 (30.6 W) | 0 | 0 | 2 | no |
| Powder room | 0 | 2 (18.5, 20.4 W) | 0 | 0 | 0 | no |
| Receiving Room | 0 | 0 | 0 | 0 | 0 | yes |
| Scullery Kitchen | 1 | 0 | 0 | 0 | 0 | no |
| Study | 0 | 0 | 2 | 0 | 0 | yes |
| Study Hallway | 0 | 1 (overkiz `switch.all_house_study_hallway`) | 0 | Ecobee `climate.study_hallway_ecobee_master_suite` | 0 | yes |
| Up Guest Bedroom | 1 | 0 | 3 | 0 | 0 | yes |
| Upstairs Landing | 0 | 2 (33.3 W; 0.0 W on `...08054`) | 0 | 0 | 0 | no |
| Upstairs nook | 0 | 1 (22.5 W) | 0 | 0 | 0 | no |
| Wine Room | 0 | 1 (11.0 W) | 0 | 0 | 0 | no |
| (no area) | 4 Shelly dimmers (`...e93640`, `...e9c774`, `...e8f60a78f73c`, `...e8f60a7a042c`) | 4 1PM Mini (`...bf44` 11.1 W, `...d885acf0a75c` 22.4 W, two at 0.0 W) | 0 | 0 | 13 | n/a |
| All House | 0 | 0 | 3 | 0 | 0 | n/a |

Gaps for dashboard/room config: all 34 Shelly 2PM output channels (17 devices, including those the Chinenye, Down Guest Bedroom, Gym, Grandma, Kelechi, Game room, Study, Up Guest URA entries drive) have NO area in the registry (entity/device `area_id` None), and 4 Shelly dimmers have no area. Per-channel max power is 0.0 W on several 2PM channels (`..._output_1` on 1020bafd2358, 1020baff8b30, 98a3166e8730, 98a316732364, 98a31674243c, e4b0636ea824 second channel; `ccba97df87fc_output_0`; `ccba97e086b0_output_0`; `ccba97e0d70c_output_0`), meaning no load has ever been seen; verify before treating those as controllable loads. Full list is derivable from the recorder; not enumerated further here.

### 3c. Sensors, climate and everything else by area

| HA area | presence/motion (enabled `occupancy`/`motion` binary_sensor) | temperature sensors |
|---|---|---|
| each URA room above | the ZG-204ZX `*_presence` radar (section 1b) | same unit's temperature |
| Down Guest hallway, Game room, Study Hallway | + Ecobee `*_motion` and `*_occupancy` (HomeKit) | Ecobee `*_current_temperature` (73.58, 74.66, 74.84 F) |
| Morning room, Scullery Kitchen, Formal Living Room | spare ZG-204ZX (MorningRM, Scullery, recievingRM) | yes, unbound spares |
| Master Bathroom | 2 radars (bath + shower) | 2 |

Ecobee: three thermostats via HomeKit Controller (`homekit_controller` entries "Downstairs", "Upstairs", "master"), mode `heat` on 12-19. The Ecobee cloud entry `ecobee` ("ecobee") exists but has zero enabled entities (platform `ecobee` none), and no Ecobee remote-sensor entities exist beyond the thermostat's own temperature, humidity, motion and occupancy (listed above). Outside `select.*_current_mode`: Game room `home`; Down Guest and Study Hallway `unknown`.

Energy/power: Shelly only: 96 power sensors, 172 energy sensors (`shelly`); one MQTT energy meter (`binary_sensor.evipower_dfk9_connectivity` and mqtt power/energy/voltage/current: an EVIPOWER DFK9 device); JLR car energy/voltage (car offline). No whole-house meter, solar or battery integration, no Envoy/Emporia.

Weather: `the NWS weather entity (registry lookup)` (NWS, Outside area, `sunny`), `weather.forecast_home` (Met, `partlycloudy`), NWS Alerts integration, `sun`, `sun2`, `holiday` (US-TX), Ambient Weather (`ambient_network` "Spa").

Media: WiiM x5 (Chinenye, Gym, Gameroom, Kelechi, Patio), Sonos, Denon Home Theater, HEOS, Cast, DLNA, Music Assistant, Android TV Remote (Living Room TV `unavailable`), LLM Vision, Home Assistant Connect ZBT-2 (Zigbee/Z2M coordinator), HomeKit bridge.

## 4. Health

Source: recorder latest state per enabled entity, `core.config_entries`, `repairs.issue_registry`, `.HA_VERSION`, `recorder_runs`.

- HA version `2026.12.2` (`/config/.HA_VERSION`); Core last (re)started 2026-12-19 12:19:21 CST (`recorder_runs`; stop event 12:19:02); previous run 11-28 22:11:36 -> 12-19 12:19:07. Z2M 2.14.4 restarted 12-19 12:17:04. Host uptime 32 d 16 h (`uptime`).
- Enabled entities 2494: **219 unavailable**, 234 unknown, 0 with no state row. Unavailable by integration: jlr_incontrol 64 (Omosexier Range car, repair `jlr_incontrol incontrol_retired` plus `config_entry_reauth_jlr_incontrol`), music_assistant 57 (mostly player aliases of off devices), sonos 19 (Main Bedroom player), unifi 19, unifiprotect 18 (9x `*_speaking_detected`, 9x `*_infrared_custom_lux_trigger` and one `front_doorbell_baby_cry_detected`; the cameras themselves are `recording`), mobile_app 16 (M1 Air), overkiz 8 (`cover.all_house_primary_bath`, `cover.all_house_chinenye_2` and their battery/button entities), ibeacon 8, cast 5, androidtv_remote 2, private_ble_device 2 (Kelechi), dlna_dmr 1. Boot-transient caveat: the 12:19 restart may still be settling for a few of these.
- Integrations with a problem (from Repairs; true load state of config entries is not readable without an HA API token, so "not loaded" cannot be listed): `overkiz` reauth required (`config_entry_reauth_overkiz_...`, since 2026-10-11 07:42 UTC; only two Overkiz covers are affected, others work, so it is partial), `jlr_incontrol` reauth (since 12-07) plus `incontrol_retired` (12-19 12:19), `illuminance obsolete` (12-19 12:19, custom component `/config/custom_components/illuminance`), `bermuda scanner_without_area` (12:26:49), three `hassio` issues (09-06, 09-06, 11-29), not individually identified.
- Battery < 30%: none of the Zigbee fleet (Z2M `state.json`: 90/80/75/50 only; MorningRM spare now 50, was 30 on 11-28). Overkiz blinds: `sensor.all_house_gameroom_slider_battery_level` 19, `sensor.all_house_primary_bath_battery_level_2` 19, `sensor.all_house_study_1_battery_level` 21. Overkiz sensors showing `unknown` or `unavailable` (not counted): `all_house_chinenye_2`, `primary_bath`, `guest_bed_hallway`, `gym_2`, `gym_foyer`, `gym_plug`, `study_hallway`. `PhalanxiPhone15ProMax` battery_level attribute 1 (new device, not a fleet concern). HA does not list battery_level < 30 for any other enabled battery sensor (67 battery sensors scanned).
- Z2M availability: `/config/zigbee2mqtt/configuration.yaml` now has `availability: enabled: true` (line 95-96). Effective: after the 12:17:04 start, Z2M published `{"state":"online"}` on `<name>/availability` for all 23 devices (20 sensors + 3 Aeotec routers; 23 availability lines in the log). No `offline` payload in the 12-18 22:59 -> 12-19 12:30 log. HA entities went `unavailable` at 12:17:01 and returned 12:17:06 (bridge restart), so the bridge-level availability is wired; a per-device offline event has not been exercised in this window (untested).
- Zigbee: Master Bath unit is the only misbehaving sensor (section 1d).
- Config entries: 220 total; 22 disabled by user are all URA, plus `homekit_controller` "HASS Bridge" disabled.

## 5. Security-relevant

| class | what exists on Wigton | evidence |
|---|---|---|
| Locks | none | `lock.*` count 0 in the entity registry (enabled and disabled) |
| Garage doors | none as cover; Garage has 2 Shelly 1PM Mini switches (22-32 W loads) | cover list has no garage entity |
| Door/window contacts | none in the house; the only `door`/`window` binary_sensors are the JLR car (`binary_sensor.garage_omosexier_range_*`, all unavailable) | binary_sensor device-class count: door 6, window 5, all JLR |
| Alarm panel | `alarm_control_panel.wigton_udmp_alarm_manager_2` exists but is `disabled_by: config_entry` | entity registry |
| Cameras | 9 UniFi Protect cameras (Wigton UDMP, host `6c63f8ee2ab5...direct`): Front Doorbell, Back Gym, Backyard Camera, Balcony Driveway, Left Side Camera, Outdoor Kitchen, Right Front, Right Side, Upstairs Balcony, all `recording`. No Frigate, no indoor cameras. | `camera.*` entities, `unifiprotect` entry, no `frigate` entry |
| Detection | per camera `person_detected`, `vehicle_detected`, `animal_detected`, `cry_detected`, `speaking_detected` (9 each), `is_dark` (9); doorbell: `event.front_doorbell_doorbell/nfc/fingerprint/package/vehicle`, `binary_sensor.front_doorbell_doorbell_doorbell`. The `*_co_alarm_detected` entities (9) are Protect audio-class detections, not CO sensors. | registry |
| Sirens, smoke/CO/leak detectors | none (no `siren.*`, no leak/smoke entities) | registry |
| Speakers | Protect `media_player.front_doorbell_speaker`, `media_player.outdoor_kitchen_speaker` (both `idle`) | recorder |

URA domain coordinators are all disabled on Wigton (Coordinator Manager flags above), so none of this is wired to a policy today.

## Recommended before light-up (not actions taken)

1. Set anti-interference ON for Kelechi, Chinenye, Grandma, Living Room (via Z2M) or record that OFF is intentional; Living Room has been OFF since 12-01.
2. Investigate the Master Bath unit (continuous flapping since 12-13 ~14:00); exclude it from the Master Bathroom entry, or replace/reposition, before enabling that room. Decide whether G5's "50% of baseline" is what the operator wants given the baseline was taken post-tuning.
3. Link the Private BLE tracker to `person.omonele` and drop the five Madrone-owner devices from it; create persons for Chinenye, Kelechi, Grandma Joe if per-person logic is wanted (IRK trackers already exist). G11 needs that before it can be tested.
4. Assign areas to the 17 Shelly 2PM devices (34 channels) and the 4 unassigned dimmers; add Gym and House to a zone or decide they stay unzoned.
5. Blinds: re-auth Overkiz (affects Master Bathroom and Chinenye covers, both inside URA room entries), 3 blinds at < 30% battery.

## Not verified

- G1 (stall vector, `/tmp/hawatch.log` on Wigton) was not in scope and was not checked.
- Config-entry runtime state (`loaded`/`setup_error`) is not in `.storage`; I had no HA token (`ha core info` unauthorized, no `/config/home-assistant.log`, no docker access). The "integrations with errors" list is inferred from Repairs and entity availability, so a failed-to-load entry with no entities would be missing.
- Who flipped anti-interference OFF on 12-16 (and Living Room on 12-01) and why Master Bath is flapping: no Z2M history before 12-18 22:59.
- Household occupancy during 12-12..12-18 (G5 has no ground truth); whether the 12:17 Z2M and 12:19 HA restarts were deliberate.
- Per-device Z2M offline detection (only bridge-level restart observed).
- Area of 16 Shelly BLE scanners (title-to-device name match failed); full per-entity area/load list for the 2PM channels (no area assigned).
- "Real load" is a heuristic (long-term stats max power > 5 W), not wiring knowledge.
- Whether the 4 min not_home episodes on `person.omonele` (12-17 21:05, 12-18 00:53) are GPS flaps or real.
- Bermuda tracker quality (`chienye_bermuda_tracker` has no scanner/area) and the Bermuda area mapping; no diagnostics were pulled by design.
- ZG-204ZX class (presence radar, filed `presence_sensors` per `SENSOR_FLEET_CLASSES.md`): the Wigton units appear under `occupancy_sensors` in the room entries (as in the 11-28 audit); not re-litigated here.
