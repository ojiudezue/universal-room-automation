# v5.109.2 — Garage arc completion: exterior-only vehicle evidence, per-person doors, early open without a Bluetooth wait, shut-by daily close

**Cards:** GARAGE-ARRIVE-DEPART-AUTO-1 (Tier 3, completion cycle); GARAGE-CLOSE-BY-TIME-1 folded in.
**Plan:** `docs/planning/PLANNING_garage_arc_completion.md` rev 2 (+ §13 build corrections). Probe:
`docs/planning/AUDIT_garage_completion_b0.md` (read-only, 2026-12-20 18:44-19:10). Design of record still
`PLANNING_garage_arrive_depart.md` (INV-G1..G6 unchanged). Branch `garage-completion` from develop 11ad53fd5.

## Why

Operator 2026-12-20: "done without sharding and done well"; the evidence should not need the BLE "wait a second" "or the
magic evaporates"; "if it's in the garage then it didn't need opening"; Omonele (Wigton): garage shut by a set time daily.
v5.109.0 shipped the machinery but (plan §1.3): interior room-camera vehicle legs fed the OPEN score; both doors opened
for one arrival once two doors are configured; iCloud3 was skipped although it is Jaya's and Ziri's only phone location;
a parked car in front of a laser blocked every close; the allowlist gated SCORING, so no episodes existed while it was
empty; no household "shut by" rule existed.

## B0 gate outcomes (copied from the probe, not re-run)

| Gate | Outcome | Numbers |
|---|---|---|
| B2a un-skip iCloud3 | **GO** | phone decision ≥ 15 s before the manual open: HA-app trackers only 5/27 = 19 %; app + iCloud3 18/27 = 67 % (+48 points, gate asks +10). Jaya 0/7 → 4/7, Ziri 0/13 → 9/13. Oji/Ezinne iCloud3 mirrors the app (median separation 0.0 m) → one evidence source. |
| T2 inputs | ≤ 500 m path built, scheduler stays parked | after the in-car gate: 0 rings in 7.29 d (zero false, zero true) — the in-car gate is the binding constraint. Speed gate only: ≤ 500 m 14 rings / 0 false; 1-1.5 km 16 rings / 1 false. |
| B2g iOS passive zones | **NOT EVALUATED** | no passive zone exists and none can be added read-only; needs an operator live test (see Live). The lever (profile trackers + GPS legs) is built either way. |
| In-car on-states | finding 3 | `bluetooth a2dp` / `bluetooth hfp` were missing from `GARAGE_IN_CAR_ON_STATES`; added. |

## What

### B1 — vehicle evidence split (INV-C1, INV-C6)
- `door_inputs(door)` now carries two vehicle lists. **garage_vehicle** = legs of the garage room's own cameras plus any
  "vehicle detected" entity on the cover's registry device (ratgdo laser) — close safety and entry confirmation only.
  **exterior_vehicle** = legs of the door's approach cameras (`CONF_GARAGE_APPROACH_CAMERAS`, new CM Security sub-step
  "Garage cameras", one field per configured door), accepted only when the camera, after `CameraResolver` sibling matching,
  is on the INTEGRATION entry's `CONF_PERIMETER_CAMERAS`, is in no room's `CONF_ROOM_CAMERAS`, and its own area is not a
  configured door's garage area (B0 found `camera.garage_b_2` perimeter-listed yet inside the garage). Rejections are
  logged once at WARNING and shown in `garage_auto_rejected_approach_cameras`.
- The producer's `exterior_vehicle` signal (renamed from `camera_vehicle`) reads only the exterior list. A stored
  required-signals value still naming the legacy key fails closed and pages once a day (`garage_auto:legacy_required`);
  the Security form strips it on save and no longer offers it.
- INV-G3(d) is edge-only: a garage-vehicle entity blocks a close only for `GARAGE_VEHICLE_CLEAR_S` (20 s) after an
  on/off edge (`vehicle_edge:<eid>`); steady `on` for hours never blocks.

### B2 — early open without a Bluetooth wait (INV-C2, INV-C4, INV-C5)
- **People → My garage** (new section): `garage_doors` (binding; unset = scored and promptable on every door, auto-open
  only with exactly ONE effective door), `in_car_entities`, `car_bluetooth` (names/addresses matched as substrings of the
  phone's `connected_paired_devices`; empty list = a BT sensor never reads in-car), `phone_trackers` (registry platform
  must be `icloud3` or `mobile_app`; validated on save AND in the producer; iCloud3 mirrors of an app tracker already in the
  set are dropped). HA `person.*` tracker lists are not touched. The v9 hand map (`scripts/ura_v9/house.py`
  `places_tracker_person`) can later be derived from this field.
- `GARAGE_GPS_SKIPPED_PLATFORMS` is empty (T1): iCloud3 counts as GPS.
- The producer scores **every resident** (`security_lock_regime.is_resident`: a `person.*` not in the lockout excluded
  list) with ≥ 1 GPS tracker. Acting still requires the allowlist, the effective binding and INV-C2.
- One open per arrival across doors: the once-per-ring key is `person|episode_hint` (auto, prompt-Yes and the fail-safe);
  a persisted per-person `last_open_person` blocks a second open for `AUTO_OPEN_EPISODE_MAX_S` on any door across a
  restart (`recent_open_person`); a not-sent open un-stamps it. "I'm arriving" with two effective doors sends one message
  with one button per door (`choose_door`).
- Lead measurement: door-open → first entry evidence (confirm entity, garage-vehicle edge, or the home edge if it came
  first) per open, 7-day window, decision-log `garage_open_lead`; trip-wire `garage_auto:tripwire_lead` pages when the
  share of opens with lead ≥ 0 falls below `GARAGE_LEAD_TARGET_SHARE` 0.6 with ≥ 3 opens (T11).
- `garage_auto_open_threshold_source` shows which threshold is in effect: `operator_min_confidence` (the
  `CONF_GARAGE_OPEN_MIN_CONFIDENCE` override still wins), `calibrator`, or `default`.

### B3 — shut-by daily close (INV-C3)
- `CONF_GARAGE_SHUT_BY_TIME` ("HH:MM", blank at both houses, T5) on the Security form and as the "Garage Shut-By Time"
  time entity (reload-suppressed; re-armed on the 30 s tick). At the time, every OPEN door gets
  `request_close(D, "schedule")` with `alert=False`: INV-G3/G4/G6 apply, observation mode logs only. Once per local day
  (persisted `Store`), retries on the tick for `GARAGE_SHUT_BY_RETRY_WINDOW_MIN` 60, alerts once per door per day after
  `GARAGE_SHUT_BY_ALERT_AFTER_MIN` 15 with a Close action, never re-closes a door opened after the run, restart catch-up only
  inside the window, store failure = schedule off, silent-timer trip-wire. Independent of `switch.ura_security_garage_auto_close`
  (T4, T13).

### I0 — operator turn-on (T12)
- Security form toggle "Garage auto-open: turn on now" → `DecisionCalibrator.accept_default("garage_open", 0.80, now)`
  (OPERATOR_ACCEPTED from any state; never called from setup/boot) and `garage_auto_open_accepted_at` in CM options.
  An `arrival_nb_v2` ledger hash reset carries the accepted point over. Calibrator `STORE_VERSION` untouched.

### Knobs (rung)
`CONF_GARAGE_APPROACH_CAMERAS` (2, per door) · `GARAGE_IN_BAY_VEHICLE_ENTITY_NAMES` {"vehicle detected"} (1) ·
`GARAGE_GPS_SKIPPED_PLATFORMS` ∅ (1; `{"icloud3"}` restores the skip) · profile `garage_doors` / `in_car_entities` /
`car_bluetooth` / `phone_trackers` (2, People) · `GARAGE_PROFILE_TRACKER_PLATFORMS` {icloud3, mobile_app} (1) ·
`GARAGE_OPEN_DEFAULT_THRESHOLD` 0.80 (1) · `GARAGE_LEAD_TARGET_SHARE` 0.6 / `GARAGE_LEAD_WINDOW_D` 7 (1) ·
`CONF_GARAGE_SHUT_BY_TIME` blank (3, time entity + form) · `GARAGE_SHUT_BY_RETRY_WINDOW_MIN` 60 /
`GARAGE_SHUT_BY_ALERT_AFTER_MIN` 15 (1) · reused: `GARAGE_VEHICLE_CLEAR_S` 20, `SECURITY_LOCK_RETRY_CAP` 3,
`AUTO_OPEN_EPISODE_MAX_S` 900, `GARAGE_TRIPWIRE_MIN_ARRIVALS` 3.

## Tests
Cycle files: `quality/tests/test_garage_completion.py` (47), `test_garage_completion_form.py` (5); edited
`test_arrival_approach.py`, `test_garage_auto_d1_d2.py`, `test_garage_auto_open_d4.py`, `test_part2_ec_hc_writeback.py`.
Cycle + direct siblings: 214 passed. Cycle + all files touching changed modules (19 files): 1118 passed, 2 skipped.
Per-site mutation drills: 65 sites, every one RED on neuter except the `_schedule_try` `already_*` row (unreachable by
construction, defensive; recorded in plan §13). Full suite: validator (name-diff).

## Known limits / not done
- **B2g** iOS passive-zone wake not evaluated (operator live test). **T2** scheduler path parked (plan §9).
- `accept_default` is reachable only from the Security form; nothing opts in at boot (by design, coordinator note 1).
- Dashboards untouched this cycle; the v9 tracker→person hand map is not yet derived from `phone_trackers`.
- The `_schedule_try` `already_*` outcome row is defensive only.

## Live (post-deploy)
- Security form shows the Garage cameras sub-step with one field per door; saving an approach camera that is a room
  camera / not perimeter / in a garage area lands in `garage_auto_rejected_approach_cameras` with a WARNING.
- `arrival_exterior_vehicle_sources` is empty until approach cameras are set; `garage_auto_vehicle_sources` lists the
  garage room cameras (and a laser where fitted).
- People → My garage renders for every tracked person; Jaya/Ziri `phone_trackers` = their iCloud3 trackers; the producer's
  `phone_gps` group exists for all four residents (snapshot).
- Turn-on toggle → calibrator `garage_open` state `operator_accepted`, `garage_auto_open_threshold_source` = `calibrator`
  (0.80) unless the override is set.
- Shut-by blank: no timer armed (`garage_shut_by_time` blank in snapshot). Setting it arms one local daily timer.
- B2g: operator adds one passive iOS zone ~500 m out and drives in; the app's `last_update_trigger` shows a region
  trigger within the crossing → GO, else iOS zones are dropped and T11 restated.
