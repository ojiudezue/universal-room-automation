# URA v5.109.21: outdoor alerts, one follow-up for a new arrival during an open visit

Card: PERIMETER-VISIT-SWALLOWS-NEW-ARRIVAL-1

## Why

Since v5.109.13 (PERIMETER-ALERT-STORM-AWAY-1) URA sends one outdoor-person alert per visit. A visit covers the whole
property until nobody is seen for 15 minutes (`PERIMETER_VISIT_GAP_S` 900, `PERIMETER_VISIT_MAX_S` 3600). On
2026-12-31 at Madrone (house away) a person at the back driveway (doorbell_lite then g5_bullet) opened a visit and sent
one CRITICAL alert at 08:05:37 CST. At 08:10:44 a car drove up the front (Front Side PTZ) and a person stood beside it
until 08:13. Protect and Frigate both saw the car and the person, but the visit gate folded four sightings
(`reason=folded`, `visit_opened_at 08:05:34`) and sent nothing. A car on its own only alerts inside vehicle hours
(default 22:00-06:00), so the car could not alert either.

Operator, 12-31, pick A: "a vehicle arriving, or a person on a camera in a different part of the property, sends one
follow-up alert inside an open visit (at most one per camera per visit); same visitor on nearby cameras stays folded."
Answers: cars only on far cameras; at most 2 follow-ups per visit; a camera not on the camera map counts as far.

Plan: `docs/planning/PLANNING_perimeter_visit_new_arrival.md` (one plan review, FIX-THE-PLAN, all findings folded).

## What changed

- **Person follow-up.** Inside an open visit, a person on a camera that is not in the visit and not next to any camera
  in it (the existing 14-camera ring, `EXTERIOR_ADJACENCY_GRAPH`, read through `ExteriorTrackLinker`) sends one
  follow-up at the visit's severity, same channels (push + WhatsApp at Madrone). Title "Perimeter Alert — Person, now also at <camera>".
  `route_reason=visit_followup_person` on the NM audit row.
- **Car follow-up.** Outside vehicle hours (or when the house state does not alert on cars), a car edge on a far camera
  inside an open visit sends one "Perimeter Alert — Car arrived at <camera>" follow-up, hazard `exterior_person` so NM uses the visit's
  channels and starts no repeat chain (this reverses the A-H1/D-H1 separate-hazard choice for this path only; the
  night car alert keeps `exterior_vehicle`). `route_reason=visit_followup_vehicle`. Cars are safe-word ackable like
  person alerts. A car follow-up never extends the visit and never adds to the camera list used to judge people.
- **Limits.** One follow-up per camera per visit (person and car share it); at most `PERIMETER_VISIT_FOLLOWUP_MAX_PER_VISIT`
  = 2 per visit. `= 0` turns the feature off and restores the old behaviour exactly.
- **Camera map.** Sonoff window camera added to the ring between Front Door Aerial and Utilities PTZ (operator's list;
  "pool ptz" read as Utilities PTZ): 14 cameras, 23 seams. It is now also in the egress-adjacent set, so a track touching
  it can classify as `approach`. A camera not on the map counts as far. A house where none of its cameras are on the map
  (Wigton today) has follow-ups off (`followup_off_no_map`) until CAMERA-MAP-PER-HOUSE-AUTO-1 gives it a map.
- **Missed-arrival trip-wire.** If a far sighting is folded because of the cap, a failed lookup, a failed send, or the
  opener still being sent, one MEDIUM summary notice goes out, at most once a day
  (`PERIMETER_VISIT_FAR_UNALERTED_RENOTIFY_S` 86400, 0 = off). Same-camera repeats are recorded, not counted.
- **Vehicle dispatcher** lifted from a nested function into `_async_vehicle_dispatch`; the night car path is unchanged
  (byte-identical test).
- Gate-decision rows carry the follow-up reason; folds blocked by a follow-up rule now record that rule
  (`followup_camera_used`, `followup_visit_cap`, ...) instead of `folded`.

## Knobs (rung 1, module constants, reviewed code change)

| Knob | Default | Meaning |
|---|---|---|
| `PERIMETER_VISIT_FOLLOWUP_MAX_PER_VISIT` | 2 | follow-ups per visit; 0 = feature off |
| `PERIMETER_VISIT_FOLLOWUP_PERSON_REACH` | 2 | 2 = must not be next to a visit camera; 1 = any camera new to the visit |
| `PERIMETER_VISIT_FOLLOWUP_VEHICLE_REACH` | 2 | same for cars; 0 = car follow-ups off |
| `PERIMETER_VISIT_FOLLOWUP_PER_CAMERA` | 1 | fixed constant (operator "one per camera") |
| `PERIMETER_VISIT_FAR_UNALERTED_RENOTIFY_S` | 86400 | trip-wire rate limit; 0 = trip-wire off |

## Measured volume (replay, Madrone)

People only, 9 days (297 folded sightings): 3 follow-ups, never more than 1 per visit; the two storm-sized visits (153
and 81 folds) give 0. People and cars, 7.3 days: 7 follow-ups (about 1 a day), never more than 1 per visit. 12-31:
one "Car arrived at Front Side PTZ" at 08:10:44, the person beside it folds; 2 messages for that visit.

## Reviews

Tier 2, three framing-disjoint reviews (regression-prone standing rule). A local correctness: SHIP (2 MEDIUM). B races:
FIX-REQUIRED (HIGH: a follow-up demoted by the AI check but sent was released, so a camera could send twice). C
mutation: FIX-REQUIRED (7 untested sites, defaults unpinned). All fixed in `0f8b35eca`; 55 new tests (54 + 1 NM), 58 builder drills red;
orchestrator re-drill of the send-based resolve site: 1 failed, restored clean. Review record:
`docs/reviews/code-review/v5.109.21_perimeter_visit_followup.md`.

Not done here: the night car double alert (pre-existing, in-flight key set after awaits) is carded as
PERIMETER-DEEPNIGHT-VEHICLE-DOUBLE-PAGE-1.

## Validated 2026-12-31 (Madrone, restart 21:07 CST, house away)

| Criterion | Result | Evidence |
|---|---|---|
| Installed version | PASS | /config/custom_components/universal_room_automation/manifest.json version v5.109.21; const.py has PERIMETER_VISIT_FOLLOWUP_MAX_PER_VISIT |
| Config check before restart | PASS | supervisor check_config result=valid (pre-existing fan warning only) |
| Integration loads, new counters present | PASS | sensor.ura_security_coordinator_outside_open_tracks_diagnostic attributes visits_opened 0, visit_followups_person 0, visit_followups_vehicle 0, visit_far_unalerted 0, visit_followups_off_no_map 0 at 21:09:38 |
| No perimeter / linker errors after restart | PASS | supervisor core logs: no universal_room_automation error or traceback mentioning perimeter, linker or visit |
| First real follow-up (route_reason visit_followup_*, companion + whatsapp, one per camera) | PENDING | needs a real multi-area visit; proven in-suite by test_vehicle_followup_founding_case (12-31 replay) and test_visit_followup_far_camera_sends_once |
| Wigton gate records show followup_off_no_map | NOT RUN | v5.109.21 not installed at Wigton yet (house asleep at deploy time); follow-ups are off there by design until CAMERA-MAP-PER-HOUSE-AUTO-1 |
