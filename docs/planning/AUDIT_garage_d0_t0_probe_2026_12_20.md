# AUDIT: Garage D0 + Decision-training T0 measurement probe (Madrone)

Run 2026-12-20 12:32-12:50 CST by `ura-prober` (read-only). Plans: `PLANNING_garage_arrive_depart.md` §5 D0 + operator
amendment 2026-12-20; `PLANNING_decision_training_mode.md` §5 T0 + operator amendment. Nothing was written to HA; the
recorder was opened `mode=ro`; no Bermuda diagnostics; entities resolved through `/config/.storage/core.entity_registry`
and the device registry, never from strings. Presence/identity docs: `PRESENCE_ARCHITECTURE_STATE_OF_PLAY.md` (1268
lines) and `SENSOR_FLEET_CLASSES.md` were NOT read completely by this probe (only the two plans and the prior audit
`AUDIT_arrival_to_garage_open_gap.md`); every claim below comes from live data, not from those docs.

## 0. Answer first

1. **The 30-day recorder window does not exist.** `/config/configuration.yaml:13` is `recorder: purge_keep_days: 7`. The
   oldest garage-cover row is 2026-12-13 04:12 CST (`states_meta` min for the cover, SQL `select min(last_updated_ts)`),
   so every recorder number below is **7.35 days (12-13 04:12 to 12-20 12:32)**. The three `/backup` tars of 12-18/19/20
   hold the same 7 days; nothing older than 12-13 survives. 30-day figures exist only from the URA DB (sweep closes,
   exterior car tracks since 11-18). Every rate below is therefore small-N; the 24 arrivals are all the data there is.
2. **Verdicts** (detail in §9): T0 label source = **GO for Garage A, NO-GO for Garage B as a label source**. D1/D2 =
   **Garage A NO-GO until it has a healthy occupancy input, Garage B conditional GO (motion-only timer)**. D3/D4 = no silent
   park; the measured curve in §6 goes to the operator. Camera vehicle revival trigger = **not met (0 %)**, stays parked.
3. **Three plan claims are refuted by live data:** (a) iCloud3 is installed and live (plan Q4 says "not installed"); (b) the
   iPad-blip class is NOT zero: `person.oji_udezue` took 16 arrival blips (a `not_home -> home` reverted within 10 s) in
   7.35 days, all with `source = device_tracker.okosisipadmini6_2`; (c) HA does keep the context for URA cover commands
   (the cover state row carries the same context id as the `call_service` event), so attribution by context is measurable.
4. **Lead time is short.** The signals that cover most arrivals fire a median 10-20 s before the door opens. Minutes of
   lead exist only from distance-crossing signals at 1000-1500 m, and those fire on about half of arrivals.

## 1. Method and the label rule

- **Doors.** Garage A = `cover.konnected_f0f5bd523b00_garage_door` (esphome, GDO blaQ 523b00). Garage B =
  `cover.ratgdov25i_dbfe2a_door` (esphome, ratgdo 2.5i). Both `device_class garage` per registry. Door "open event" = a
  transition into `opening` (or `open` from `closed`) from a settled `closed`. 3 transitions excluded as not opens:
  12-17 11:59:26 (`closing -> opening` reversal), 12-17 12:10:55 (`closing -> open` plus `open -> closed` jump glitch),
  12-20 04:43:45 (`closing -> opening`, an obstruction reversal, see §4).
- **Who opened** from the cover state's `context_id` joined to `call_service` events (event_type_id 16) and to
  `automation.*` state rows with the same context; the Zigbee 4-button remote is identified by the parent context
  being `event.4button_moes_zigbee_garageopen_close_action`. No matching HA context = the door moved on its own side
  (physical remote, keypad or wall button).
- **Arrival label without the scored signal (D0 rule).** Residents are Oji, Ezinne, Jaya, Ziri. Signal families:
  PHONE (HA-app GPS tracker + iCloud3), BLE (Bermuda + private_ble IRK), CAR (Mazda telematics tracker),
  CAMERA (exterior car tracks). An arrival (resident, open) pair is labelled for family g only if a **different** family
  shows an away-to-home edge for that resident in [-120, +30] s of the manual open (`D0_ARRIVAL_WINDOW_S`). So BLE is
  scored on phone-labelled pairs, phone on BLE-labelled pairs, camera and the fused `person.*` never label anything.
  The fused `person.*` edge is excluded from labels and reported as a consumer, not a scored input.
  Residual circularity: every label family is itself a "home edge" source, so arrivals nobody sees (no edge in window)
  are invisible to the denominators; those are counted separately in §7.
- **Non-arrivals.** The plan definition (resident 250-1500 m from home, moving, no garage open within +-10 min) found
  **1 episode in 7.35 days** (46 near-home excursions, 30 moving, 29 of those within 10 min of a garage open). The
  discriminator "a group with 0 non-arrival rows = the non-arrival definition failed" therefore **fires**. I replaced it
  with two measurable stand-ins and say so: (i) **unmatched onsets** = signal onsets with no manual garage open from
  60 s before to 900 s after (a signal that fired and was not followed by a garage arrival), and (ii) the 10 outbound
  (departure) near-home excursions. Unmatched onsets overstate false opens: some are real arrivals through the front
  door, and D4 gates (allowlist, away-time, in-car) are not applied.
- Home position was derived from the median of tracker fixes while `state == home` (not recorded here); home-zone
  radius implied by the data is about 200 m (trackers `home` to 221 m max, `not_home` from 186-234 m min).

## 2. Garage opens: who opened (7.35 days, 12-13 04:12 to 12-20 12:32)

| Door | Opener-side, no HA context | of which GDO wall-button press within 4 s | Zigbee 4-button remote via `automation.garage_buttons_all_controls` | HA app / user context | URA open | URA close |
|---|---|---|---|---|---|---|
| A | 44 | 13 | 7 | 0 | 0 | 2 |
| B | 3 | n/a (B `button` sensor never `on`) | 3 | 0 | 0 | 0 |
| Total | **47 (82 %)** | 13 | **10 (18 %)** | **0** | **0** | **2** |

57 manual opens = 7.8 per day (A 6.9/day, B 0.8/day). Per day: 12-13 6, 12-14 6, 12-15 4, 12-16 10, 12-17 11, 12-18 7,
12-19 11, 12-20 (to 12:32) 2. "App" is zero because no state or `call_service` row in the window has a user context at all;
that proves the app was not used for the garage in 7 days, not that it cannot be (unknown).
URA's only garage writes are the two Security sweep closes: 12-16 09:31:24 and 12-20 04:43:38 (`decision_log`
`coordinator_id='security'`, `Periodic lock check: closing cover.konnected_f0f5bd523b00_garage_door`). Over 30 days
(11-20 to 12-20) the sweep issued 13 garage closes (A 7, B 6), matching the plan's "14 in 30 days".
All opens use `closed -> opening -> open` (A 53, B 6 `opening -> open`); `opening` repeats every ~0.5 s during travel
(A: 1329 `opening` rows), `open` is reached about 13 s after `opening`.
Opener-side opens are the legitimate label source (a person pressed a remote), not "scheduled": see §8.

## 3. Arrival events and what they look like

57 manual opens classified by resident edges (phone/BLE, any resident):

| Class | n |
|---|---|
| Arrival (some resident away-to-home edge within [-120, +30] s) | 24 (A 23, B 1); 22 arrival-only + 2 mixed |
| Departure only (resident home-to-away edge within +900 s, no arrival edge) | 25 |
| Neither (inside use, no resident edge) | 8 (4 Zigbee remote, 1 wall button, 3 B opener-side) |

Arrival rate 24 / 7.35 d = **3.3 per day**. Labelled (resident, event) pairs: Ziri 14, Ezinne 11, Jaya 7, Oji 6 (38 pairs).
Co-arrival: 13 events with one resident, 11 with several (9 two, 1 three, 1 four) = 46 % multi-resident.
Arrivals at an already-open door: **0 of 39** person-arrival episodes (merged 120 s) had the door already open; 22 were
followed by a garage open and 17 had the door closed throughout (16 of those are the iPad Mini 6 blips on `person.oji_udezue`
plus 2 Jaya, 1 Oji real; see §5).

## 4. Door devices (per door)

- **Command semantics.** Registry platform `esphome` for both. I did not read the ESPHome cover source, so INV-G6 "discrete"
  is **empirical, not source-verified**: `switch.konnected_f0f5bd523b00_toggle_only = off` (12-19 06:43:26); 3 `close_cover`
  calls on B within 3 s (12-16 17:20:35/36/38) and 4 of 22 garage cover calls (repeat close on a closing/closed door)
  produced no state change and never reopened a door. Treat INV-G6 as "passes on evidence, source read still owed".
- **Emitted state set.** `closed`, `opening`, `open`, `closing`, `unavailable`. A jumps seen: `closing -> open` 1,
  `open -> closed` 1 (12-17 12:10:55, both in the same second, glitch), `closing -> opening` 2 (reversals).
  Both doors go `unavailable` together: A 10 episodes, B 6, total ~60 s and ~56 s over the week (e.g. 12-13 21:31,
  12-14 17:30, 12-17 13:23, 12-19 06:38/06:43; cause unknown, simultaneous on both ESPHome devices suggests a network or HA-side event) After every `unavailable` the cover reports `closed` (A 10/10, B 6/6);
  whether the door was physically closed at that moment is **unknown**.
- **Command to state latency.** 18 matched garage `cover.*` calls (22 total; 4 no-op repeats): median 1.19 s, p90 1.22 s,
  max 1.23 s. The 2 URA sweep closes had 0.11-0.12 s (n=2, A). p99 of the n=18 sample is bounded by 1.23 s, so
  `GARAGE_URA_ATTRIBUTION_S` = 30 has a 24x margin; n is too small to say "p99" for URA alone.
- **Context propagation (refutes the T0 plan note).** For the 2 URA closes the cover state row's `context_id` equals the
  `call_service` event's context (user none, parent none), for all 18 automation calls the same. Context attribution is
  measurable from history.
- **Contact agreement (A).** `binary_sensor.openclose_zigbee_garageadoor1_contact`: per-minute agreement with the cover
  9107/9308 = 97.8 %, but it is `closed/off` 99.9 % of the time. When the cover is `open` the contact is `on` in only
  **10 of 178 minutes (5.6 %)**; 10 minutes `closed/on`. It is not a door-position sensor for A. B contact
  `openclose_zigbee_garageb_contact`: 8 `off`, never `on` in the week (cannot be assessed; no confirmation of an open).
- **Obstruction on a URA close.** The 12-20 04:43:38 sweep close of A was followed 6 s later by
  `binary_sensor.garageopener_gdoblaq_wifi_garagea_obstruction` `on` at 04:43:44 and the cover `closing -> opening` at
  04:43:45 (obstruction `on` again 04:44:02). Oji's phone left home 219 s later (04:47:24, `device_tracker.phalanx_iphone`
  `home -> not_home`). The door was opened 04:32:41 (opener-side). So a sweep close happened with the car/person still in the
  garage doorway; the opener's own beam saved it. Cause beyond the obstruction flag is unknown.

## 5. Per-signal numbers (arrival side)

n_lab = resident-event pairs labelled by a different family; TP120 = signal fires in [-120, +30] s; TP900 = first fire in
[-900, +30] s; lead = door open time minus fire time (s; negative = after the door); onsets = total signal onsets in
7.35 d and how many were **unmatched** (no manual garage open from -60 s to +900 s after the onset).

| Signal (registry source) | n_lab | TP120 | TP900 | lead median / min / max (s, TP900) | onsets / unmatched |
|---|---|---|---|---|---|
| BLE home edge (Bermuda `*_bermuda_tracker`, `private_ble_device_*`; 4 residents) | 21 | **20 (95 %)** | 21 | 10 / -3 / 348 | 90 / 24 |
| HA-app GPS zone edge (iOS: Oji `device_tracker.phalanxiphone15promaxcflare`, Ezinne `zinny_s_iphone_15`) | 16 | 9 (56 %) | 9 | 18 / -5 / 57 | 13 / 4 |
| HA-app GPS inbound crossing 500 m | 16 | 8 | 8 | 16 / -5 / 37 | 9 / 1 |
| HA-app GPS inbound crossing 1000 m | 16 | 6 | 8 | 30 / 0 / 178 | 9 / 1 |
| HA-app GPS inbound crossing 1500 m | 16 | 4 | 8 | 138 / 22 / 494 | 9 / 1 |
| iCloud3 zone edge (`device_tracker.{phalanx,zinny,jaya,ziri}_iphone`, platform icloud3) | 37 | 17 (46 %) | 17 | -7 / -24 / 26 | 30 / 11 |
| iCloud3 inbound crossing 500 m | 37 | 17 | 17 | 21 / -11 / 54 | 26 / 9 |
| iCloud3 inbound crossing 1000 m | 37 | 8 | 19 | 147 / 51 / 413 | 27 / 6 |
| iCloud3 inbound crossing 1500 m | 37 | 1 | 19 | 189 / 119 / 493 | 25 / 6 |
| iCloud3 `dir_of_travel == Towards` onset | 37 | 1 | 11 | 693 / 216 / 808 | 116 / **96** |
| HA `proximity` `towards` (`sensor.madronehaos_*_direction_of_travel`) | 37 | 0 | 6 | 371 / 216 / 688 | 27 / 19 |
| Mazda CX-90 telematics tracker `garage_a_2025_cx_90_..._device_tracker` | 24 events | **0** | 0 | fires +150 to +745 s **after** the open | 14 / 14 |
| In-car, iOS `sensor.phalanxiphone15promax_audio_output` CarPlay/Bluetooth (Oji only) | 6 | 1 | 3 | 807 / 102 / 862 | 57 / 44 |
| Wi-Fi join, `sensor.phalanxiphone15promax_ssid == home network` (Oji only) | 6 | 1 | 1 | -13 | 91 / 79 |
| Exterior car track, any camera (URA `exterior_track`, label car) | 24 | 12 (50 %) | 14 | 7.5 / -10 / 112 | see §7 |
| Fused `person.*` home edge (consumer, not a label source) | 38 | 32 (84 %) | 32 | 10 / 0 / 57 | 52 / 11 |

Reading: **BLE** is the only high-coverage signal, but its lead is a median 10 s and a maximum of 26 s inside the plan window
(the 348 s is one pair that fired early). **Phone GPS** fires 18-21 s early at 500 m and 2.5-3 minutes early at 1000-1500
m but on only about half of pairs (the other pairs have no crossing sample inside a 900 s gap; cause unknown, stale
sampling is the candidate). **Car telematics lags the door by 2.5-12 minutes**: it is a late confirmation, never a lead.
**iCloud3 `Towards` and HA `proximity towards` flap** (96 of 116 and 19 of 27 onsets unmatched): not usable as a trigger.
**In-car and Wi-Fi are not direction-bearing** (they fire on departure legs too: 44 and 79 unmatched).
Per-signal 0 counts (findings): Mazda car tracker 0 of 24 in window, `ic3_towards` 1, `proximity_towards` 0, HA-app
`sensor.*_activity` (iOS motion activity, in-car / Automotive source) is `unavailable` for all 251 rows (cause unknown).

**Phone-only residents.** Ziri and Jaya have no HA-app tracker (`person.ziri` and `person.jaya` trackers are BLE only,
registry shows no mobile_app device for them); they have iCloud3 and BLE. Oji's Android tracker
`device_tracker.samsung_a73` has 5 rows, all `unknown`, and only battery sensors: no location, no in-car signals.
So the plan's "in-car evidence" minimum signal exists for **one phone of four** (Oji iPhone, CarPlay/Bluetooth audio) and
Ezinne's iPhone `sensor.zinny_s_iphone_15_activity` (23 rows, not assessed for in-car states).

**Blips (both edges, per tracker).** Every individual tracker shows 0 reverted edges in 7.35 d. The fused
`person.oji_udezue` shows 49 edges, **16 arrival blips and 1 departure blip**, all 16 with
`source = device_tracker.okosisipadmini6_2` (still in the person's tracker list in `/config/.storage/person`, alongside
`m4promacmini_2`). `person.ezinne`, `person.ziri`, `person.jaya`: 0 blips. The plan's "iPad blips fire 0 today"
(§1.5) is wrong for the iPad Mini 6 `_2`.

**HA-app GPS vs iCloud3.** Oji: 8 app arrivals, 6 within 300 s of an iCloud3 arrival (differences 2, 5, 5, 41, 150, 231 s).
Ezinne: 5 and 4 matched (3, 5, 10, 13 s). Same phone, same event within ~10 s in 7 of 10 cases, so merging them into one
group (plan default) is supported for the zone edge; they diverge in lead for crossings (iCloud3 samples every ~15 s
median, p90 60-181 s; app median 27-28 s, p90 32-78 s).

**Cadence inside 200-2000 m (median / p90 gap, s; gaps under 1800 s).** HA-app Oji 28 / 78 (38 updates), Ezinne 27 / 32
(22); iCloud3 Oji 30 / 181 (150), Ezinne 15 / 60 (103), Jaya 15 / 49 (63), Ziri 15 / 90 (118); Mazda tracker 362 / 363
(27, effectively a 6-minute poll). BLE edge cadence is event-driven (first edge about 10 s before the door).

## 6. Coverage and false-open curve (D3/D4 operating-point input for the operator)

| Rule | Coverage (pairs labelled by the other family) | Lead when it fires | Unmatched onsets in 7.35 d | Per 30 d (x4.14) |
|---|---|---|---|---|
| Phone inside 500 m or zone edge (HA-app or iCloud3) | 20 / 37 = 54 % (on camera-corroborated arrivals 6 / 11) | median ~20 s | 25 | ~100 |
| BLE home edge | 20 / 21 = 95 % (11 / 11 on camera-corroborated arrivals) | median 10 s, max 26 s | 24 | ~100 |
| Phone OR BLE | by construction the arrival set | 10 s | 49 | ~200 |
| Phone crossing 1500 m (either phone source) | 19 / 37 = 51 % within 900 s | median 189 s (iCloud3) | 7 | ~29 |
| In-car (Oji iPhone only) AND anything | 1 / 6 | not usable | 44 | n/a |

These are **signal-fire** counts, not D4 false opens. D4's gates (allowlist, away-time, in-car minimum) and the fast
no-entry close (operator amendment) are not simulated. The score function does not exist yet, so a score threshold sweep
and per-grid false counts for `DECISION_PRIOR_GARAGE_OPEN_V1` **cannot be produced from this data**; what is
measurable today is the per-signal hit / miss / false table above plus exposure = 7.35 d = 0.242 months at day-1
prior weight `PRIOR_EXPOSURE_MONTHS` 1.0 scaling. Candidate seed (per-signal counts, TP120 / (n_lab - TP120) / unmatched):
BLE 20/1/24, phone 500 m 17/20/9 (iCloud3) and 8/8/1 (app), crossing 1500 m 19/18/7, car telematics 0/24/14,
camera any 12/12/see §7.
Operating-point framing for the operator: BLE alone is the only rule that opens the door in time with high coverage, and
its lead is 10 s against a door that takes about 13 s to reach `open`; phone crossing at 1000-1500 m gives 2-3 minutes of
lead at half coverage. The operator amendment (fast no-entry close + "I'm arriving" fail-safe + "I think you're arriving.
True?" prompt) is the control for the 15 s lead floor; the probe cannot measure its value.

## 7. Cameras (vehicle evidence, plate / model / colour)

Source: URA `memory_episodes.episode_type='exterior_track'` (30 days: 1073 car tracks 11-18 to 12-20: 598 pass_by,
316 approach, 159 circling), recorder `binary_sensor.*_car_occupancy` (Frigate), `binary_sensor.*_vehicle_detected` and
`event.*_vehicle` (UniFi Protect), plus registry search for plate/model/colour entities.

- **Detections are plentiful and noisy.** 7.35 d car hop starts: `doorbell_lite` 355 (48/day, 199 not within 10 min of any
  manual open), `g5_bullet` 182, `rear_ptz` 65, `front_side_ptz` 20, `pool_equipment` 25, `madrone_g6_entry` 12,
  `utilities_ptz` 7. 91 per day overall, 42 per day with no garage open within +-10 min (street/driveway traffic and
  parked-car tracks).
- **As arrival evidence.** Car hop starting in [-120, +30] s of a labelled arrival: `doorbell_lite` 11 / 24, `g5_bullet`
  11 / 24, `rear_ptz` 10 / 24, `front_side_ptz` 1, `madrone_g6_entry` 0, any camera 12 / 24 (50 %). Lead median +3 s
  (doorbell_lite, range -13 to +112 s): the track starts when the car is already at the door. A corroborator at the door,
  not an early warning. Tracks carry no direction field (only `classification` pass_by / approach / circling), so exit
  direction for departures is **not available** (plan D0 departure line).
- **Plate / model / colour: none.** 0 of 1073 car tracks have a `sub_label` (sub-labels exist only for people) and none is
  `identified`. Frigate `sensor.*_last_recognized_plate_2` (all exterior cameras) and Protect
  `sensor.family_room_license_plate_detected` have 5 recorder rows each in 7.35 d, all `unavailable` boot rows, never a
  plate value. No registry entity exists for vehicle model or colour (searched names `vehicle|car|license|plate|
  motorcycle|truck|sub_label|recognized`, platforms frigate/unifiprotect/dahua/amcrest/onvif). Frigate MQTT event payload
  fields are not visible from the recorder (unknown). **Revival trigger (plate/model/colour at the driveway ahead of the
  BLE edge in >= 30 % of arrivals with <= 2 s latency): measured 0 %. Stays parked.**
- Garage A has no room cameras configured (manual line 893); `binary_sensor.garage_a_camera_person_detected` and
  `garage_b_camera_person_detected` have 5 rows each (`unavailable` boot rows only), i.e. never fired.

## 8. Departures, labels, and T0 numbers

- 25 departure-only opens. Open to earliest phone departure edge: median 365 s, range 52-884 s (n=17). Doors stay open
  for: A median 113 s, p90 621 s, max 981 s (n=50 `opening -> closing` pairs); B median 336 s, p90/max 454 s (n=6).
  The BLE departure edge (not shown) arrives 5-14 minutes after the open, so it is not a close trigger.
- **Opener-side share.** The plan's "opener-side/scheduled" gate (T0_MAX_SCHEDULED_SHARE 0.10): opens with no HA context
  are 47/57 (82 %) but those are people pressing a remote or wall button (13 wall-button presses recorded by
  `binary_sensor.konnected_f0f5bd523b00_wall_button`), so they are valid labels. The scheduled upper bound is the
  3 B opener-side opens that carry no resident evidence = 3/57 = **5.3 %**; no URA, no HA schedule, and only 6 of 57 opens
  recur within +-3 min of the time of day on two other days (consistent with routines, not timers; opener timers are
  not observable here, unknown). No Garage B no-HA-call move was observed in this week.
- **Positives accrual (T0 gate).** 24 arrivals in 7.35 d (23 A, 1 B) = 3.3 per day: `TRAINING_MIN_POSITIVES` 30 reached in
  **9.2 days** (gate <= 21). Per subject: Ziri 14, Ezinne 11, Jaya 7, Oji 6 pairs in 7.35 d; Oji at 0.8 per day needs ~37
  days and Jaya ~32 days for 30 each, so a per-subject recall floor will hold the model back for them.
- **Unlabelable.** Arrivals at an already-open door 0 / 39. Arrivals with no resident edge in the window cannot be
  seen by this method (unknown). Co-arrival share 46 % (§3).
- **Replay of C6/C7 over 30 days: not runnable.** (a) only 7.35 days of device/door history exists; (b) there is no D3
  score, hence no URA open to count as a false. What the data can support is §3's label supply, which clears the gate numbers.
- **Opens at both doors** `closed -> opening` is the manual-open transition (B 6/6, A 50/50 in settled closed starts);
  jumps (`closing -> open`) are rare (1 in 59 door starts) and the plan's seam C2 must still handle them.
- **Confirm candidates (house entry from the garage), onset within 300 s after the open, arrivals vs departures.**
  `binary_sensor.garage_hallway_occupied` 18/24 vs 0/25; `kitchen_hallway_garage_occupied` 16/24 vs 0/25; union 18/24 vs
  0/25 (300 s) and 21/24 vs 4/25 (600 s); `mmwave_temp_hum_lux_garagehallway_presence` 19/24 vs 12/25 (does not
  discriminate); `openclose_aquara_zigbee_garagehallway_contact` 0/24 (not the garage-to-house door as wired, or dead:
  unknown which). **No candidate reaches the plan's 90 % bar at 300 s**; best is the garage-hallway occupancy at 75 %
  (87.5 % at 600 s with 16 % false on departures). Egress direction is excluded by the plan.
- **Garage occupancy inputs (D1).** Garage A: `binary_sensor.occupancy_lux_temp_humidity_garagea_presence` 12741
  rows/7.35 d (about 1730 flips a day) and the opener motion `binary_sensor.garageopener_gdoblaq_wifi_garagea_motion`
  2602 rows; Security raised 92 and 122 "Chattering sensor" notifications for them in the week
  (`notification_log`, title like `Chattering sensor: Garage A`, 12-13 to 12-20). Quarantine time is **unknown** (no
  quarantine state in the recorder or URA DB for these entities). Still-capable input present at A: **no**. Garage B:
  `binary_sensor.ratgdov25i_dbfe2a_motion` 268 rows, `garage_b_occupied` 344 rows, no chatter notification, motion-class
  only (still-capable: no).
- **Room-rule audit (INV-G1 residual):** `automations.yaml` mentions the two garage covers 6 times (including
  `automation.garage_buttons_all_controls` and "Strategy C - Garage Entry (Exit Only - Motion Triggered)" around line 5237)
  and `scripts.yaml` 4 times; the URA room-rule store was not read. Residual count of room rules chaining to them:
  **not measured**.

## 9. Go / no-go per gated deliverable

| Deliverable | Verdict | Evidence |
|---|---|---|
| T0 label source, Garage A | **GO** | 3.3 arrivals/day, 30 in 9.2 d (<= 21); scheduled share <= 5.3 % (< 10 %); `closed -> opening` transition on 50/50 A opens; 0 already-open arrivals; context attribution verified. Replay not runnable. |
| T0 label source, Garage B | **NO-GO alone** | 6 opens, 1 arrival in 7.35 d; one training stream per door cannot reach 30. Not a blocker for A. |
| D1/D2 empty-garage close, Garage A | **NO-GO until fixed (operator action)** | INV-G6 passes on evidence only; no healthy occupancy input (mmWave chatters ~1730 flips/day, opener motion chatters, contact 5.6 % sensitive, no room cameras, no still-capable input); a URA sweep close hit the obstruction beam at 12-20 04:43:44. Fix first: Garage A room cameras (Q6) / sensor replacement. |
| D1/D2, Garage B | **Conditional GO** | motion-only inputs healthy (no chatter), use `GARAGE_EMPTY_CLOSE_MIN_MOTION_ONLY`; B opens 0.8/day, so value is low; B contact can never confirm `open`. |
| D3 producer / D4 auto-open | **Operator picks or parks (no silent park)** | §6 curve. BLE: 95 % coverage, 10 s lead, ~100 fires per 30 d unmatched; phone 1500 m: 51 % coverage, ~3 min lead, ~29 fires per 30 d unmatched. Min "in-car" signal exists for one phone of four. |
| Camera plate/model/colour | **No-go (parked)** | 0 % vs the 30 % / 2 s revival bar; no plate value ever in 7.35 d, no model/colour entity. |
| Confirm candidate per door | **None qualifies** | best 75 % at 300 s vs 90 % bar; fall back to seam C6 `unconfirmed`. |
| `GARAGE_URA_ATTRIBUTION_S` | keep 30 | URA latency 0.12 s (n=2), automation 1.23 s max (n=18). |

## 10. Falsification and open items

- What would disprove "only 7.35 days exist": an older recorder file. Searched `/config/*.db*`, `/backup` (3 recent
  daily tars, 11 GB each, same retention): none has older rows. The 21 GB `home-assistant_v2.db` is unvacuumed space, not history
  (`min(time_fired_ts)` in `events` = 12-13 04:12).
- What would disprove "iCloud3 is live": `device_tracker.phalanx_iphone` has 809 rows in 7.35 d; entities enabled in the
  registry; they feed this table.
- Over-fit risk: 24 arrivals, 38 pairs. A single week with one Sunday and no travel. Rates above are for sizing, not for
  confidence intervals.
- Not done: the iCloud3 vs HA-app correlation beyond zone edges; Waze/`travel_time_min` as a lead; per-camera latency vs the
  BLE edge (hop start vs door only); garage quarantine seconds; opener timers; room-rule chain counts; ESPHome cover source read.
- Scratch outputs (not committed): `/private/tmp/claude-501/s/453826036758/scratchpad/{raw,raw2,raw3,doors,opens,sig,cartracks}.json`
  (contain tracker positions, local only).
