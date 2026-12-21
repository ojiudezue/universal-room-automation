# URA v5.109.4 — Garage auto-open: turn on in one step

**Card:** GARAGE-ONE-STEP-TURN-ON-1 (parent GARAGE-ARRIVE-DEPART-AUTO-1). **Plan:**
`docs/planning/PLANNING_garage_one_step_turn_on.md` (reviewed: `docs/reviews/code-review/PLAN_garage_one_step_turn_on_review.md`
+ re-review). **Tier:** 2, elevated to three build reviews + goal fidelity G. **Branch:** `garage-one-step` (on
`release-v5.109.3`, 7187504be).

## Why
Operator, 2026-12-21: "It's horrendously complicated. No Bueno. We need smarter defaults that make it simpler especially
for the operator to turn on." Turning on auto-open took four settings per person (allowlist, turn-on tick, People → My
garage door / phone / in-car, in-car by device), and two live defects sat underneath: Oji's iPad (reading `home`) held his
garage `phone_gps` at `home`, and earbuds on A2DP counted as "in car".

## What
The operator ticks people in **Security → Auto-open people** and saves. URA finds each person's phone, in-car sensor and
door, and shows what it found and what is missing on the same screen. Every explicit setting still wins.

- **One derivation** (`garage_derive.py`, new, pure): `derive_person_inputs` is called by the arrival producer
  (`ArrivalApproachProducer.resolve`), the auto-open consumer (`effective_doors`, setup rows) and the Security form.
  - Phones: explicit profile `phone_trackers` (verbatim; it now REPLACES the derived set, was additive). Else
    `mobile_app` trackers whose config entry `os_name` is iOS / Android, from the HA person's trackers or from mobile_app
    entries logged in as the person's HA user (`person_ids.person_state_for_user_id`, extracted from the arrester and NM
    lookups, both now call it). A phone is kept while it had a fix within 3 days (sticky in the Store). Other GPS
    platforms on the HA person are kept as before.
  - `phone_gps` = the freshest real reading among the phones (`_gps_newer_or_equal`, the person_coordinator rule).
  - In-car: profile → `CONF_PERSON_IN_CAR_ENTITIES` → app sensors on every phone-OS entry of the person (fix or not)
    by app key (HA unique_id suffix rule): `iphone-audio-output`, `activity`, `android_auto`, `detected_activity`;
    `bluetooth_connection` only once a car-BT name is bound. A disabled one is a health item.
  - `GARAGE_IN_CAR_ON_STATES` no longer contains `bluetooth a2dp` / `bluetooth hfp`; CarPlay stays.
  - Door: profile → learned → every door. A vote needs exactly one resident non-stale `person.*` home edge paired with
    exactly one door's manual open (edge ≤ 120 s before the open, or open ≤ 30 s before the edge); a second resident or a
    second door retracts it. Learned at ≥ 2 votes and ≥ 80 % of the last 10.
  - Android car BT: names connected at voted arrivals become candidates; one binds only when it was never connected in
    an hourly home sample and absent in ≥ 3.
- **Security form:** an "<name>'s iPhone" pick (iCloud3 iPhones, joined through the device identifier
  `("icloud3", ic3_devicename)`; the file is read in the executor) above the allowlist for residents with no phone; no
  default; a pick writes the person's profile through `merge_profile_save` with the People step's validation. The
  description lists one line per resident (`garage_people_summary`). In-car entities, confirm entities, required
  evidence and the turn-on tick moved to the collapsed **Garage: advanced** section (same option keys). The tick renders
  only when the calibrator reports `garage_open` = `off`; otherwise the first allowlist save is the opt-in.
- **People → garage overrides:** the section is retitled "Overrides (URA finds these)"; the step description shows the
  derived line (doors / phone / in-car with source, `garage_derived`). When URA has car-Bluetooth candidates, a one-tap
  "Add my car's Bluetooth" select lists them (plus "none"); a pick is appended to `car_bluetooth` through
  `merge_profile_save`. A value that is not a current candidate is ignored.
- **Training rows (§4.3):** the calibrator's Store load runs a one-time migration `a2dp_in_car_v1` that drops
  `garage_open` episodes and misses whose `in_car` was ever `on` (rows never recorded the raw reading, so A2DP and
  CarPlay rows cannot be told apart; expected 0 at both houses). Logged at INFO with the count, 0 included; the marker is
  persisted in the Store payload, so it never runs twice. `lr_table` is cleared when rows drop, re-derived at register.
- **Status + pages:** each allowlisted person is `ready`, `asks first: <reason>` or `cannot: <reason>`. A reason with a
  phone-side fix pages once per person per reason per 7 days, persisted in the Store (no page while no door is
  configured). Zero-fire trip-wires: ≥ 3 paired arrivals in 7 days with no door vote (2+ doors) or no in-car `on`.
- **Published:** `sensor.ura_security_armed_state` attribute `garage_auto_open_setup` (unrecorded). First publisher of
  garage controller state; README v5.109.2's "snapshot" claim corrected.

## Knobs (all rung 1, `const.py`)
`GARAGE_PHONE_OS_NAMES` {iOS, Android} · `GARAGE_PHONE_GPS_FRESHEST_ENABLED` True (False = home-first) ·
`GARAGE_ICLOUD3_PHONE_TYPES` {iphone} · `GARAGE_IN_CAR_APP_SENSOR_KEYS` (empty = no derived in-car) ·
`GARAGE_LOCATION_PERMISSION_KEY` / `_OK` · `GARAGE_PHONE_STALE_D` 3 · `GARAGE_PAIR_EDGE_BEFORE_OPEN_S` 120 /
`GARAGE_PAIR_OPEN_BEFORE_EDGE_S` 30 (named from existing literals, values unchanged) · `GARAGE_DOOR_LEARN_MIN` 2 (0 =
off) / `_SHARE` 0.8 / `_KEEP` 10 · `GARAGE_CAR_BT_LEARN_MIN` 2 (0 = off) · `GARAGE_CAR_BT_CONTRAST_MIN` 3 ·
`GARAGE_CAR_BT_CONTRAST_SAMPLE_S` 3600 · `GARAGE_CAR_BT_ARRIVAL_WINDOW_S` 300 · `GARAGE_SETUP_PAGE_D` 7. The operator's
override is the People profile (rung 2).

## Tests
New: `quality/tests/test_garage_one_step_derive.py` (28), `quality/tests/test_garage_one_step_form.py` (22, incl.
`test_tick_only_when_off` x6 states + `test_tick_shown_when_off`). Added: 4 overrides / car-BT pick tests in
`test_garage_completion_form.py`, 2 migration tests in `test_decision_calibration.py`. Changed:
`test_arrival_approach.py` (rig gains mobile_app entries; `test_in_car_on_states_exclude_bluetooth_profiles`; explicit
`phone_trackers` replaces), Security-form fakes in `test_sc_lock_exclude_options.py`, `test_sc_garage_lockout.py`,
`test_garage_auto_open_d4.py`, `test_garage_completion.py` (description placeholders, advanced section), layer-guard
allowlist (-2 rows moved into `garage_derive`, +1 form row; total 257).

## Live criteria
**Madrone**
- After the allowlist save, `garage_auto_open_setup` lists Oji, Ezinne, Jaya, Ziri. Oji's `phones` =
  `device_tracker.phalanxiphone15promaxcflare` only (no iPad, no Mac); `in_car` = his audio-output sensor.
- Oji's `phone_gps` reads `far` / `approach` on a drive while the iPad reads `home` (calibrator `garage_open` row).
- Ezinne: phone `zinny_s_iphone_15` "(via Ezinne's HA login)"; `asks first: Audio Output off on the phone`; one page.
- Jaya / Ziri: the Security step shows "Jaya's iPhone" / "Ziri's iPhone" picks above the allowlist; after the pick
  `asks first: no in-car (install the HA app)`, one page each; after the app is installed their audio-output sensor
  appears in `in_car`.
- After 2 paired arrivals each resident's `doors` = the konnected cover, `doors_source` = `learned`.
- A restart sends no repeat setup page (Store `setup_paged`).
- Log line `a2dp_in_car_v1 migration dropped N garage_open row(s)` once after the restart: expected N = 0; the Store
  `universal_room_automation.decision_calibration` carries `"migrations": ["a2dp_in_car_v1"]` after the next save.
- Security step: no turn-on tick in "Garage: advanced" (garage_open is not `off`).
- People → a resident → "Overrides (URA finds these)"; the description shows the derived line.

**Wigton**
- Security step says no resident problem pages while no garage door is configured (none sent).
- Omonele's line: phone `omonele_android`, in-car `android_auto`, `car BT not set` health; BT candidates empty.
- Oji `cannot: phone location off`; Chienye, Kelechi, GrandmaJ `cannot: no phone` (shown, not paged without a door).

## Not done
- **iCloud3 tracker on `person.*`** (forbidden by the plan) is still kept as a GPS tracker if present; only
  `mobile_app` trackers are OS-filtered.
- BT names at an arrival are read at the vote (the car is still connected for edge-before-open); there is no 300 s
  look-back buffer (`GARAGE_CAR_BT_ARRIVAL_WINDOW_S` is used as the "not arriving" guard for home samples).
- The People derived line is shown once in the step description, not under each field (HA field descriptions are
  static translations).
- Paged here as parked by the plan: recorder door seed, speed-gated A2DP, the URA in-car switch.
