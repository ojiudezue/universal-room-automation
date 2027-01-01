# AUDIT: iCloud3 stationary zones (StatZon*) vs URA presence readers (read-only) - 2027-01-01

Prober run Fri 2027-01-01 03:06-03:26 CST. Card: ICLOUD3-STATZONE-PRESENCE-AUDIT-1. All times CST. `memory_episodes` and `house_state_log` store UTC; I converted (CST = UTC-6).

**Read-first disclosure.** I read `SENSOR_FLEET_CLASSES.md` and `AUDIT_face_label_trust_consumers_2026_12_31.md` fully, and `PRESENCE_ARCHITECTURE_STATE_OF_PLAY.md` §0 and §1 (lines 53-130) plus a grep of its headings and of `icloud|statzon|stationary|not_home|named zone`. I did not read all 1278 lines. The doc never mentions iCloud3 or StatZon; its only "named zone" statement is the away-lock rule (§1, line 116). Every claim below comes from code read this session or live data.

## Answer (plain language)

1. **Hurting us today: one confirmed hole, narrow, currently inactive.** The census face guard (`camera_census.py:6163`) only drops a face when the person reads exactly `not_home`. Oji reads `StatZon1/2/3` for 85% of the retained window, so a false "Oji" face on any camera would count him as inside the house for 30 min. That is the 12-23 incident's mechanism. His state on 12-23 is unrecoverable (recorder purged), so the 12-23 cause is likely but not proven.
2. **How often it bites:** zero times in the retained window (12-24 to now). Five Oji face labels appeared (12-31 01:51, 08:11-08:13), all while `person.oji_udezue` was `not_home` (vetoed, census identified 0). No Oji label landed while he was in a zone. Census has counted Oji in 22 snapshots ever since 12-22, all on 12-23.
3. **It is not an iCloud3 tracker problem.** No person has an iCloud3 tracker. Oji's zone state comes from his HA Companion-app (`mobile_app`) GPS trackers. iCloud3 only creates the HA zone entities (`zone.ic3_stationary_N`), and HA then resolves any GPS fix inside one to that zone's name. Any GPS person (or a user-made zone such as "Work") behaves the same. The other three read `not_home` because their persons carry only Bermuda/private_ble trackers. Wigton has no iCloud3 and only `zone.home`.
4. **Most readers are fine.** House-state AWAY veto, PersonCoordinator, arrival approach, HVAC, and the "who is home" readers all treat a zone name as away or not-home correctly. Only "== not_home" readers are wrong. Four are affected: the face guard (trust, WRONG), the egress face veto (trust, WRONG, zero fires), the garage departure hold and the security expected-arrival add (both minor).
5. **Smallest fix:** change the three literal `== "not_home"` face/egress tests to "not home and not unknown" (any named zone is away). No equivalent helper exists, so a tiny pure one is NEW (home it in `arrival_edges.py`, which already owns `_UNREAL`/`_NOT_ARRIVED`). Side risk (zone overlapping home while someone is physically home) is bounded and discussed in Q3.

## Q1. Registry (live Madrone, read of `/config/.storage/core.entity_registry` and `.storage/person`, 03:1x CST)

| person | device_trackers (registry platform) | iCloud3 in person? |
|---|---|---|
| oji_udezue | `iphone_oji_bermuda_tracker` (bermuda), `private_ble_device_8ce182` (private_ble_device), **`phalanxiphone15promaxcflare` (mobile_app)**, `samsung_a73` (mobile_app), `m4promacmini_2` (mobile_app), `okosisipadmini6_2` (mobile_app) | No |
| ezinne | `ezinne_iphone` (private_ble_device), `ezinne_iphone_bermuda_tracker` (bermuda) | No |
| ziri | `study_a_iphone_ziri` (private_ble_device), `iphone_ziri_bermuda_tracker` (bermuda) | No |
| jaya | `private_ble_device_249050` (private_ble_device), `iphone_jaya_bermuda_tracker` (bermuda) | No |

- `person.oji_udezue` now: state `StatZon2`, `source: device_tracker.phalanxiphone15promaxcflare`, last_changed 2027-01-01 02:45:04 CST (recorder), lat/lon in Lagos (min distance from home over the window 10,715 km).
- iCloud3 (platform `icloud3`) owns `device_tracker.phalanx_iphone`, `jaya_iphone`, `zinny_iphone`, `*_ipad`, plus its sensors. None is in any person's `device_trackers`. `phalanx_iphone` also reads `StatZon2` now but feeds nothing in `person.*`.
- The zones: `zone.ic3_stationary_1..4` exist in the recorder (`states_meta`); `zone.ic3_stationary_2` radius 64, lat 6.4319 lon 3.4108. `zone.home` radius 150, lat 30.3146 lon -98.0159 (live states, supervisor API). iCloud3 config (`.storage/icloud3/configuration`): `stat_zone_fname "StatZon#"`, `stat_zone_still_time 8` (minutes still before a zone is created).
- Arrival approach (`arrival_approach.py:18-35`) does read iCloud3 trackers through profile `phone_trackers`, but never adds them to a person; it is distance-based (`_tracker_fix`, `:542-555`), so zone names are irrelevant there.
- **Wigton** (`ssh wigton`, read only): persons omonele, chienye, kelechi, grandmaj, oji. Trackers are mobile_app or private_ble_device. No `icloud3` registry entries. Only `zone.home` (radius 100). Exposure there is limited to user-made zones (none exist).
- The kanban text "Do not add iCloud3 trackers to person.*" is satisfied at Madrone. The exposure is mobile_app GPS plus an iCloud3-created zone, a different path than the card assumed.

## Q2. Code sweep: what each site does with a named zone string (e.g. "StatZon2")

Vocabulary: "away-negative" = tests `== "not_home"` (zone slips through as not-away). "home-positive" = tests `== "home"` (zone = not home, correct for a phone far away). All paths under `custom_components/universal_room_automation/`.

| # | Site | file:line | Treats "StatZon2" as | Consumer class | Correct? |
|---|---|---|---|---|---|
| 1 | Census face stale-latch veto `_face_latch_veto_source` (raw `== "not_home"`); called from `_get_face_recognized_person_names` | `camera_census.py:6163` (call `:6899`) | **not away (face counted)** | Trust: house census, `identified_count`, AWAY veto clause `face_recognized_count == 0` (`presence.py:1290-1294`) | **WRONG** |
| 2 | BLE-overrule branch of same guard (`trust_value == "not_home"`) | `camera_census.py:6175` | zone passes (reader returns raw unless overruled) | Trust | WRONG (same defect) |
| 3 | Egress identity veto `_person_raw == "not_home"` | `transit_validator.py:2434` | not away (face attaches) | Trust: census union, named NM, perimeter de-escalate | **WRONG** (0 fires measured) |
| 4 | `is_face_leg_person_vetoed` | `camera_census.py:4979-5001` | not away | none: no caller (`grep`: definition only; `transit_validator.py:2077-2081` says "not consumed") | Dead code; fix with #3 or delete |
| 5 | `face_person_would_be_vetoed` (sighting display hint) | `camera_census.py:6120-6135`, read `person_sighting.py:754` | inherits #1 | Display (`census_would_veto` field) | Inherits #1, harmless |
| 6 | Face-arrival producer rule 5 (raw reads `not_home` **or a named zone**) | `presence.py` `_derive_face_arrival` (doc §1 line 110) | away | Trust (gated off, `FACE_ARRIVAL_INTERIOR_ENABLED False`) | OK (the one site written zone-aware) |
| 7 | House-state AWAY veto input `all_tracked_persons_away` from PersonCoordinator `location in ("away","")` | `presence.py:7713-7720`; classifier `person_coordinator.py:396-403` (GPS: any non-home state = away), `:1023-1032` (named zone = away) | away | Trust: house state | OK. Evidence: 717 of 717 Oji `person_presence_snapshots` rows since 12-24 11:00 read `away` (`method person_state`), latest 01-01 03:12:30 |
| 8 | PersonCoordinator GPS source value | `person_coordinator.py:396-403` | away | Trust | OK |
| 9 | Geofence listener: arrival `new == "home" and old != "home"` | `presence.py:5698-5725` | zone -> home counts as arrival | Trust (inference trigger, `SIGNAL_PERSON_ARRIVING`) | OK |
| 10 | Geofence departure `new == "not_home" and old == "home"` only | `presence.py:5726-5727` | `home -> StatZon` does not kick `geofence_leave` inference | Trust trigger (latency only; inference also runs on timers and census ticks) | Minor gap |
| 11 | Residency producer (raw edges, zones included) | `residency.py:10-11`; `arrival_edges.counted_return` `:176-187` | zone -> home = counted real return; `home -> zone` = departure | Trust (lock release, exterior severity) | OK |
| 12 | `live_arrival_slug` (`old == "not_home"` only) feeds lock face-corroboration and perimeter D10.5 | `arrival_edges.py:55-67`; users `security_lock_regime.py:1474`, `perimeter_alert.py:6998-7032` | zone -> home is NOT an independent arrival edge | Security (fail-closed: a face cannot release/de-escalate on it) | OK (safe direction; loses a true corroboration) |
| 13 | Lock regime person edges `_should_hold` | `security_lock_regime.py:1717` | real non-`not_home` edge | Security | OK |
| 14 | Away lock: engage only on exact `not_home`, "named zone is not away (operator 2026-11-07)" | `security_lock_regime.py:2619-2650, 2683-2700, 2729` | **not away, by operator decision** | Security (lock actuation) | By design. Live: `lock_regime_away_lock_enabled False` (sensor attr), so no effect today. Would never engage while Oji sits in StatZon |
| 15 | Garage auto depart hold: starts only on `home -> not_home`; confirm requires `== "not_home"` | `security_garage_auto.py:1324, 1340` | `home -> StatZon` starts no hold; `not_home -> StatZon` inside the hold cancels it | Security/comfort (garage close on departure) | Minor gap (see Q3 edge counts) |
| 16 | Security expected-arrival add: `not_home -> home` only; zone branch needs `old == "not_home"` | `security.py:2511-2523` | `StatZon -> home` not added as expected arrival | Security (alarm sanction, only when armed; live `disarmed`, `security_auto_follow false`) | Minor gap |
| 17 | BLE crossing edge filter (`home` boundary, other side zone or not_home) | `camera_census.py:5148-5235` | zone admitted as a real side | Trust (egress identity) | OK |
| 18 | "Who is home" readers: `person_state_for_trust == "home"`, `persons_home_for_trust`, `first_person_home_for_trust` | `person_coordinator.py:144-191`; users `aggregation.py:4866,5000`, `hvac.py:3574,4175`, `hvac_zones.py:3016`, `hvac_fans.py:1554`, `presence.py:5519-5548`, `sensor.py:6643`, `house_status.py:244` | not home | Trust (HVAC, zone bias, residents_home) | OK (positive test; zone = not home) |
| 19 | Arrival approach ring: `_away_long_enough` (not home/unknown/unavailable), distance-based GPS state | `arrival_approach.py:578-585, 536-555` | away | Trust (garage auto-open) | OK |
| 20 | Sentinel skip lists | `aggregation.py:1158-1163`, `bayesian_predictor.py:40`, `person_profiles.py:147` | zone not in list | Display/naming | OK (display; a zone name could surface as a "room", cosmetic) |

Searched and found no person-state classifier: `hvac*.py` (only via #18), `notification_manager.py`, `music_following.py`, `perimeter_alert._get_persons_home` (residency count, `:2405`), `coordinator.py`. `grep` for `is_away|named_zone|_AWAY_STATES` in person context found only house-state sets (`fan_veto.py:60`, `const.py:5418`), none for person state.

## Q3. Measurement

**Retention.** HA recorder holds states from 2026-12-24 05:49 (first `zone.home` row) to now; `person.oji_udezue` from 12-24 11:23:14. Other persons from 12-25 07:36. URA DB residency rows (`memory_episodes` `person_arrival`/`person_departure`) run 2026-11-13 to 12-20 23:45 (family left 12-20).

**Distinct states, each person, retained window** (recorder `states`, SQL on `home-assistant_v2.db`):

| person | home | not_home | StatZon1 | StatZon2 | StatZon3 | unknown |
|---|---|---|---|---|---|---|
| oji_udezue (12-24 11:23 to 01-01 03:07, 183.7 h) | **0 h** | 26.9 h (29 runs) | **137.9 h (33 runs)** | **16.0 h (19 runs)** | **3.0 h (1 run)** | 0 |
| ezinne / ziri / jaya (163.5 h) | 0 | 163.5 h (1 run each) | 0 | 0 | 0 | 0 |

Oji is in a zone state 156.9 h of 183.7 h (85%), 53 zone runs. Longest StatZon1 run 2553 min (42.6 h, 12-28 08:32 to 12-30 03:05). The window contains no "home" reading for anyone (family away since 12-20), so it cannot show a zone reading while physically home.

**What URA did meanwhile** (house_state_log ids 9408-9424, 12-24 to 12-31; `census_snapshots` zone `house`):
- 17 transitions, all `away <-> arriving/home_day`, triggers `census_update` / `occupancy_change` / `deferred_retry`. Census `identified_persons` was empty on every day 12-24 to 01-01 (0 rows with `identified_count > 0`; daily counts 1020-1053 rows). The flips came from unidentified bodies, not faces (consistent with the 12-31 audit).
- Census counted Oji in exactly 22 `house` rows, 12-23 13:54:24-14:23:25 (first Oji row in the table since 12-22). His person state that day: **unknown** (recorder starts 12-24).
- Face labels (recorder `sensor.frigate_*_last_camera_2`, non-"Unknown"): Oji 5 (all `not_home`, vetoed), Ziri 11, Ezinne 13, Jaya 1 (all `not_home`). Zero labels for anyone while in a zone state. Fire check: the hole has fired 0 times in 8 days; the exposure is 156.9 h per 8 days.
- Forward trace: a counted face reaches house state (`face_recognized_count`, path alpha clause `presence.py:1293-1294`) and via `identified_count` census flips away -> arriving -> home (observed 12-23, 3 transitions 9405-9407). Locks/arming/HVAC only through house state (12-31 audit rows 12-14).

**Physically home while a zone state?** Not observable in the recorder (no home reading in window). From residency edges 11-13 to 12-20 (Oji, 16 edges involving `StatZon*`: 9 `StatZon -> home`, 7 `home -> StatZon`):
- 5 of them are 24-33 ms "home flashes" (`X -> home -> X` in one instant): 11-15 16:29:49.090/.114, 11-15 17:29:36.646/.675, 11-18 19:54:45.127/.158, 11-19 17:05:33.965/.998, 12-15 13:11:57.620/.653. Each `-> home` half is recorded `counted: True`. Oji's snapshots read `away` around 11-18 and 11-19 (and the two 11-15 windows), so he was not home. Cause not established (two trackers, phone and iPad, both mobile_app, could disagree for 30 ms; I did not verify). This is the same blip family as doc §1 line 117 (78 iPad blips), not a zone-overlap proof.
- 12-08 21:53:51 `StatZon2 -> home`; `room_transitions` shows `away -> Study A Closet` at 21:54:02 (Bermuda, 11 s later). A true arrival; no evidence of home-while-zone.
- 11-29 01:23:57 `StatZon3 -> home`, then `home -> StatZon3` 03:13:39: URA location read `away` throughout (`person_presence_snapshots` 00:42-03:45). That is person.state `home` while BLE-away (GPS-led home), the opposite direction. Unexplained; not caused by a zone reading.
- No case found of a zone state with Bermuda seeing Oji in a room.

**Can iCloud3 overlap `zone.home`?** Code read (`/config/custom_components/icloud3/tracking/stationary_zone.py`, v3.8.4):
- A StatZone is not created if the device is inside any non-passive zone (`:85-91`), so not while inside the 150 m home circle.
- Near a zone it shrinks radius to the edge distance but never below `STATZONE_MIN_RADIUS_M = 25` (`:347-377`, `const.py:355`). A device 0-25 m outside the home edge gets a 25 m zone that overlaps home by up to 25 m.
- HA picks the smallest enclosing zone first (`zone/__init__.py` `async_in_zones`, sorted by `(radius, distance)`), so in an overlap the StatZone (radius 25-64) wins over home (150) and the phone would read the StatZon name while at the house edge. A full-circle overlap of the house is not possible by this code, but a porch/driveway overlap is. **Unverified live:** none of the 4 zones in the window is near home (all 10,700+ km away) and I cannot see earlier zone positions.

## Q4. Verdicts and the smallest fix

| Site | Verdict | Concrete failure | Smallest fix |
|---|---|---|---|
| #1/#2 `camera_census.py:6163,6175` | **WRONG** | A face for Oji on any camera inside 30 min (`const.py:5836`) counts him inside while `person.oji_udezue = StatZon*` (85% of his away time). Raises `identified_count`, blocks AWAY path alpha, can flip house to arriving/home (12-23 pattern, 3 transitions). | Replace `raw_value == "not_home"` with "state is a real non-home state": not in `{None, "home", "unknown", "unavailable", ""}`. Keep the BLE-overrule branch. |
| #3 `transit_validator.py:2434` | **WRONG** (0 fires) | Two cameras agreeing on a wrong name attach a zone-state person (tier 0.9). | Same predicate. |
| #4 `camera_census.py:4979` | dead, WRONG if wired | No caller. | Same predicate or delete. |
| #14 away lock | By design; inert today (`enabled False`) | If enabled: never engages while a listed person sits in StatZon. | Decide on enablement, not now. If enabled, treat a zone whose center is not within N metres of home as away; needs an operator decision (2026-11-07 ruling stands until changed). |
| #15 garage depart hold `security_garage_auto.py:1324,1340` | Minor gap | `home -> StatZon` (7 observed, at most 2-3 real) starts no close hold. | Accept `new_s != home` as departure, confirm on "still not home". Low value; card only. |
| #16 `security.py:2511-2523` | Minor gap | `StatZon -> home` return not pre-sanctioned while armed. | Accept old state "not home and real". Low value. |
| #10 `presence.py:5726` | Minor (latency) | No `geofence_leave` kick on `home -> zone`. | Same predicate. |
| #6-#9, #11-#13, #17-#20 | OK | none | none |

**Helper prior art (REUSED or NEW).** Searched `person_coordinator.py`, `person_ids.py`, `arrival_edges.py`, `const.py`, and repo-wide `is_away|named_zone|_AWAY_STATES`.
- REUSED for positive tests: `person_state_for_trust` / `persons_home_for_trust` (`person_coordinator.py:144-191`); already used by 11 readers and correct for zones.
- REUSED vocab: `arrival_edges._UNREAL`/`_NOT_ARRIVED` (`:70`), `security_lock_regime._UNREAL_STATES`, `presence._UNAVAILABLE_STATES`.
- **NEW, justified:** no function answers "is this person's raw state a real away reading (not_home or named zone)". Add one pure function in `arrival_edges.py` (pure, importable by camera_census and transit_validator) and have #1-#4 and #10 call it. PersonCoordinator already classifies zones as away (`:396-403`, `:1023-1032`), so the helper should match that rule, not invent one.
- Side risk to state in the fix plan: if a person is physically home but the phone reads a StatZone that overlaps the house edge (possible per the iCloud3 code above, not observed), the new veto would drop a real face. The cost is a body landing in `unidentified_count` instead of a name, the same bounded cost already accepted for the BLE overrule (doc §1 line 127). A BLE-in-house-room corroboration can be added using `PersonCoordinator` location if a reviewer wants it.

## Falsification (observations that would change these conclusions)

- If `person.oji_udezue` was `not_home` (not a zone) at 12-23 13:54, the 12-23 flip was not this hole. Recorder cannot show it; no other store was found with his state at that time (searched `memory_episodes`, `decision_log`, `notification_log` for `StatZon`: only the 80 residency rows).
- If any retained Oji label had landed during a zone run, I would expect census `identified_persons` to contain `oji_udezue`; neither occurred.
- #14: confirm by reading CM options; I only saw the live sensor attribute `lock_regime_away_lock_enabled False` on `sensor.ura_security_coordinator_security_armed_state`.

## Unknowns

- Oji's person state on 12-23; which zone/coordinates the StatZones had before 12-24; cause of the 24-33 ms home flashes; whether any StatZone has ever overlapped `zone.home` in practice.

## Evidence index

Recorder SQL over `/config/home-assistant_v2.db` (states, states_meta, state_attributes); URA DB tables `memory_episodes`, `house_state_log`, `census_snapshots`, `person_presence_snapshots`, `room_transitions`; registry `/config/.storage/core.entity_registry`, `/config/.storage/person`; iCloud3 `/config/custom_components/icloud3/tracking/stationary_zone.py`, `/config/.storage/icloud3/configuration`; HA core `zone/__init__.py` in container `homeassistant`. Scratch scripts in `.claude/scratch/p1.py`..`p17.py` (untracked, read-only).
