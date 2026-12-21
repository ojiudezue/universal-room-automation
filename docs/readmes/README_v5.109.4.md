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
  - Phones: explicit profile `phone_trackers` (verbatim; it now REPLACES the derived set, was additive; a picked
    mobile_app phone brings its app sensors). Else `mobile_app` trackers on the HA person whose config entry `os_name`
    is iOS / Android. A phone only logged in as the person's HA user is NOT theirs: it is offered as a one-tap pick
    (review fix-up, D-HIGH-1). A phone is kept while its last location report (`last_reported`) is within 3 days
    (sticky in the Store); a report stamped within 300 s of URA's start is a restored state of unknown age. Other GPS
    platforms on the HA person are kept as before. (`person_ids.person_state_for_user_id` was extracted from the
    arrester and NM lookups, both now call it.)
  - `phone_gps` = the freshest real reading among the phones (`_gps_newer_or_equal`, the person_coordinator rule).
  - In-car: profile → `CONF_PERSON_IN_CAR_ENTITIES` → app sensors on every phone-OS entry of the person (fix or not)
    by app key (HA unique_id suffix rule): `iphone-audio-output`, `activity`, `android_auto`, `detected_activity`;
    `bluetooth_connection` only once a car-BT name is set in the profile. A disabled one is a health item.
  - `GARAGE_IN_CAR_ON_STATES` no longer contains `bluetooth a2dp` / `bluetooth hfp`; CarPlay stays.
  - Door: profile → learned → every door. A vote needs exactly one resident non-stale `person.*` home edge paired with
    exactly one door's manual open (edge ≤ 120 s before the open, or open ≤ 30 s before the edge), decided once that
    120 s window has closed; a second resident, a stale edge of anyone, or a second door in the window = no vote.
    Learned at ≥ 3 votes and ≥ 80 % of the last 10.
  - Android car BT: pick only. Names connected at ≥ 2 voted arrivals in the last 30 days are offered on People; none
    binds on its own.
- **Security form:** a "<name>'s phone" pick (phones on the person's HA login, then iCloud3 iPhones joined through the
  device identifier
  `("icloud3", ic3_devicename)`, the file read in the executor; never a tracker on another person) above the allowlist for residents with no phone; no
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
  phone-side fix pages HIGH once per person per reason per 7 days, persisted in the Store and stamped only after the
  send (no page while no door is configured, in the first 600 s of ticks, or for a person the producer has not resolved
  yet: shown `pending`). Zero-fire trip-wires: ≥ 3 paired arrivals in 7 days with no door vote (2+ doors) or no in-car `on`.
- **Published:** `sensor.ura_security_armed_state` attribute `garage_auto_open_setup` (unrecorded). First publisher of
  garage controller state; README v5.109.2's "snapshot" claim corrected.

## Knobs (all rung 1, `const.py`)
`GARAGE_PHONE_OS_NAMES` {iOS, Android} · `GARAGE_PHONE_GPS_FRESHEST_ENABLED` True (False = home-first) ·
`GARAGE_ICLOUD3_PHONE_TYPES` {iphone} · `GARAGE_IN_CAR_APP_SENSOR_KEYS` (empty = no derived in-car) ·
`GARAGE_LOCATION_PERMISSION_KEY` / `_OK` · `GARAGE_PHONE_STALE_D` 3 · `GARAGE_PAIR_EDGE_BEFORE_OPEN_S` 120 /
`GARAGE_PAIR_OPEN_BEFORE_EDGE_S` 30 (named from existing literals, values unchanged) · `GARAGE_DOOR_LEARN_MIN` 3 (0 =
off) / `_SHARE` 0.8 / `_KEEP` 10 · `GARAGE_CAR_BT_LEARN_MIN` 2 (0 = no candidates) · `GARAGE_CAR_BT_CANDIDATE_DECAY_D` 30 ·
`GARAGE_PHONE_FIX_BOOT_GRACE_S` 300 · `GARAGE_SETUP_PAGE_BOOT_GRACE_S` 600 ·
`GARAGE_SETUP_PAGE_D` 7. The operator's
override is the People profile (rung 2).

## Tests
New: `quality/tests/test_garage_one_step_derive.py` (42), `quality/tests/test_garage_one_step_form.py` (30, incl.
`test_tick_only_when_off` x6 states + `test_tick_shown_when_off`). Added: 4 overrides / car-BT pick tests in
`test_garage_completion_form.py`, 2 migration tests in `test_decision_calibration.py`. Changed:
`test_arrival_approach.py` (rig gains mobile_app entries; `test_in_car_on_states_exclude_bluetooth_profiles`; explicit
`phone_trackers` replaces), Security-form fakes in `test_sc_lock_exclude_options.py`, `test_sc_garage_lockout.py`,
`test_garage_auto_open_d4.py`, `test_garage_completion.py` (description placeholders, advanced section), layer-guard
allowlist (-2 rows moved into `garage_derive`, +1 form row, +1 `trackers_on_any_person`; total 258). `_lockout_harness.FakeState` gains `last_reported`.

## Live criteria
**Madrone**
- After the allowlist save, `garage_auto_open_setup` lists Oji, Ezinne, Jaya, Ziri. Oji's `phones` =
  `device_tracker.phalanxiphone15promaxcflare` only (no iPad, no Mac); `in_car` = his audio-output sensor.
- Oji's `phone_gps` reads `far` / `approach` on a drive while the iPad reads `home` (calibrator `garage_open` row).
- Vulpo `e8418d` (iOS, on Oji's login, on no person) is NOT in Oji's `phones` and its CarPlay is not in his `in_car`.
- Ezinne: `cannot: pick their phone` until "Ezinne's phone" is picked (`zinny_s_iphone_15`, on her login) in the same
  save; then `asks first: Audio Output off on the phone`; one HIGH page.
- Jaya / Ziri: the Security step shows "Jaya's phone" / "Ziri's phone" picks above the allowlist; after the pick
  `asks first: no in-car (install the HA app)`, one page each; after the app is installed their audio-output sensor
  appears in `in_car`.
- After 3 paired, unambiguous arrivals each resident's `doors` = the konnected cover, `doors_source` = `learned`.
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
- BT names at an arrival are read when the vote is decided (window close); no look-back buffer.
- The People derived line is shown once in the step description, not under each field (HA field descriptions are
  static translations).
- Paged here as parked by the plan: recorder door seed, speed-gated A2DP, the URA in-car switch.

## Review fix-up (reviews A / B / D, `docs/reviews/code-review/v5.109.4_review_{A,B,D}.md`)
| Finding | Fix |
|---|---|
| D-HIGH-1 / D-MED-1 login phone used as the person's | login-only phones (incl. the Android wall tablets) are `login_candidates`, offered as the Security "<name>'s phone" pick; never derived, never in-car until picked |
| A-1 / B-M3 fix = "has lat/lon" | fix time = `last_reported` (HA core: bumped on every report); within `GARAGE_PHONE_FIX_BOOT_GRACE_S` of the producer's start = unknown age; sticky expiry and "phone location off" now reachable |
| A-2 / B-M2 false "no phone" page | unresolved person = `pending`, never paged; `GARAGE_SETUP_PAGE_BOOT_GRACE_S` 600; stamp only after a send |
| B-M1 save after failed load | `_save_soon` returns when `_store_ok` is False |
| A-3 / A-4 / D-MED-2 car-BT auto-bind | pick only; contrast sampling removed; candidates decay after 30 days |
| D-MED-3 wrong door after 2 mis-pairs | MIN 3; a vote is decided only after the 120 s window closes (a cast vote is final, a restart can only drop a pending one, so no retraction has to be persisted); any stale edge in the window = no vote |
| A-5 / A-6 / A-7 / D-LOW-1 | unconfigured set door = `cannot`; disabled permission sensor = unknown; "(set)" on picked phones; picks exclude trackers on any person |
| B-L1..L5 | vote clock seeded from the Store; stale pick labels popped; `derived()` a pure read and rows copy it; per-entry registry index; migration marker saved at 0 |
| B-L6 MEDIUM reaches no channel | setup pages are HIGH (HVAC state-of-play S10 entry: companion is HIGH+). Live NM routing not re-read (HA MCP down) |

### Operator steps per person (Madrone, framing G, after the fix-up)
- **Oji:** 1 (tick, save). Phone and CarPlay derived. Two doors: prompts until 3 learned arrivals.
- **Ezinne:** 1 save with 2 taps (tick + pick her login phone). Phone side: enable Audio Output, location Always.
- **Jaya / Ziri:** 1 save with 2 taps (tick + iCloud3 pick). Prompt-only until the HA app is installed on their own
  login with Audio Output on (4 phone steps each).
- Non-CarPlay cars never auto-open (A2DP removed); a car-BT name is a People pick.
