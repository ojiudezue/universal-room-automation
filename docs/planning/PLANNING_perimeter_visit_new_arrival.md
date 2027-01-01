# PLANNING: a new arrival inside an open perimeter visit sends one follow-up

Card: PERIMETER-VISIT-SWALLOWS-NEW-ARRIVAL-1 (parent PERIMETER-ALERT-STORM-AWAY-1; related PERIMETER-EGRESS-VEHICLE-ANIMAL-1, CAMERA-PTULTRA-NOT-IN-PERIMETER-1).
Status: plan, reviewed, not built. Tier 2 with three build reviews (section 9).

**Operator pick A (2026-12-31):** "a vehicle arriving, or a person on a camera in a different part of the property, sends one follow-up alert inside an open visit (at most one per camera per visit); same visitor on nearby cameras stays folded."

**Operator answers (2026-12-31):**
- Nearby car: "No, only far cameras."
- Per-visit cap: "2".
- Unmapped cameras: "Treat as far. But I believe we built a map with the window cam. It's front ptz, g6 entry, door overhead, windows cam, pool ptz, madrone pt ultra, pool equipment…. We def need a map of Wigton … build it automatically and then operator can confirm?"

**Standing constraint (12-22):** alerts stay simple and low-volume. One visit was ~200 messages before the visit gate; a follow-up must not reopen that.

---

## 0. Institutional context verified

### 0.1 Domain
This is perimeter camera alerting, a consumer in the notification class. It does not touch HVAC, room occupancy, BLE or the census, so the HVAC and presence state-of-play docs do not apply.

Identity model: it consumes camera detections at a place and time (F4-shaped, no `person_id`) and produces notifications. Identity is never read or written, and nothing here drives access.

`IDENTITY_FUSION_CAMERAS_MANUAL.md` has a v5.109.13 perimeter entry (~lines 591-598) describing the visit gate. The ship commit adds one paragraph there for follow-ups.

### 0.2 Prior-art scan: REUSE or BUILD per piece

| Piece | Verdict | Where (develop) |
|---|---|---|
| Visit record and its fields | REUSED; new fields `followup_cameras`, `followup_count` | `_visit_accept` `perimeter_alert.py:3151-3167` |
| Synchronous decide-and-reserve | REUSED; one new branch | `_visit_gate_decide` `:3062-3123` (open-visit branch `:3106-3119`, pending branch `:3083-3105`) |
| Reservation token, exactly-once resolve, held-sighting transfer | REUSED; new `kind="followup"` | `_visit_token` `:3145`, `_visit_resolve` `:3169-3250` |
| Gate evidence rows to `memory_episodes` | REUSED, no schema change | `_visit_record` `:3252`, `_record_gate` `:5198`, `_persist_gate_decision` `:5235` |
| "Different part of the property" | REUSED: the operator-ratified exterior adjacency graph; **one node added** (D0) | `const.py:3072-3086` `EXTERIOR_ADJACENCY_GRAPH`; symmetrized in `ExteriorTrackLinker.set_adjacency` `exterior_track_linker.py:423-433`; read through `adjacent_cameras` `:1133-1144` |
| The same graph already keeps nearby repeats folded | Precedent | burst-gate guard 5 `perimeter_alert.py:3015-3032` |
| Dispatch path for a person sighting inside a visit | REUSED (the break-through path) | caller `:1852-1873` into `_async_finish_perimeter_dispatch` `:1878`; title branch `:1931` |
| Vehicle rising edge and at-detection snapshot | REUSED | `_on_vehicle_state_change` `:1214-1233`, `_maybe_start_edge_capture` `:1222`, `_await_edge_capture` `:3889` |
| Vehicle dispatcher | REUSED, **lifted to a method** (D2) | nested `_do_vehicle_dispatch` closure `:3952-` |
| NM: one alert per visit (ack slot, no repeat chain) | REUSED | `notification_manager.py:4692-4699`; `_exterior_person_no_repeat` `:4715` |
| Storm trip-wire | REUSED; follow-ups count toward it | `_note_storm_dispatch` `perimeter_alert.py:3278` |
| Visit counters on the diagnostic sensor | REUSED; new keys | `_visit_stats` `:412` |
| Far predicate `_visit_far_status` | BUILD (small helper) | None exists after grepping `perimeter_alert.py`, `exterior_track_linker.py` and `const.py` for `adjacent`, `hop`, `far`, `followup`. `_record_seam_split_if_any` (`exterior_track_linker.py:1080`) computes a 2-hop relation for telemetry only. |
| Linker accessors `in_graph(camera)` and `graph_covers_any(cameras)` | BUILD (two lines each) | `adjacent_cameras` returns the same empty set for "no neighbours", "not in graph" and "lookup raised" (`:1140-1144`), so it cannot distinguish them |
| Knobs `PERIMETER_VISIT_FOLLOWUP_*` | NEW (section 7) | `grep -n "PERIMETER_VISIT_" const.py` finds only GAP/MAX/MIN_SEVERITY/STORM_* (`:2530-2538`) |
| Title and message constants | NEW | existing `PERIMETER_EXEMPTION_TITLE` and `PERIMETER_ENRICHMENT_BASE_TEMPLATE_*` (`const.py:2583-2589`) cover other cases |

Greps run:
```
grep -n "def _visit\|adjacent_activity\|_dual_role_cameras\|def _is_in_vehicle_alert_hours\|def _async_handle_vehicle_trigger\|def _camera_key_for_sensor" perimeter_alert.py
grep -rn "has_recent_adjacent_activity\|def adjacent_cameras\|EXTERIOR_ADJACENCY_GRAPH\|DEFAULT_EXTERIOR_SEAM_FILE" custom_components/universal_room_automation
grep -n "PERIMETER_VISIT_\|NM_REPEAT_SKIPPED_ONE_PER_VISIT\|EXTERIOR_VEHICLE_" const.py
grep -n "ONE_PER_VISIT\|_exterior_person_no_repeat" domain_coordinators/notification_manager.py
grep -n "followup\|follow_up" perimeter_alert.py   # only the identity follow-up (_arm_identity_followup), a different thing
```

### 0.3 Prior plans
- `PLANNING_perimeter_alert_storm_and_routing.md`, sections 2-5. Source of INV-VISIT, INV-NO-SILENCE 1-4, INV-RACE, D3 and D6. This cycle amends INV-VISIT.
- `VALIDATE_exterior_camera_seams.md` (cited at `const.py:3069`) is the ring's record. D0 amends it.

### 0.4 Live configuration at Madrone (`.storage/core.config_entries`, 12-31)
- `perimeter_cameras`: reolinkstudybporchptz, rear_ptz, utilities_ptz, front_side_ptz, armcrest, hot_tub, pool_equipment, g5_bullet, back_yard, madroneptultra, sonoffwindow, doorbell_lite.
- `egress_cameras`: madrone_g6_entry, doorbell_lite, front_door_aerial, garage_a_2.
- Vehicle legs are resolved only for perimeter cameras that are not also egress cameras (`:1167-1173`). doorbell_lite, madrone_g6_entry and front_door_aerial therefore have **no vehicle legs**. Those are the back driveway and the front entry, where the family cars park.
- No seam file is present, so the const graph is what is live.
- The gate record key for the Sonoff window camera is `sonoffwindow` (the 12-22 card probe; gate rows `perimeter_gate:sonoffwindow`).
- Vehicle hours are set in the options to 23-05.

### 0.5 Config first
No setting solves this.
- Widening vehicle hours to all day would page 27-75 daytime vehicle edges a day, including outside visits.
- Shortening `PERIMETER_VISIT_GAP_S` does not separate a back-driveway visitor from a front arrival 5 minutes later.
- `GAP_S=0` brings the storm back.

### 0.6 Camera keys (correction of the earlier draft)
`_camera_key_for_sensor` (`perimeter_alert.py:2516-2541`) derives the camera key by stripping suffixes from the entity id (`_2`, the person/vehicle/animal suffix families), plus the alias overlay. It is **not** a registry lookup. This plan relies only on the fact that the same derivation already feeds the visit gate, the cooldowns and the linker, so the graph lookup uses the key those already agree on. It adds no new string parsing. Registry resolution of camera keys is REGISTRY-NOT-NAMES-1's sweep, not this card.

---

## 1. Measured facts (go/no-go gate)

**Data and scripts:** `/private/tmp/claude-501/s/453826036758/scratchpad/pv/` (`an.py`, `veh.py`, `replay2.py`, `gate.json`, `nl.json`, `veh.txt`).

**Sources:**
- URA `memory_episodes`, `perimeter_gate_decision` rows since 12-17: 297 `visit/folded`, 5 `held_pending`. The visit gate went live 12-22 16:04.
- `notification_log` `[audit]` rows, used to find each visit's opener camera.
- HA recorder (7-day retention): vehicle rising edges from 12-24 09:09 to 12-31 16:51, deduped per camera within 120 s.

**Replay model:**
- The graph includes the D0 sonoffwindow node.
- The person far-check set grows only from person sightings (M1).
- Vehicle edges are judged against that person set and never grow it.
- At most one follow-up per camera per visit, at most 2 per visit.
- Only vehicle cameras that URA actually subscribes to are included.

### 1.1 Persons only (9 days, 13 visits that folded something)
**3 follow-ups in 297 folded sightings, at most 1 per visit:**
- 12-23 11:56 g5_bullet (opener sonoffwindow),
- 12-26 10:44 rear_ptz (opener pool_equipment),
- 12-31 08:11 front_side_ptz (opener g5_bullet).

The two storm-shaped visits (12-30, 153 folds; 12-23, 81 folds) produce **0**: the visitor walked camera to adjacent camera, and that stays folded.

### 1.2 Persons and cars (7.3 days of recorder history)
**7 follow-ups, at most 1 per visit (about 1 a day):**

| When (CST) | Kind | Camera | Visit opener |
|---|---|---|---|
| 12-26 10:44 | person | rear_ptz | pool_equipment |
| 12-27 17:41 | car | front_side_ptz | g5_bullet |
| 12-29 11:14 | car | front_side_ptz | reolinkstudybporchptz |
| 12-29 17:45 | car | front_side_ptz | g5_bullet |
| 12-30 10:24 | car | pool_equipment | sonoffwindow |
| 12-30 14:07 | car | front_side_ptz | doorbell_lite |
| **12-31 08:10** | **car** | **front_side_ptz** | **g5_bullet** |

**Changes from the earlier replay:**
- 12-27 17:41 is now a follow-up. A rear_ptz car edge 3 s earlier no longer adds rear_ptz to the person set, so front_side_ptz is still far.
- 12-31 13:01 utilities_ptz drops out, because the sonoffwindow opener is now adjacent to utilities_ptz.

For context, visit openers run about 3.8 a day (35 from 12-22 22:00 to 12-31 23:16, all CRITICAL, all away). Before the visit gate, one visit produced about 200 messages.

### 1.3 The founding case
1. The visit opens at 08:05:34 on g5_bullet, from the track doorbell_lite to g5_bullet. With the track seed (D1) the person set is {g5_bullet, doorbell_lite}.
2. At 08:10:44, a Protect vehicle edge fires on front_side_ptz. front_side_ptz is in the graph and its neighbours (madrone_g6_entry, rear_ptz, utilities_ptz, front_door_aerial) do not meet the set, so it is far. **One "Car arrived at Front Side PTZ" is sent.**
3. The person sightings on front_side_ptz at 08:11-08:13 fold with `followup_camera_used`.

**Total for the visit: 2 messages.**

Only Protect's vehicle leg fired at 08:10; Frigate 2's review ALERT is not a URA leg. Requiring both NVRs to agree would therefore have missed this case, and that option is rejected.

### 1.4 Verdict
**GO.** The rule adds about 1 message a day, never more than 1 per visit in the measured window, and is hard-capped at 2 per visit.

**Caveats:**
- The opener camera is matched from the audit row within 2 s of `opened_at`.
- Visit end is approximated as min(last fold + 900 s, open + 3600 s).
- The vehicle replay covers the recorder window only.
- Folded rows exist only for sightings that already passed every upstream gate at HIGH or above. That is exactly the population the new branch sees.

---

## 2. Falsifiable invariants

**INV-FOLLOWUP-BOUND (amends INV-VISIT).** Given `PERIMETER_VISIT_GAP_S > 0` and `PERIMETER_VISIT_FOLLOWUP_MAX_PER_VISIT = N > 0`, the phone-reaching exterior_person messages in one visit are at most:
- 1 opener,
- plus severity break-throughs,
- plus N follow-ups.

Each camera key produces at most one follow-up per visit, whether it is a person or a car. Every follow-up's camera was FAR at decision time (section 3.1).

Paths this must hold on:
- both NVR legs of one camera within the same second,
- a person edge and a car edge on one camera,
- two far cameras at once when N=1,
- a failed dispatch followed by a retry,
- a held-sighting transfer,
- an egress late re-alert,
- a restart.

**INV-NO-SILENCE-5 (new).** A far sighting inside an open visit that is not dispatched is always recorded with one of these reasons. Each reason below also increments `visit_far_unalerted` (the trip-wire, D4):
- `followup_visit_cap`: the visit already sent N follow-ups.
- `followup_lookup_failed`: the graph lookup raised.
- `followup_pending_window`: a car edge arrived while the opener was still in flight.
- `followup_reserved_elsewhere`: the camera already has a follow-up in flight.

`followup_camera_used` (this camera already had its follow-up this visit) is recorded but **not** counted, because it is the designed fold.

`followup_off_no_map` (section 3.1 case c) is recorded but not counted, because it is a per-house off state, not a loss.

**INV-NO-SILENCE-3 preserved.** The deep-night `exterior_vehicle` alert is byte-identical. A car follow-up is considered only when that path would not dispatch: outside vehicle hours, or with house_state not in `EXTERIOR_VEHICLE_ALERT_STATES`. A single vehicle edge never produces both.

**Kill switch.** `PERIMETER_VISIT_FOLLOWUP_MAX_PER_VISIT = 0` makes every decision and message byte-identical to develop. The vehicle path does not read the visit.

Reviewer D falsifies these with legal-config repros (knob values, house state, event timing).

---

## 3. Producer and consumer checks

### 3.1 Producer: the far predicate
`_visit_far_status(cam_key, person_set, min_hops) -> "far" | "near" | "off_no_map" | "lookup_failed"`

The decision runs in this order:
1. **(c) House has no map.** If `linker.graph_covers_any(perimeter camera keys)` is False, return `off_no_map`. This is Wigton today: the graph is Madrone's and hard-coded, so none of Wigton's cameras are in it. Follow-ups are off there and behaviour is identical to today, with the gate row saying so. A Wigton map (built automatically from camera co-occurrence, then confirmed by the operator) is a separate card.
2. **Lookup raised.** If the linker is missing, or `in_graph` or `adjacent_cameras` raises, return `lookup_failed`. This is treated as near: it folds and is counted.
3. If `cam_key in person_set`, return `near`.
4. **(b) Camera not in the graph** at a house whose cameras are in the graph: return `far`, per the operator ("Treat as far"). After D0 every Madrone perimeter camera is in the graph. The cameras that can still reach this branch are egress-only ones whose sightings come through the egress late re-alert path (for example `garage_a_2`).
5. If `min_hops == 2` and `adjacent_cameras(cam_key) & person_set` is non-empty, return `near`.
6. Otherwise return `far`. This includes a camera that is in the graph with no neighbours.

**Dependency health:**
- The graph is operator-ratified. After D0 it has 14 nodes and 23 seams.
- madroneptultra is in the graph but sends nothing yet (CAMERA-PTULTRA-NOT-IN-PERIMETER-1).

**`person_set`** is `visit["cameras_seen"]`, grown only by person sightings:
- the opener's accept,
- folds (`:3114`),
- held folds (`:3198`, `:3220`),
- person follow-ups,
- the track seed (L5): at the **new-visit branch of `_visit_accept`** (`:3162`), look up `linker.find_owning_track(first_camera, "person", at)` at that moment and add its hop cameras. This is best effort: if there is no track, the set is the opener's camera alone.

Vehicle edges never add to `person_set` (M1). Car follow-ups are recorded in `followup_cameras` only.

### 3.2 Producer: a car "arriving"
A car counts as arriving when all of these hold:
- there is an off-to-on edge on a vehicle leg URA already subscribes to,
- a visit is open with no opener pending,
- the deep-night path would not dispatch,
- `_visit_far_status(cam, person_set, VEHICLE_MIN_HOPS) == "far"`.

Both NVRs are not required (section 1.3).

**Parked and family cars:**
- No car alerts in the daytime outside a visit. That is unchanged.
- One follow-up per camera per visit.
- The cameras where family cars park have no vehicle legs.
- A car next to the visitor folds (operator: "only far cameras").

A quiet-before filter for parked cars is **parked**. Revival trigger: a live follow-up on a car that was already parked, visible in the D3 gate rows.

### 3.3 Consumers
**Person follow-up:**
- It rides the break-through path and stamps what a break-through stamps: `_last_alert` cooldown, the burst denominator, the identity follow-up arm, linker `note_alert_dispatched`, `_note_storm_dispatch`, and `_visit_accept` on success.
- Only one follow-up per camera can occur, so the cooldown cannot be starved.

**Car follow-up:**
- It stamps `_last_vehicle_alert[cam]` (`:3788`), the owning car track's alert count (so first-alert-per-track `:3811-3834` sees it), and `_note_storm_dispatch`.
- It neither extends `last_seen_at` nor raises `max_severity_sent`. The visit lifetime stays person-driven.

**NM, hazard type (M5).** Car follow-ups are sent with `hazard_type = exterior_person`. This **reverses, for follow-ups only, the recorded A-H1/D-H1 decision** at `:3971-3976` ("distinct hazard_type so vehicle never collapses a subsequent person emission via NM boot-settle partitioning").

Why the reversal is right here:
1. `_exterior_person_no_repeat` applies, so there is no 5-minute repeat ladder. An `exterior_vehicle` CRITICAL would start one.
2. Routing matches the visit's channels. At Madrone that is the CRITICAL per-person override: companion and WhatsApp.
3. The collapse A-H1 guarded against is boot-settle partitioning keyed on (coordinator, hazard). A follow-up exists only inside a visit that an exterior_person dispatch has already opened. Boot settle (`PERIMETER_BOOT_SETTLE_S`, `:3735-3743`) already returns before the branch is reached. The reviewer confirms no boot-time collapse path remains.

Consequences:
- Car follow-ups become **safe-word-ackable** like person alerts, and take the exterior_person ack slot.
- To keep `notification_log` able to tell cars from people, car follow-ups pass `route_reason = "visit_followup_vehicle"` and person follow-ups pass `"visit_followup_person"`. The builder verifies NM persists `route_reason` on the per-channel rows. If it does not, it uses the metadata field NM already persists; it must not add a column.
- Dedup key: `coordinator:title:location`, where location is the follow-up camera, so it never collides with the opener.

**Forward trace.** A follow-up produces a phone push with image, a WhatsApp message with image, and notification_log rows. No actuation consumes this hazard (`SIGNAL_NM_EXTERIOR_PERSON` is unbuilt).

---

## 4. Emission and decision sites (the reviewer re-runs this)

### 4.1 Path table

| Path | Site | Can become a follow-up? |
|---|---|---|
| Fresh person edge, open visit | `_visit_gate_decide` open branch `:3106-3119` | Yes (D1), after the break-through check `:3108` and before the fold `:3113` |
| Second NVR leg of the same camera | blocked upstream by `_dispatch_in_flight` / per-camera cooldown before the gate | No: no second dispatch and no gate row (M3) |
| Later sighting on a camera that already had its follow-up | open branch | No: folds with `followup_camera_used` |
| Egress late re-alert (`egress_realert=True`, e.g. madrone_g6_entry, front_door_aerial, garage_a_2) | same gate via `_async_handle_perimeter_trigger` | **Yes**, same predicate. madrone_g6_entry and front_door_aerial are in the graph; garage_a_2 is not, so it counts as far |
| Held sighting during the pending opener | pending branch `:3096-3105` | Far-checked when it resolves (M2), below |
| Held sighting resolved after the opener succeeds | `_visit_resolve` `:3190-3200` | M2: if far, dispatch as a follow-up (held-transfer machinery, `kind="followup"`) instead of folding |
| Held sighting resolved after a break-through opened the visit | `:3213-3223` | Same M2 far-check |
| Car edge with no open visit | vehicle handler | No change |
| Car edge while an opener is pending | vehicle handler | No; recorded as `followup_pending_window` and counted |
| Car edge, open visit, deep-night conditions true | vehicle handler | No; the existing path runs unchanged |
| Car edge, open visit, otherwise | vehicle handler (D2) | Yes if far |
| Identity follow-up `_async_send_identity_followup` (quiet) | unchanged | n/a |
| Egress-mute trip-wire (`hazard_type=None`) | unchanged | n/a |

### 4.2 Where `followup_camera_used` actually occurs (M3)
1. A later person edge on a camera that already sent a follow-up, after that camera's cooldown ends.
2. A person edge on a camera whose car follow-up went out (the 12-31 case, 08:11-08:13).
3. A car edge on a camera whose person follow-up went out.
4. A second car on the same camera within the visit.

### 4.3 Caller
The caller's action switch (`:1856-1873`) dispatches `followup` with `followup=True` into `_async_finish_perimeter_dispatch`, which selects the follow-up title. The failure-resolve sites `:2112-2123`, `:2229-2233` and `:2261` must resolve a `followup` token; the builder confirms each one.

The builder also re-greps `async_notify(` and `NM_HAZARD_EXTERIOR_PERSON` in `perimeter_alert.py` and lists any new site.

---

## 5. Deliverables

### D0: Sonoff window camera on the ring
Add `sonoffwindow` to `EXTERIOR_ADJACENCY_GRAPH` as a ring node between `front_door_aerial` and `utilities_ptz`, with edges `sonoffwindow<->front_door_aerial` and `sonoffwindow<->utilities_ptz`. The existing `front_door_aerial<->utilities_ptz` skip stays.

Update in the same build:
- the const comment block: 14 cameras, 23 seams, ring order, provenance line "operator 2026-12-31";
- `docs/planning/VALIDATE_exterior_camera_seams.md`.

Verify that the key the perimeter manager derives for the Sonoff window sensor (`binary_sensor.sonoffwindow_person_occupancy`) is `sonoffwindow`, as the gate rows show.

**The one assumption, flagged for the operator:** the operator's list reads "front ptz, g6 entry, door overhead, windows cam, pool ptz, madrone pt ultra, pool equipment". "Door overhead" is taken as front_door_aerial and "pool ptz" as utilities_ptz, which matches the ring order front_door_aerial > utilities_ptz > madroneptultra > pool_equipment.

- **Verify:** `linker.in_graph("sonoffwindow")` is True and `adjacent_cameras("sonoffwindow") == {"front_door_aerial", "utilities_ptz"}`. The seam validator accepts the const graph.
- **Test:** `test_seam_graph_sonoffwindow_node`, and the existing seam validator tests still pass.
- **Live:** the linker diagnostic shows `seam_count` 23.

### D1: Person follow-up inside an open visit
**In the open branch.** When `severity <= ceiling` and `MAX > 0`:
1. Compute `_visit_far_status(cam, v["cameras_seen"], PERIMETER_VISIT_FOLLOWUP_PERSON_REACH)`.
2. If the result is `far`, the camera is not in `followup_cameras`, and `followup_count < MAX`: reserve **synchronously** (add the camera, increment the count), write the gate row `reason=followup, kind=person`, and return `{"action": "followup", "token": ...}` with `token["record"] = v`.
3. Otherwise fold with the section 2 reason.

**In `_visit_resolve(kind="followup")`:**
- On success: call `_visit_accept`, which adds the camera to `cameras_seen`, and increment `visit_followups_person`.
- On failure: release the reservation (remove the camera, decrement the count), only if `token["record"] is self._visit`.

**Held sightings (M2).** When a held sighting resolves after its opener or after a break-through, run the same far-check against the person set as it stands at that moment. If far and uncapped, reserve and dispatch it through the existing transfer scheduling (`:3231-3243`) with `kind="followup"`. Otherwise fold as today.

**Severity:** the sighting's own resolved severity, which is at least HIGH and at most the visit's maximum. When the house is away, that is CRITICAL.

**Message:**
- Title: `PERIMETER_VISIT_FOLLOWUP_TITLE_PERSON = "Perimeter Alert — Person, now also at {camera}"`.
- First line: `"Now also at {camera} · {HH:MM} · same visit as the {first_camera} alert at {opened HH:MM}."`
- `{camera}` is the camera entity's friendly name, taken from the camera entity mapped by `_sensor_to_camera`.
- The existing at-detection image is attached.

**Acceptance criteria:**
- **Verify (founding, person half):** open a visit on g5_bullet with the track doorbell_lite to g5_bullet, house away. A person edge on front_side_ptz at +5 min produces exactly one dispatch with the "now also at" title, CRITICAL, exterior_person.
- **Verify (M3):** the second NVR leg of that edge in the same second produces no second dispatch and no gate row.
- **Verify (discriminating):** a walk g5_bullet, then rear_ptz, then front_side_ptz at 20 s spacing sends 0 follow-ups. A jump from g5_bullet straight to front_side_ptz sends 1. If the adjacency read were broken the walk would alert; if the cap were broken the walk would still be 0. The pair tells the two apart.
- **Verify:** the track seed. A visit opened on g5_bullet from the track doorbell_lite to g5_bullet, followed by a person on doorbell_lite, folds. Without the seed this would fire.
- **Verify:** with `MAX=1` and concurrent far sightings on front_side_ptz and pool_equipment: one dispatch, plus one `followup_visit_cap` row with `visit_far_unalerted` at 1.
- **Verify:** a failed follow-up dispatch releases the reservation, and the next sighting on that camera sends one.
- **Verify (M2):** a far held sighting during the pending opener becomes a follow-up after the opener succeeds.
- **Verify:** an egress re-alert on front_door_aerial with the visit at g5_bullet sends one follow-up.
- **Verify:** at a house with no graph coverage: no follow-ups, the gate rows say `followup_off_no_map`, and behaviour is otherwise identical to develop.
- **Verify:** if the lookup raises: fold `followup_lookup_failed`, counted.
- **Verify:** with `MAX=0`, gate rows and dispatches are byte-identical to develop for the same event script.
- **Tests:**
  - `test_visit_followup_far_camera_sends_once`
  - `test_visit_followup_second_leg_no_dispatch_no_row`
  - `test_visit_followup_adjacent_walk_stays_folded`
  - `test_visit_followup_track_seed_at_accept`
  - `test_visit_followup_visit_cap_concurrent`
  - `test_visit_followup_failed_dispatch_releases`
  - `test_visit_followup_held_sighting_far_check`
  - `test_visit_followup_egress_realert`
  - `test_visit_followup_off_no_map`
  - `test_visit_followup_lookup_failed_counted`
  - `test_visit_followup_kill_switch_byte_identical`

  All of them drive the real `_async_handle_perimeter_trigger`.
- **Live:** at the next away visit with a far camera, expect a `gate: visit, reason: followup, kind: person` row, plus one companion and one whatsapp `notification_log` row carrying the follow-up title and `route_reason=visit_followup_person`, and no `route_reason=repeat` rows.

### D2: Car follow-up inside an open visit
**Lift first (M4).** Move the nested `_do_vehicle_dispatch` closure (`:3952-`) into a method `_async_vehicle_dispatch(...)` with explicit parameters: `cooldown_key`, `severity`, `title`, `message`, `hazard_type`, `route_reason`, the snapshot values, and a flag for the car-follow-up outcome. It keeps its in-flight discard, pending-handle pruning and cooldown/track stamping.

Record its current behaviour, because release-on-failure depends on it:
- `dispatched_ok` is set True once `nm.async_notify` returns, whatever NM did internally (`:3983-3985`).
- When NM is missing or disabled, the notify is skipped. The builder states from code whether `dispatched_ok` stays False in that case.

So release-on-failure **can** see a raised `async_notify`, the NM-absent skip, and an `is_stopping` early return. It **cannot** see NM-internal routing drops or channel failures; those count as delivered, as they do for the person path.

Pin the deep-night path byte-identical with a test that captures the `async_notify` kwargs and the stamped state before and after the lift.

**Branch placement (H1).** Inside `_async_handle_vehicle_trigger`, in this order:
1. boot settle, then linker feed, then kill-switch block (as today);
2. the deep-night test. If deep-night conditions hold, take the existing path unchanged.
3. otherwise, the new branch, in this order:
   1. `cooldown_key in self._vehicle_in_flight` returns (the same guard as `:3803`, evaluated first so both NVR legs of one car cannot both enter);
   2. per-camera vehicle cooldown `:3788` returns;
   3. first-alert-per-track `:3811-3834` returns when the owning car track has already alerted;
   4. visit open, with a pending opener: record `followup_pending_window` and count it;
   5. `_visit_far_status(cam, person_set, PERIMETER_VISIT_FOLLOWUP_VEHICLE_REACH)`, then the caps;
   6. if far: reserve the follow-up **and** add to `_vehicle_in_flight` in the same synchronous step, then dispatch.

   The reviewer confirms nothing in steps 1-6 awaits before the reservation.

**Dispatch:**
- hazard `exterior_person`, `route_reason=visit_followup_vehicle`;
- severity = `v["max_severity_sent"]` (L4: intended; a car has no daytime severity of its own, and the follow-up speaks for the visit);
- title: `PERIMETER_VISIT_FOLLOWUP_TITLE_VEHICLE = "Perimeter Alert — Car arrived at {camera}"`;
- message: `"Car arrived at {camera} at {HH:MM} during the visit that started at {first_camera} {opened HH:MM}."`;
- the at-detection image.

**On success:** add the camera to `followup_cameras` (already reserved), stamp the cooldown and the track, and increment `visit_followups_vehicle`. Do **not** add it to `cameras_seen` (M1).

**On failure:** release.

**If not far, or capped:** write the gate row (`vehicle_near`, `followup_camera_used` or the counted cap reason) and return without dispatch.

**Acceptance criteria:**
- **Verify (founding):** visit open from g5_bullet at 08:05, house away. A Protect vehicle edge on front_side_ptz at 08:10 produces one "Car arrived at Front Side PTZ", CRITICAL, exterior_person, `route_reason=visit_followup_vehicle`, with an image. Person edges on front_side_ptz at 08:11-08:13 fold with `followup_camera_used`. The visit total is 2.
- **Verify (discriminating):** the same car edge at 23:30 while away takes the existing deep-night alert (`exterior_vehicle`) and produces no follow-up and no follow-up gate row. A branch placed before the deep-night test would send two.
- **Verify (H1):** Protect and Frigate vehicle legs for one car 50 ms apart produce exactly one dispatch.
- **Verify (M1):** a car on rear_ptz folds (`vehicle_near`), and a person on front_side_ptz 3 s later still sends a person follow-up, because the car did not grow the person set.
- **Verify:** a car edge with no open visit in the daytime changes nothing (no dispatch, no row).
- **Verify:** a car edge while the opener is pending is recorded as `followup_pending_window` and counted.
- **Verify:** NM writes `repeat_skipped_one_per_visit` for the car follow-up.
- **Verify (M4):** the deep-night kwargs and state are identical before and after the lift.
- **Tests:**
  - `test_vehicle_followup_founding_case`
  - `test_vehicle_followup_deep_night_unchanged`
  - `test_vehicle_dispatch_lift_byte_identical`
  - `test_vehicle_followup_two_legs_one_dispatch`
  - `test_vehicle_fold_does_not_grow_person_set`
  - `test_vehicle_followup_shares_camera_cap_with_person`
  - `test_vehicle_followup_no_visit_no_change`
  - `test_vehicle_followup_pending_window_counted`
  - `test_vehicle_followup_no_repeat_chain`
- **Live:** at the next away daytime visit with a car at a far camera, expect a gate row `reason: followup, kind: vehicle`, notification_log companion and whatsapp rows with "Car arrived at", and `route_reason=visit_followup_vehicle`.

### D3: Gate evidence and counters
Gate rows carry:
- `inputs.followup_kind` (`person` or `vehicle`),
- `inputs.followup_count`,
- `inputs.far_status`,
- `inputs.cameras_seen` (sorted, capped at 16).

These go through the existing writer, with no schema change.

New `_visit_stats` keys, exposed on the existing exterior open-tracks diagnostic sensor:
- `visit_followups_person`
- `visit_followups_vehicle`
- `visit_far_unalerted`
- `visit_followups_off_no_map`

**Acceptance criteria:**
- **Sensor:** the four new attributes are present, 0 after boot.
- **Test:** `test_visit_gate_row_followup_inputs`.
- **Live:** a one-shot query on `memory_episodes` where `json_extract(attrs_json,'$.reason')='followup'` returns rows with `followup_kind` set. At Wigton, rows show `followup_off_no_map` when a visit folds.

### D4: Trip-wire for a swallowed far arrival
When `visit_far_unalerted` increases (the counted reasons in section 2 only), send one NM MEDIUM to the digest: "Perimeter: a far-camera sighting was not alerted (<reason>, <camera>)". At most once per `PERIMETER_VISIT_FAR_UNALERTED_RENOTIFY_S`. It is counted on the event with no timer, using the `_note_storm_dispatch` pattern.

This trip-wire covers missed alerts; the storm trip-wire already covers the opposite.

**Acceptance criteria:**
- **Verify:** `MAX=1` with two far cameras produces one MEDIUM. A second capped fold inside the window produces none. A `followup_camera_used` fold never triggers it.
- **Test:** `test_far_unalerted_tripwire_counts_only_losses`.
- **Live:** a one-shot notification_log query for that title over the 7 days after ship. Expect 0 or a few; each one names a cap or a lookup problem to look at.

---

## 6. Message shape

| Event | Title | First line | Severity | Channels |
|---|---|---|---|---|
| Visit opens (unchanged) | existing | existing track narrative | contextual (CRITICAL when away) | router: companion + whatsapp at Madrone |
| Person on a far camera | Perimeter Alert — Person, now also at Front Side PTZ | Now also at Front Side PTZ · 08:11 · same visit as the G5 Bullet alert at 08:05. | the sighting's own (at most the visit's) | same |
| Car on a far camera | Perimeter Alert — Car arrived at Front Side PTZ | Car arrived at Front Side PTZ at 08:10 during the visit that started at G5 Bullet 08:05. | the visit's maximum | same |

Both carry the at-detection image. Neither repeats. Both can be acknowledged with the safe word.

---

## 7. Knobs
All are rung 1, module constants next to `PERIMETER_VISIT_*` in `const.py`. They decide what reaches a phone on a security path, so a change should be reviewed; none is dashboard-tuned.

| Knob | Default | Allowed values | Why | Off value |
|---|---|---|---|---|
| `PERIMETER_VISIT_FOLLOWUP_MAX_PER_VISIT` | 2 | int ≥ 0 | Operator: "2". Measured need is 1 per visit. | **0 = feature off, byte-identical** |
| `PERIMETER_VISIT_FOLLOWUP_PERSON_REACH` | 2 | 1 or 2 (anything else logs once and uses 2) | 2 = camera neither in the visit nor adjacent to it. 1 = any camera new to the visit. This is not a general hop count. | n/a |
| `PERIMETER_VISIT_FOLLOWUP_VEHICLE_REACH` | 2 | 0, 1 or 2 | Operator: "only far cameras". Measured 6 car follow-ups a week at 2. | 0 = car follow-ups off; person follow-ups unaffected |
| `PERIMETER_VISIT_FOLLOWUP_PER_CAMERA` | 1 | plain constant | Operator's words; keeps the number out of the code body. Do not change it without the operator. | n/a |
| `PERIMETER_VISIT_FAR_UNALERTED_RENOTIFY_S` | 86400 | int ≥ 0 | Same cadence as the storm trip-wire | 0 = trip-wire off |

Unchanged: `PERIMETER_VISIT_GAP_S` 900, `PERIMETER_VISIT_MAX_S` 3600, `PERIMETER_VISIT_MIN_SEVERITY` HIGH, vehicle hours (23-05 live).

---

## 8. Non-goals
- Daytime car alerts outside an open visit; vehicle hours; the deep-night car path (it is only lifted, byte-identical).
- Vehicle legs on dual-role or egress cameras (PERIMETER-EGRESS-VEHICLE-ANIMAL-1).
- Cars opening, extending or raising a visit, or growing the person set.
- Re-identification. The rule uses graph distance only.
- Any graph change beyond the sonoffwindow node. Adding madroneptultra to the perimeter cameras is CAMERA-PTULTRA-NOT-IN-PERIMETER-1.
- **A Wigton map.** Follow-ups are off there (section 3.1 case c). Card to mint: auto-build the map from camera co-occurrence, then operator confirms.
- A per-house knob; a parked-car quiet-before filter (parked, trigger in section 3.2).
- Follow-ups for person sightings during the pending window. Held sightings are covered by M2; car edges are counted.
- Persisting the visit across restarts.
- NM routing changes; a notification_log schema change.

---

## 9. Tier
**Tier 2 with three framing-disjoint build reviews**, per the standing rule for regression-prone work. This amends INV-VISIT nine days after it shipped, on a security path, and lifts a dispatcher.

- **A. Visit logic:** the far predicate and its four outcomes, the person set versus `followup_cameras`, the track seed, held-sighting resolve, gate rows and counters.
- **B. Races:** both NVR legs of one camera, person and car edges on one camera, concurrent far cameras against the cap, reserve and release with no await, in-flight ordering in the vehicle branch, restart.
- **C. Per-site mutation:** one at a time, neuter the open-branch follow-up, the held-resolve far-check, the vehicle branch placement against the deep-night test, the `exterior_person` hazard on the car follow-up, and the M1 separation. Each must turn a named test red.

The plan review ran with a goal-fidelity framing; this document carries its fixes.

**Not Tier 3:** there is no cost or physical actuation. The worst outcome is one message too many or too few, and D4 plus the storm trip-wire catch both. There is no DB schema, DAO or payload-shape change.

---

## 10. Open items
- **D0 assumption:** the operator's "pool ptz" is read as Utilities PTZ and "door overhead" as Front Door Aerial. The operator confirms at the plan read-back; if it is a different camera, only the two D0 edges change.
- **Card to mint:** the Wigton exterior camera map, built automatically from camera co-occurrence and then confirmed by the operator. It turns Wigton follow-ups on.
