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
  evidence and the turn-on tick moved to the collapsed **Garage: advanced** section (same option keys).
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
New: `quality/tests/test_garage_one_step_derive.py` (28), `quality/tests/test_garage_one_step_form.py` (15). Changed:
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
- Count `garage_open` calibrator rows with `in_car=on` sourced from A2DP: expected 0 (allowlist was empty).

**Wigton**
- Security step says no resident problem pages while no garage door is configured (none sent).
- Omonele's line: phone `omonele_android`, in-car `android_auto`, `car BT not set` health; BT candidates empty.
- Oji `cannot: phone location off`; Chienye, Kelechi, GrandmaJ `cannot: no phone` (shown, not paged without a door).

## Not done
- **D2.1 "tick only when `garage_open` is off"**: the turn-on tick moved into the advanced section but still renders
  every time; reading the calibrator's off state from the form was not built (plan test `test_tick_only_when_off` not
  written). Tracked on the card.
- **D2.3 People → My garage retitle** ("Overrides (URA finds these)", derived value per field, one-tap car-BT candidate
  pick): not built; candidates show in the published attribute only.
- **Training-row drop (§4.3):** no code drops A2DP-sourced `garage_open` rows; expected count is 0 (allowlist empty at
  both houses). Count it live (above); if non-zero, card a drop.
- **iCloud3 tracker on `person.*`** (forbidden by the plan) is still kept as a GPS tracker if present; only
  `mobile_app` trackers are OS-filtered.
- BT names at an arrival are read at the vote (the car is still connected for edge-before-open); there is no 300 s
  look-back buffer (`GARAGE_CAR_BT_ARRIVAL_WINDOW_S` is used as the "not arriving" guard for home samples).
- Paged here as parked by the plan: recorder door seed, speed-gated A2DP, the URA in-car switch.
