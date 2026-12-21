# PLANNING: garage moving-car signal (arrival / departure confirmation, multi-car garages)

**Card:** GARAGE-ARRIVE-DEPART-AUTO-1 (fields `operator_2026_12_21_in_garage_car`, `in_garage_car_design_2026_12_21`,
`frigate_car_tracking_2026_12_21`). **Base:** `release-v5.109.3`. **Status:** rev 2, after the plan review
`docs/reviews/code-review/PLAN_garage_car_count_review.md` (FIX-IN-PLAN: 2 HIGH, 6 MEDIUM, 3 LOW, all addressed in §11).
Not built.

Operator (verbatim, 2026-12-21): "In the garage code it's use is like the ratgdo. It's a free confirmation sensor that
the car did arrive. Or that it left (closes). We should be able to use that signal if it exists in a house. But we want
to be able to handle 2-3 car garages when one car leaves and the other(s) remains." And: "Build the car-count design.
Feels like you can do this in parallel not serial."

## 0. What changed from rev 1, and why

Rev 1 modelled a parked-car LEVEL (N cars, so N to N-1 means one left). That is refuted live. A still from
`camera.garage_a_2` at 03:31 on 12-21 shows two cars parked, while `sensor.garage_a_garage_a_car_count` = 0 and
`..._car_active_count` = 0 after the 03:27 Frigate restart. Frigate does not pick up a parked car that has not moved.
Garage B is storage with no car.

Rev 2 keys on a **moving car seen in the garage**. Parked cars are invisible to the signal, so a 2-3 car garage costs
nothing extra: only the car that moves shows up. "Seen" means a count or active count above its level at the open.
"Gone" means its track ended and the counts fell back to that level.

**Parallel tracks (none waits on another):**
- **H** (done 2026-12-21 03:27): Frigate 2 tracks `car` on `garage_a` / `garage_b`.
- **C**: the operator PICK in §6 (car-only field, recommended, or the room camera).
- **B**: build D1 + D2.
- **P0**: one-shot probe once real drive-ins and drive-outs exist (§7). It tunes the knobs and does not block the build.

## 1. Institutional context verified

**Docs read completely this rev:** `docs/Coordinator/PRESENCE_ARCHITECTURE_STATE_OF_PLAY.md` (all 1268 lines) and
`docs/architecture/SENSOR_FLEET_CLASSES.md`. Applied from them:
- DEAD INPUT HOLDS (operator 2026-11-14), the S1/S2 stream-health rules, the 900 s cap and the `SIGNAL_PERSON_SIGHTING`
  row (F4, display only, rebound on a `CONF_ROOM_CAMERAS` edit) all apply to the §6 PICK.
- Fleet rule 3 (class by capability) applies to the §6 still-holder note.
- §10 ledger items #15 (an entity name does not identify a room) and #41 (device-level liveness) shape the resolver and
  §6. Nothing here re-asserts a ledger claim.

**Also read:**
- `security_garage_auto.py`: `door_inputs` 500-565, `approach_cameras` / `_exterior_vehicle_legs` 586-677,
  `close_blockers` 718-785, `_on_door_state` 1125-1158, D2 1160-1252, `_maybe_empty_close` 1639-1662,
  `_after_open` / `_watch_entry` / lead watch / `note_manual_open` / `note_home_edge` 2593-2872.
- `camera_resolver.py` 275-291 and 1795-1894.
- `decision_calibration.note_outcome` 1080-1104.
- `person_sighting.py:367`, `config_flow.py:9224-9253` (approach-camera step).
- Frigate's `sensor.py` / `__init__.py` on the HA host.
- Manual §5.5, `PLANNING_garage_arc_completion.md` (INV-C1..C6, INV-G1..G6), `README_v5.109.2.md`.

| Piece | Verdict | Evidence |
|---|---|---|
| Per-door evidence container | REUSE `_DoorInputs` (add slots) | `security_garage_auto.py:144-151` |
| Close safety gate | REUSE `close_blockers` INV-G3 (a)-(e); add one capped moving-car rule (D1) | `:718-785` |
| Departure binding + close path | REUSE `_depart_pending`, `_depart_due_unsubs`, `async_run_departures`, `request_close` | `:1194-1252` |
| Arrival label | REUSE `_note_arrival` (idempotent, returns if `arrival_at` is set, `:2735-2740`) and calibrator `entry` (a flag, not a count: `ep["entry_seen"] = True`, `decision_calibration.py:1100-1104`) | MEDIUM-4 resolved: a second call cannot double-weight |
| Arrival evidence for a manual open | REUSE `AutoOpen._home_edges` (resident home edge, the `note_manual_open` window `:2853-2859`) + the URA auto-open lead watch | `:2685-2745, 2861-2872` |
| Per-door car cameras | **BUILD** the derivation `derive_car_cameras` (§5a). `CONF_GARAGE_CAR_CAMERAS` = {door: [camera.*]} is an OPTIONAL override in an Advanced section (operator 2026-12-21: no required setup fields) | override REUSES the shape of `CONF_GARAGE_APPROACH_CAMERAS` (`const.py:4657`, `config_flow.py:9224-9253`). grep `CAR_CAMERAS` in `const.py` / `config_flow.py`: none |
| Door area | REUSE `GarageAutoController._door_area` -> `camera_resolver.resolve_area_id_for_entity` (entity area, else device area) | `security_garage_auto.py:491-498` |
| Derivation module | ADJACENT, not reused: one-step D1 `garage_derive.derive_person_inputs` derives PER-PERSON inputs (phones, in-car, doors) and has no camera field (`PLANNING_garage_one_step_turn_on.md:262-280`). Its conventions are reused (INV-O1 explicit wins; a per-value `source`; health items), its function is not | §5a seam |
| Car sensor resolver | **BUILD** `CameraResolver.car_sensors_for_camera(cam)` -> (total, active) | grep `sensor_object_count`, `car_count` in the integration: none. `_VEHICLE_SUFFIXES` (`camera_resolver.py:275-279`) do not match Frigate's `*_car_occupancy`, so a Frigate camera contributes no vehicle leg today |
| Moving-car episode tracker | **BUILD** (small, in `security_garage_auto.py`) | no episode/baseline tracker for a count in the module |

**Frigate identity, verified on the host (not modelled):**
- The total count is `unique_id = f"{entry_id}:sensor_object_count:{name}_{obj}"`. The active (moving) count is
  `...:sensor_active_object_count:...`. The binary occupancy is `...:occupancy_sensor:...`.
- Cameras AND zones use this scheme, but a zone sits on its own device (live: `sensor.doorbell_lite_property_car_count`).
- Live garage entities (registry, 2026-12-21): `sensor.garage_a_garage_a_car_count` (`sensor_object_count:garage_a_car`)
  and `..._car_active_count` (`sensor_active_object_count:garage_a_car`) sit on device `7c45bd09`, the same device as
  `camera.garage_a_2` (identifier `frigate ...:garage_a`, area `garage_a`). Garage B is the same shape on `590cae75`.

**Resolver rule:** the camera entity resolves to its device (`resolve_entity_to_device_id`, `camera_resolver.py:933`).
On that device, take entities with `platform == "frigate"`, domain `sensor`, and unique_id segment 1 in
{`sensor_object_count`, `sensor_active_object_count`}. Segment 2 must equal `<cam>_car`, where `<cam>` is the camera
entity's own unique_id segment 2 (`camera:garage_a` gives `garage_a`). No entity_id is parsed.

## 2. Falsifiable invariant

**INV-MC.** It has three parts.

**(a) A car signal never reaches an open.**
- No state change of a resolved car sensor and no episode event reaches `open_cover`.
- The only emitter is `_fire_open` -> `_issue_garage_command(..., "open_cover")` (`:2567`). Nothing in D1/D2 calls
  `_fire_open`, `async_consider`, or the arrival producer score.
- Its only effect on the open model is the calibrator `entry` flag of an already-acted episode (label only, idempotent).
- Falsify: any call chain from the episode tracker to `_fire_open`.

**(b) A car-signal close only goes out when every blocker is clear.**
- A close requested through a car-signal binding is sent only through `request_close` with `close_blockers(door)`
  empty at send time.
- It never goes out while an occupancy input is on or recent, the room is occupied, an input is dead or quarantined,
  a garage vehicle leg changed within 20 s, a moving car is active (D1 rule), the door is unhealthy, or a non-manual
  hold-off holds.
- A **manual** hold-off is waived only by a CORROBORATED car departure (§5 D2).
- Falsify, with legal values:
  - garage motion `on`, a car-signal binding due, and `close_cover` is sent;
  - manual open, nobody in the garage, a parked car re-detected for 40 s while a person walks past it (person input
    `on` inside the seen-to-gone span), and the manual hold-off is waived.

**(c) INV-C6 still holds.** A count or active count that has been steady for at least `GARAGE_VEHICLE_CLEAR_S` (20 s)
at any value never blocks a close. The one exception is the capped moving-car rule in D1, which is bounded at
`GARAGE_CAR_ACTIVE_BLOCK_MAX_S`.

## 3. Producer and consumer checks

**Producer:** Frigate's tracker on the in-garage camera.
- Health, measured live: Garage A reads 0 with two parked cars after a restart, so a level is not observable. A
  moving car is the only observable.
- Proxy flicker (14 d recorder, `doorbell_lite` / `g5_bullet`, read-only 2026-12-21): nonzero runs have p50 5-7 s and
  p90 41-78 s, and 42-45 % of changes revert within 30 s. So "gone" needs a hold (knob below).
- Fire check: the in-garage producer has fired 0 times (tracking started 03:27 today). D1 ships a zero-fire trip-wire.

**Identity model:** no person. The signal is not F3 (no crossing record) and not F4 (no person). It is vehicle evidence
read by one consumer, the garage door. §5.5 thresholds do not apply. Policy (never open, waiver only when corroborated)
lives in this consumer. Nothing throttles the producer.

**Consumers, all in `security_garage_auto.py`:**
1. The D1 capped moving-car blocker: close safety.
2. The arrival label `_note_arrival` / calibrator `entry`: training and the lead metric.
3. The D2 departure binding: close actuation, under (1) and the existing INV-G3.

Not consumers: census, F4 sightings, room occupancy, perimeter, house state, and the open score (INV-C1 strips these
cameras from approach legs, §5).

**Forward trace:** car sensor -> per-door episode -> {seen after an arrival-bound open: label; seen then gone after a
non-arrival open with the door open: `_depart_pending` -> tick -> `request_close` -> INV-G3/G4/G6 ->
`_issue_garage_command`}.

## 4. Site enumeration (reviewer D re-greps)

- `open_cover`: emitted only at `_fire_open` (`:2567`).
- `request_close` (`:811`) is the sole close entry.
- `_depart_pending`: written at `:1216`, popped at `:1137, 1244, 1250`, cleared at teardown `:417`.
- `_depart_due_unsubs`: keyed per person at `:1227-1233`, cleared at teardown `:418-425`.
- `garage_vehicle` readers: `close_blockers :766`, `_watch_entry :2659`, snapshot `:1746`; nothing outside the module.
- `departure=True` waiver: `close_blockers :780-785`; the only caller passing it is `async_run_departures :1248`.
- D2 changes three of these sites (`:1216`, `:1248`, the door-closed pop at `:1137`). D1 adds one rule inside
  `close_blockers`.

## 5. Deliverables

### 5a. Car cameras are derived, not configured

**Rule.** A door's car cameras = every enabled `camera.*` entity whose registry DEVICE has a Frigate car total count
(`sensor_object_count:<cam>_car` on the same device) AND whose area (entity area, else device area) equals the door's
area (`_door_area`), MINUS that door's designated approach cameras (`approach_cameras(door)`).
- **Override:** a non-empty `CONF_GARAGE_CAR_CAMERAS[door]` (Advanced section) is used verbatim, and no derivation
  runs (one-step INV-O1 "explicit wins").
- **Ambiguity rule.** If the derivation leaves more than one camera for a door and that door has no approach-camera
  designation, the door gets NO car signal and a health item "several cameras in <area>: mark the outside one as an
  approach camera". It is never guessed by name.
- **Re-resolve:** the same `GARAGE_INPUT_RESOLVE_TTL_S` cache as `door_inputs`.
- **Snapshot:** `garage_auto_car_sources[door] = {cameras, source: explicit|derived|none, health}`.

**Verified on the Madrone registries (read-only `ssh ha`, 2026-12-21):**

| Door | Door area (device) | Cameras in area with a Frigate car count on the device | Approach designated live | Result today |
|---|---|---|---|---|
| `cover.konnected_f0f5bd523b00_garage_door` (Garage A, GDO blaQ) | `garage_a` | `camera.garage_a_2`, `camera.doorbell_lite` | none (`garage_approach_cameras` absent from every URA entry) | **ambiguous -> no signal + health item** |
| `cover.ratgdov25i_dbfe2a_door` (Garage B) | `garage_b` | `camera.garage_b_2` | none | `camera.garage_b_2` |

- The Protect channels in both areas (`camera.garage_*_resolution_channel`, `camera.doorbell_lite_*`) have no Frigate
  car count, so they are excluded.
- **The expected result (garage_a_2 for Garage A) needs one existing setting:** `camera.doorbell_lite` as Garage A's
  approach camera. That setting is the same one the approach-open score already needs, and it shipped with the
  approach-camera change in v5.109.3. With it set, Garage A derives `camera.garage_a_2`.
- No other config separates the two cameras: `door_groups` maps both to `garage_a`, and both are in `egress_cameras`.
- The ambiguity rule guarantees a mis-set house gets no signal, never the outdoor camera.

**Seam with the one-step build (both touch `security_garage_auto.py` in parallel):**
- The derivation lives in its own pure module `garage_car_cameras.py`. It is not in `garage_derive.py`, which the
  one-step build creates, so neither build edits the other's new file. Once both have landed, a follow-up may move it
  into `garage_derive.py`.
- Lines this build touches: `door_inputs` / `_exterior_vehicle_legs` 500-677, `close_blockers` 718-785,
  `_on_door_state` 1125-1158, D2 1194-1252, teardown 417-425, and `snapshot` 1734-1760 (adding keys through one helper
  call `self._car_snapshot()`).
- Lines the one-step build touches: `effective_doors` 1914, `note_manual_open` / `note_home_edge` 2853-2872,
  `_page_once` 1083, `_persist_payload`, and the auto-open `snapshot` 2938.
- Shared read: this build only READS `AutoOpen._home_edges` (§5 D2). If the one-step build renames or reshapes it,
  the second build to merge adapts that one read. The merge order is free, and the conflict surface is the controller
  `snapshot` dict (one line).
- Shared setup surface: the setup summary / health line for the car signal uses the one-step summary if it has
  landed; until then the health item is on the snapshot only.

### D1: car sensor producer, moving-car episode, capped moving-car blocker, arrival confirm

**Sources.** Car cameras per door come from §5a. They are not the garage room's `room_cameras` (§6 decided No). For
each camera, the resolver returns its total and active car sensors.
- Every car camera is removed from the door's approach legs (the same exclusion `_exterior_vehicle_legs` applies to a
  room's camera; INV-C1).
- New `_DoorInputs` slots: `car_total`, `car_active`.
- These sensors are NOT appended to `garage_vehicle`. The binary ratgdo laser stays there, edge-only and unchanged.

**Episode (RAM, one per door).**
- **Start.** An episode starts ONLY on a live door edge `closed`/`closing` -> `opening`/`open` (`_on_door_state`).
  Never at setup or boot: `_opened_at` is re-seeded from `last_changed` at boot (`:361`), and that seeding creates no
  episode. A restart with the door open therefore never binds.
- **Baseline.** At start, the baseline B = the current numeric value of each car sensor. A sensor reading
  `unknown`/`unavailable` has no baseline. **Its first numeric value seeds the baseline and is never an edge.**
- **Mid-episode dropout.** When any sensor goes `unknown`/`unavailable` mid-episode, it re-seeds the same way, and an
  open `seen` is cleared (fail toward no binding). This covers a Frigate restart with the door open: the counts read
  0 afterwards, which never becomes a "gone".
- **Seen.** Within `GARAGE_DEPART_BIND_S` of the start, any car sensor is above its baseline. Record `seen_at` and
  whether any occupancy input of the door's garage read `on` at any point between `seen_at` and the gone moment
  (`person_during_seen`).
- **Gone.** After seen, every car sensor is at or below its baseline, held `GARAGE_CAR_GONE_HOLD_S` with no rise in
  between.
- **End.** The episode ends at door `closed`, at gone plus its consumer step, or `GARAGE_DEPART_BIND_S` after start
  with no seen.
- **Several cameras per door.** The door is seen if any camera is seen. It is gone only when every camera is back to
  its baseline (LOW-2 resolved: no max/sum level).

**Capped moving-car blocker (MEDIUM-5 decision).**
- Rule: `close_blockers` adds `car_moving:<eid>` while an ACTIVE car sensor reads above 0 and its `last_changed` is
  under `GARAGE_CAR_ACTIVE_BLOCK_MAX_S` ago.
- The cap bounds a Frigate track stuck at active 1, so a stuck sensor cannot block forever (INV-C6 spirit).
- Only the active count is used. The total count is left out because a parked car re-detected by a person's motion
  would otherwise churn the blocker.
- Why include it at all: a slowly moving car keeps active at 1 for longer than the 20 s edge window, and the edge rule
  alone would miss it.

**Arrival confirm.** A seen inside `GARAGE_OPEN_REVERSAL_WINDOW_S` of a URA auto-open of that door calls
`_note_arrival(door, seen_at)` and calibrator `note_outcome(..., "entry")`. Both are idempotent with `_watch_entry`
(§1), so no dedupe code is needed. A test pins the idempotence anyway. Manual or remote arrivals get no label (the
calibrator scores only URA opens, as today).

**Trip-wire.** A door with resolved car sensors that saw ≥ `GARAGE_CAR_SILENT_MIN_OPENS` live open episodes and 0
seen in `GARAGE_CAR_SILENT_WINDOW_D` pages LOW `garage_car_signal_silent`.

**Snapshot attributes:** `garage_auto_car_sources`, `garage_auto_car_episode` (state, baseline, seen_at, gone_at,
person_during_seen).

**Acceptance**
- **Verify:** parked cars invisible (both counts 0 for 60 s) plus clear inputs plus dwell elapsed gives D1
  `empty_garage` SENT. Active 0 -> 1 five seconds before gives `car_moving:` and no send. Active stuck at 1 for longer
  than the cap gives SENT. This distinguishes a moving car, a stuck track and a parked car.
- **Verify:** a boot with the door open and the counts going `unknown` -> 0 creates no episode and no event. A Frigate
  restart mid-episode (1 -> unavailable -> 0) gives no gone.
- **Verify:** a URA auto-open followed by active 0 -> 1 gives exactly one `arrival_at`. A second label call is a no-op.
- **Test (`quality/tests/test_garage_moving_car.py`):**
  - `test_resolver_camera_device_only` (fixture: a zone count on another device AND a `_person` count on the same
    device, both rejected);
  - `test_parked_invisible_never_blocks`, `test_active_blocks_then_cap_releases`;
  - `test_boot_first_value_seeds_no_event`, `test_unavailable_midepisode_reseeds_no_gone`;
  - `test_seen_after_auto_open_labels_once`, `test_no_open_from_car_signal` (every open precondition otherwise met;
    `open_cover` never called);
  - `test_car_camera_excluded_from_approach_legs`;
  - `test_derive_car_cameras_madrone_fixture` (the §5a registry table as a fixture: Garage B gives `garage_b_2`;
    Garage A with no approach designation gives none plus a health item; with `doorbell_lite` designated it gives
    `garage_a_2`; Protect channels without a car count are excluded);
  - `test_override_wins`.
- **Live:** `garage_auto_car_sources` shows `camera.garage_b_2` (derived) for `cover.ratgdov25i_dbfe2a_door`. For
  `cover.konnected_f0f5bd523b00_garage_door` it shows `camera.garage_a_2` once `doorbell_lite` is designated as an
  approach camera, else `none` plus the health item. The next drive-in shows an
  episode with `seen_at`, and the decision ring shows `car_moving:` only around that drive.

### D2: car-signal departure binding (one car leaves, the others stay)

**Trigger.** An episode reaches **gone** while the door reads `open`, with no arrival evidence. Arrival evidence means
either:
- a URA auto-open of the door inside the reversal window, or
- a scored resident's home edge within `GARAGE_CAR_ARRIVAL_EDGE_S` of the episode start (`AutoOpen._home_edges`).

A gone with arrival evidence is a car that drove in and stopped (it turned invisible), so nothing happens.

**Binding.** Fields: `{persons: set(), sources: {"car"}, due, deadline, waive_manual}`.
- `due` = gone + `CONF_GARAGE_DEPART_CLOSE_S`.
- `deadline` = `due + GARAGE_DEPART_RETRY_S` (MEDIUM-2: a deadline can no longer precede its due).
- `waive_manual` = NOT `person_during_seen` AND the door's garage has at least one healthy occupancy input. This is the
  HIGH-2 corroboration: a car moved while no person was in the garage. With no healthy input there is no waiver.
- Timer key `car:<door>` in `_depart_due_unsubs` (MEDIUM-1). It is cancelled and popped together with
  `_depart_pending[door]` on door `closed` (`:1137`, which today pops only the pending entry) and at teardown (already
  clears the dict).

**Merge (either order, MEDIUM-1).** A phone binding (`_confirm_departure`) and a car binding on the same door merge
into one entry:
- `due` = min, `deadline` = max, sources and persons = union;
- `waive_manual` = phone present OR car-corroborated (the phone path keeps today's waiver, `:780-785`);
- the earlier timer stays, and the later one is not armed.

The phone path also adopts `deadline = max(edge + BIND, due + RETRY)`. Today `GARAGE_DEPART_CLOSE_S` (60) is far below
`BIND` (600), so this is byte-identical at defaults.

**Close.** `async_run_departures` passes `departure=pend["waive_manual"]` instead of `True` (`:1248`). Every other
blocker applies unchanged. An uncorroborated car binding respects a manual hold-off and, if it is still held at the
deadline, drops; D1 closes later as today.

**Marginal-benefit decisions:**
1. The empty-garage dwell is NOT shortened. D2 already covers the departure. It is parked, to be revisited if the
   decision ring shows D1 still waiting on dwell after car-confirmed departures.
2. A seen never closes on its own. Only seen-then-gone with the door open does.

**Acceptance**
- **Verify:**
  - 3 cars (2 parked and invisible), manual open, active 0 -> 1 -> 0, gone held, no person on, no home edge: SENT at
    gone + `depart_close_s` with `waive_manual` true; the 2 parked cars are irrelevant.
  - The same with a garage motion `on` during the move: waiver false, so the manual hold-off holds and nothing is sent
    before it expires.
  - The same with a resident home edge 30 s before the open: no binding (an arrival).
  - Gone with the door closed: nothing.
- **Verify:** a phone binding first and then a car binding, and the reverse order, each give one entry with the min
  due, the max deadline and the OR'd waiver. A departure 500 s after the open is still sent (the deadline is not
  expired).
- **Test:** `test_car_departure_binds_multi_car`, `test_waiver_needs_no_person_during_move`,
  `test_waiver_needs_healthy_input`, `test_gone_with_arrival_edge_no_binding`, `test_gone_door_closed_ignored`,
  `test_merge_phone_then_car`, `test_merge_car_then_phone`, `test_deadline_after_due`,
  `test_door_closed_cancels_car_timer`, `test_depart_close_s_zero_disables`.
- The INV-MC (b) tests drive `async_run_departures` -> `request_close`, never `close_blockers` alone (LOW-1).
- **Live:** the next Garage A single-car departure with the other EV parked shows a ring row with `reason=departure`,
  `sources=[car]` (plus `phone` if it merged) and SENT within gone + 60 s. Distinguishing check: a phone-only D2 row
  carries `sources=[phone]` and a later timestamp.

## 6. Operator decision (C track)

**PICK: make the garage cameras the garage rooms' cameras.**

- **Yes** means `camera.garage_a_2` / `garage_b_2` go into the rooms' `room_cameras`. Effects:
  1. Their person legs join the garage's close inputs and are marked still holders (`:540-549`), so the D1 dwell drops
     from 20 min (motion-only) to 5 min. A person crouched behind a parked car is out of the camera's view, and with
     motion-class inputs only that is exactly the still person the 20 min existed for (fleet rule 3: a camera holds a
     still person only where it can see).
  2. A dead camera blocks every URA close (`input_unavailable:`, `:744-747`). A Frigate restart (like 03:27)
     therefore pauses closes and, past the dwell, sends the ask-to-close notice. Separately, a dead room input is
     dropped from room fusion after 120 s (S1), and the zone tier holds its last level up to 900 s (DEAD INPUT HOLDS).
  3. F4 sightings start for the garage rooms (`person_sighting.py:367`, rebound on the options edit). They are display
     only, per the presence doc's `SIGNAL_PERSON_SIGHTING` row.
  4. The fused `binary_sensor.<room>_camera_person_detected` (`binary_sensor.py:1594`) and the comfort-fan veto's
     camera leg (`fan_veto.py:372`) read them.
  5. The car signal works through the room-camera route.
- **No** means the car signal comes only from the new car-only field `CONF_GARAGE_CAR_CAMERAS`. Nothing reads its
  person, face or occupancy entities, so there is no dwell change, no dead-camera close block, no F4 sightings and no
  room-occupancy or fan effect.

**DECIDED 2026-12-21 (coordinator): No.** No room-camera change. The car signal comes from the derivation in §5a, with
the optional Advanced override for an odd install. There is no required field. The person-hold is a separate question
for its own card.

## 7. P0 probe (one-shot, read-only, after the first real drive-ins and drive-outs)

Use the same recorder method as §3 (`ssh ha "python3 -"`, banner filtered, no tokens). It measures:
- **(a)** whether a car that drives in stays counted (total > 0) while parked, and for how long;
- **(b)** whether a Frigate or HA restart drops it to 0. The 03:27 restart already shows that pre-existing parked cars
  are not counted;
- **(c)** for each door episode, whether active > 0 brackets every real departure and arrival, with the seen-to-gone
  durations.

Outputs tune `GARAGE_CAR_GONE_HOLD_S` and `GARAGE_CAR_ACTIVE_BLOCK_MAX_S`. Neither result changes the design:
- If (a) is yes, a drive-in stays above baseline and never reaches gone, which makes the arrival guard redundant (it
  stays as defence).
- If (a) is no, the arrival-evidence guard is what separates a drive-in from a drive-out.

The residual either way: a guest arriving with no phone and no URA open gets a car binding. It closes only under every
INV-G3 blocker and without the manual waiver unless corroborated, which is the D1 empty-garage outcome a few minutes
earlier. This residual is named, not fixed.

## 8. Knobs

| Name | Rung | Default | Why / kill |
|---|---|---|---|
| `CONF_GARAGE_CAR_CAMERAS` | 2 (options, Advanced) | {} | optional override; empty = the §5a derivation. The kill is `GARAGE_CAR_DEPART_ENABLED` plus no car cameras derived |
| `GARAGE_CAR_GONE_HOLD_S` | 1 | 30 | above most proxy reverts (42-45 % within 30 s); review-only flicker filter; P0 retunes |
| `GARAGE_CAR_ACTIVE_BLOCK_MAX_S` | 1 | 120 | bounds a stuck active track (proxy max nonzero run 9-72 min) |
| `GARAGE_CAR_ARRIVAL_EDGE_S` | 1 | 120 | names the existing `note_manual_open` literal (`:2857`), which reads it too |
| `GARAGE_DEPART_RETRY_S` | 1 | 300 | blocker retry span after due |
| `GARAGE_CAR_DEPART_ENABLED` | 1 | True | kill switch for the D2 car source only (literal, LOW-3) |
| `GARAGE_CAR_SILENT_MIN_OPENS` / `_WINDOW_D` | 1 | 5 / 7 | zero-fire trip-wire |
| REUSED: `CONF_GARAGE_DEPART_CLOSE_S` (3, 60, 0 = all D2 off), `GARAGE_DEPART_BIND_S` (600), `GARAGE_VEHICLE_CLEAR_S` (20), `GARAGE_OPEN_REVERSAL_WINDOW_S` (300) | | | unchanged |

## 9. Non-goals

- No open from any car signal.
- No parked-car level or count of cars.
- No car identity (which EV).
- No census, F4, perimeter or house-state consumer.
- No change to INV-G3 blockers (a)-(e) or to dwell numbers.
- No ratgdo laser change.
- No fix of the suffix-based `person_count` resolver (REGISTRY-NOT-NAMES-1).
- No Wigton work.
- No person-hold from the garage camera (separate card if the operator picks Yes).

## 10. Tier

**Tier 2, elevated to three framing-disjoint build reviews.** D2 actuates a door close and edits pre-existing D2 sites
(`:1137`, `:1216`, `:1248`). This rev 2 gets one plan re-review before build. Build framings:
- **A**, local correctness: resolver, baseline/seed rules, seen/gone, cap, multi-camera.
- **B**, lifecycle/race: listener and timer teardown, the `car:<door>` key, merge order, door closing mid-episode,
  restart, reload.
- **D**, adversarial completeness on INV-MC over the whole garage module, pre-existing paths included, with legal
  repros.

Before ship, the orchestrator runs per-site source mutations on `test_no_open_from_car_signal`,
`test_waiver_needs_no_person_during_move`, `test_active_blocks_then_cap_releases` and `test_deadline_after_due`. Live
validation and the README write-back follow.

## 11. Review findings disposition (`PLAN_garage_car_count_review.md`)

| Finding | Disposition |
|---|---|
| HIGH-1 parked cars invisible | Redesigned around a moving car (§0, D1/D2); P0 rescoped (§7) |
| HIGH-2 glitch waives the manual hold-off | Waiver only when corroborated: no person during the move AND a healthy input (D2) |
| MEDIUM-1 timer key / merge | `car:<door>` key, door-closed cancel, merge rules in both orders (D2) |
| MEDIUM-2 deadline before due | `deadline = due + RETRY`; phone path `max(...)` (D2) |
| MEDIUM-3 boot / first value | Episodes start on live edges only; the first value after unknown seeds the baseline; a mid-episode dropout clears seen (D1) |
| MEDIUM-4 double label | Both calls are idempotent (`:2735-2740`, `decision_calibration.py:1100-1104`); a test pins it |
| MEDIUM-5 active count in the blocker | Active count only, as a level rule capped at 120 s; the total count is left out (D1) |
| MEDIUM-6 census / F4 / dead hold / occlusion | Stated under the §6 PICK; recommended No avoids all of them |
| LOW-1 test through the real path | D2 tests drive `async_run_departures` |
| LOW-2 max across cameras | Replaced by any-camera seen / all-camera gone |
| LOW-3 literal kill + blank row | Knob table complete |

## Build corrections (2026-12-21, from the plan re-review)

1. **R-HIGH-1, manual hold-off waiver.** The garage motion sensors are NOT the "no person" test (the moving car
   fires them and they linger). A car-only binding carries `car_waive`, granted only when the car camera's own
   Frigate person count (`<entry>:sensor_object_count:<cam>_person` on the SAME registry device as the car
   counts, resolved in `garage_car_cameras.camera_counts`) read 0 at every change from the car's seen through
   `GARAGE_CAR_WAIVER_TAIL_S` (30 s, rung 1) after the drop to baseline. An unreadable person count, or a camera
   with no person count, = no waiver. `async_run_departures` passes `departure=waive` (phone source keeps today's
   `True`). A person on the car camera at due time also holds a car-only close (retried on the tick).
   Deadline of a WAIVED binding under a manual hold-off = max(due + `GARAGE_DEPART_RETRY_S` 300,
   hold-off end + `GARAGE_CAR_HOLDOFF_GRACE_S` 60). An unwaived binding keeps due + 300 and so expires inside the
   hold-off (no car close; D1 keeps its own path). Every other close blocker is unchanged.
   Tests: `test_manual_open_one_car_out_other_parked_no_person_closes`,
   `test_same_case_with_person_on_the_car_camera_does_not_close`, `test_person_in_the_tail_after_gone_blocks_the_waiver`,
   `test_waived_deadline_outlives_the_manual_holdoff`, `test_person_on_camera_at_due_holds_a_waived_close`.
2. **R-MEDIUM-1.** Approach cameras are removed by PHYSICAL camera: the door's approach designation goes through
   `_camera_devices_fn` (the existing sibling matching, `_default_camera_devices`), and a candidate is dropped when
   its device is in that set. Test: `test_protect_approach_designation_drops_its_frigate_twin_by_device` (Protect
   leg designated, Frigate twin dropped). The car camera's devices also reject it as an approach leg
   (`car_camera`, INV-C1).
3. **R-MEDIUM-2.** The `120` literal in `AutoOpenController.note_manual_open` is untouched (one-step build owns it);
   the car path uses its own `GARAGE_CAR_ARRIVAL_EDGE_S` (120, rung 1), read through
   `AutoOpenController.resident_home_edge_between`.

Other build notes: the derivation lives in `garage_car_cameras.py` (pure, registry callables injected) instead of a
`CameraResolver.car_sensors_for_camera` method, to stay out of the shared resolver and the one-step build's lines.
The `CONF_GARAGE_CAR_CAMERAS` override is read at runtime but has no options-form field yet (deferred to the
one-step setup screen, which is rebuilding that page).

### Build correction 4: two-NVR cross-check (operator scope addition, 2026-12-21)

Operator: "Protect can count cars too right. Do we want that cross check in a 2 nvr house like mine?" Protect does
not count cars; each garage camera device has a Protect binary `Vehicle detected`. Doctrine (fusion manual §1.3):
corroboration by the other NVR family beats duration gates, two Frigate legs never corroborate each other, and
corroboration is required only while the other family is live.

Follow-up, operator: "How do we handle one NVR down scenarios? Check prior art as well." Prior art reused:
`CameraTwinHealth` (`hass.data[DOMAIN]["camera_twin_health"]`) owns the Frigate/Protect twin map (`in_map`,
`group_for`) and per-device liveness (grace `CAMERA_INPUT_STREAM_DEAD_GRACE_S` 120 s) and already pages
`NM_KIND_TWIN_COVERING` / all-lost. New public read `CameraTwinHealth.device_lost(device_id, now)` (wraps `_lost`).
No new liveness check.

The path is chosen at "gone" (rule 4) and recorded in `garage_auto_car_last_gone[door].path`:
1. Both families live → departure close needs a twin vehicle leg (resolver `resolve_detection_legs(cam, "vehicle")`,
   kept only when the leg's registry device is a twin device) `on` between seen − `GARAGE_CAR_CROSS_SLACK_S` (15,
   rung 1) and gone + 15 → `cross_agree`; none → `cross_disagree`, no car binding. Arrival label stays single-source.
2. Twin LOST on the owner, or every twin leg unreadable → `single_twin_down`: Frigate + settle. No new page.
3. Car camera's own device LOST → no episode at all (no seen/gone, no arrival label, no car binding). No
   Protect-only departure (no count baseline); parked, revive if Frigate outages measurably leave doors open. Phone
   departures still close.
4. Twin down mid-episode → the path in force at gone.
5. Twin's vehicle-detection switch off (switch on the twin device matched by unique_id key suffix
   `GARAGE_TWIN_VEHICLE_SWITCH_KEYS` or `original_name` in `GARAGE_TWIN_VEHICLE_SWITCH_NAMES`, rung 1) →
   `single_twin_off`.
6. `GARAGE_CAR_XCHECK_DISAGREE_PAGE_N` (3, rung 1) consecutive `cross_disagree` → one MEDIUM
   `garage_car_xcheck_disagree` per door; an agreement resets. Streak + paged persist in the garage schedule store
   (`car_xcheck`), so a restart does not re-page. Diagnostics: `garage_auto_car_xcheck.disagree_total`.
No twin map / rule off / no twin → `settle` (single-NVR houses).

### Build correction 5: review fix-up (reviews A, B, D of v5.109.5)

- **A-1/D-M2:** any binding with a car source checks the car camera's person count at close time (also when a phone
  source joined). Chosen over "use the phone's due" because it keeps the earlier close but guards it with the same
  check; phone-only bindings are byte-identical.
- **A-2:** a car camera with no Frigate person count gives no car path (fail closed) and a health item.
- **B-1/D-M1:** "seen" = a TOTAL car count away from its open-time baseline for `GARAGE_CAR_SEEN_HOLD_S` (5 s,
  rung 1). A fall is a departure, a rise is an arrival; only a fall can bind a car close. The moving-only count never
  starts an episode; it stays as the 120 s blocker and still cancels a pending gone. With no twin agreement, the
  waiver also needs one healthy garage occupancy input reading `off` at gone; none = no waiver (the binding waits out
  the manual hold-off and expires).
- **A-3:** the twin's Protect entities are matched by registry `translation_key` (`vehicle_detected` binary,
  `detections_vehicle` switch) on unifiprotect entities of the twin device. No name fallback; the resolver leg seam is
  gone.
- **A-4 (scoped):** an unreadable moving count holds only closes whose binding includes the car source; empty-garage, phone and no-entry closes never read it.
- **A-5:** removed the dead confirm-time cross mark.
- **B-2:** the trip-wire's open log is persisted in the schedule store (`car_open_log`, 7 days).
- **B-3:** `device_lost` returns False with the twin rule off.
- **B-4:** the manual hold-off is stamped before the episode start, which is wrapped in try/except.
- **D LOW:** the episode keeps watching after gone until the door closes; a car coming back in (sustained rise)
  cancels the car source of the binding. Only a rise labels an arrival, so a fall after a URA open cannot suppress
  the no-entry close. `GARAGE_CAR_ARRIVAL_EDGE_S` stays separate from one-step's 120 (commented).
