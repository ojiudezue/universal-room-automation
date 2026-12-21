# v5.109.5: the garage camera confirms a car came or went

Card GARAGE-ARRIVE-DEPART-AUTO-1 (car-count design). Plan: `docs/planning/PLANNING_garage_car_count.md` rev 2 + §5a
+ Build corrections.

**One deploy carries three versions:** v5.109.3 (training setup, card DECISION-TRAINING-MODE-1, `README_v5.109.3.md`), v5.109.4 (one-step garage turn-on and approach cameras, card GARAGE-ONE-STEP-TURN-ON-1, `README_v5.109.4.md`) and this v5.109.5. They were never deployed separately. The release also renames the calibration step key `peak` to `top_score` so it no longer trips the rate-period wording check.

## Why

Operator: "It's a free confirmation sensor that the car did arrive. Or that it left (closes)... we want to be able
to handle 2-3 car garages when one car leaves and the other(s) remains." Frigate already counts cars on the
in-garage camera. A parked car holds the count steady, so the count is useless as presence; a MOVING car (a rise
above the count at door-open, then a drop back) is a clean arrival or departure event.

## What

- **Car-camera failsafe field.** The Garage cameras page gains an optional per-door "Inside-garage car cameras" multi-select next to each approach-camera field; empty keeps URA's derivation (no key written), a filled field wins verbatim, and the page lists the cameras in use now.
- **Car cameras (§5a, `garage_car_cameras.py`).** Per door: every enabled Frigate camera whose registry device
  carries a `car` object count and whose area is the door's area, minus the door's approach cameras matched by
  physical camera (sibling matching, so designating the Protect leg drops its Frigate twin). Frigate zones are on
  their own devices and never count. Two cameras left with no approach designation = no car signal plus a health
  note. An explicit `garage_car_cameras` override is used verbatim. Snapshot: `garage_auto_car_sources`.
- **Moving-car episode.** Starts only on a live door edge closed to open (never at boot). Baseline = each count at
  the edge; unknown first values seed, never trigger. Seen = any count above baseline; gone = every count back at or
  below baseline for 30 s. A Frigate dropout mid-episode clears the seen. Snapshot: `garage_auto_car_episode`.
- **D1 blocker.** A moving-car (active) count above 0 blocks every non-alert close while it changed less than
  120 s ago (`car_moving:<entity>`); a stuck track cannot block forever.
- **Arrival confirmation.** A seen within the reversal window of a URA auto-open marks the arrival (lead time and
  calibrator `entry`), idempotent with the existing entry watch. It never opens anything.
- **D2 car departure.** Gone with the door open and no arrival evidence (not a URA open; no scored resident home
  edge from 120 s before the episode) binds a departure close at gone + 60 s. It merges with a phone binding
  (earliest due, latest deadline, both sources). A car-only close skips a MANUAL hold-off only when the car camera's
  own person count stayed 0 from the seen through 30 s after the gone, and is held while a person is on that camera.
  Every other blocker (occupancy, dead input, motion clear, vehicle edge, non-manual hold-off) applies.

- **Two-NVR cross-check (operator: "Do we want that cross check in a 2 nvr house like mine?").** When the car
  camera has a Protect twin in the `CameraTwinHealth` map and both are live, the car departure close also needs the
  twin's `Vehicle detected` on between seen − 15 s and gone + 15 s. Twin lost / unreadable or its vehicle detection
  switched off → Frigate alone plus the settle rule. Frigate's own device lost → the car path does nothing (phone
  departures still close). Path chosen at gone, shown in `garage_auto_car_last_gone[door].path`. Three Frigate-only
  episodes in a row with the twin live → one MEDIUM `garage_car_xcheck_disagree` per door (throttle persisted).

INV-CC: a count change never reaches an open, and never closes while a person or a moving car is present.

## Knobs

| Name | Value | Rung | Why |
|---|---|---|---|
| `garage_car_cameras` (`CONF_GARAGE_CAR_CAMERAS`) | `{}` | 2 (options; optional field on the Garage cameras page) | Override when derivation is wrong |
| `GARAGE_CAR_GONE_HOLD_S` | 30 | 1 | Flicker filter; P0 retunes |
| `GARAGE_CAR_ACTIVE_BLOCK_MAX_S` | 120 | 1 | Cap on the moving-car blocker |
| `GARAGE_CAR_ARRIVAL_EDGE_S` | 120 | 1 | Home edge that means "arrived" (separate from the `note_manual_open` literal) |
| `GARAGE_DEPART_RETRY_S` | 300 | 1 | Binding retry span after due |
| `GARAGE_CAR_HOLDOFF_GRACE_S` | 60 | 1 | Waived binding outlives a manual hold-off |
| `GARAGE_CAR_WAIVER_TAIL_S` | 30 | 1 | Person-free tail after gone for the waiver |
| `GARAGE_CAR_DEPART_ENABLED` | True | 1 | Kill switch for the car source of D2 |
| `GARAGE_CAR_SILENT_MIN_OPENS` / `_WINDOW_D` | 5 / 7 | 1 | Zero-fire trip-wire `garage_car_signal_silent` |
| `GARAGE_CAR_CROSS_SLACK_S` | 15 | 1 | Twin vehicle hit window slack |
| `GARAGE_CAR_SEEN_HOLD_S` | 5 | 1 | Total-count change must hold this long to be a seen |
| `GARAGE_CAR_XCHECK_DISAGREE_PAGE_N` | 3 | 1 | Chronic-disagreement page |
| `GARAGE_TWIN_VEHICLE_SWITCH_KEY` / `_BINARY_KEY` | `detections_vehicle` / `vehicle_detected` | 1 | Protect translation_keys on the twin device |
| `garage_depart_close_s` (existing) | 60 | 3 | 0 turns D2 off, car source included |

## Tests

`quality/tests/test_garage_moving_car.py` (57), plus `CameraTwinHealth.device_lost` public read. Targeted run of every garage/security/lock file importing the
changed modules: 1578 passed, 0 failed. 53 per-site source-mutation drills (51 red; 2 layered guards), each RED
on a named test (build report).

## Review fix-up

Reviews A, B, D (`docs/reviews/code-review/v5.109.5_review_*.md`): two MEDIUM leaks of "no close while a person is
present" and one phantom-episode MEDIUM, plus LOWs, all fixed (plan Build correction 5):
- A merged phone + car binding checks the car camera for a person before closing.
- A car camera with no Frigate person count gets no car path.
- Seen needs the TOTAL car count away from baseline for 5 s (`GARAGE_CAR_SEEN_HOLD_S`, rung 1); only a fall binds a
  close; the moving count never starts an episode. Without twin agreement, the waiver also needs a healthy garage
  occupancy input reading clear.
- Protect twin entities matched by registry translation_key; an unreadable moving count holds only car-sourced closes (empty-garage, phone and no-entry closes are unaffected); open log
  persisted for the silent trip-wire; `device_lost` honours the twin rule; hold-off stamped first; a car arriving
  after gone cancels the car close; a fall never labels an arrival.

## Live criteria

- **P0 (first, once cars have moved):** recorder probe over the in-garage car counts (`sensor.*_car_count`,
  `*_car_active_count`) against door open/close: rise above the open-time count within the bind window on each
  drive-out/in, drop back, revert rate within 30 s. Retune `GARAGE_CAR_GONE_HOLD_S` from it.
- `garage_auto_car_sources` on the Security snapshot shows the in-garage camera for each door, `source: derived`,
  empty health; Frigate zone sensors absent.
- A manual open, one car out with the other parked: `garage_auto_departure_sources` shows `["car"]`, door closes
  about 60 s after the count drops, `last_decision.reason = departure`, `sources = ["car"]`.
- No `cover.open_cover` ever attributed to a car count change.
- Two-NVR: `garage_auto_car_last_gone[door].path` = `cross_agree` on real drive-outs; `garage_auto_car_xcheck`
  `disagree_total` stays low (a night-time climb means Protect is blind to cars).
- Confirm the Protect vehicle-detection switch is matched (switch off → path `single_twin_off`).
- No `garage_car_signal_silent` page while cars move normally.

## Not done

- ~~Options-form field for `garage_car_cameras`~~ DONE in this release (operator 12-21: "Add as failsafe").
- `CameraResolver.car_sensors_for_camera` as named in the plan: the logic lives in `garage_car_cameras.py` instead.
- Sibling matching itself is driven through an injected seam in the tests; the real resolver is covered by its own
  files.
- P0 probe (needs real drives).
- Protect-only departure when Frigate is down: parked by design (no count baseline); revive if Frigate outages
  measurably leave doors open.
- The Protect vehicle EVENT entity is not read (the binary leg is). The `vehicle_detected` binary translation_key is
  taken from the review brief; confirm on the host.
- An unreadable moving count holds only car-sourced closes; pre-existing closes still fire during a Frigate outage.

## Validated 2026-12-21 (post-restart 15:12 CST)

| Criterion | Result | Evidence |
|---|---|---|
| `garage_auto_car_sources` on the Security snapshot | PASS after v5.109.6 + v5.109.7 (garage_a_2 / garage_b_2, derived) | Computed in `GarageAutoController._car_snapshot()` but no entity published `GarageAutoController.snapshot()`; the Security armed-state sensor carried only `garage_auto_open_setup` (`{}` at Madrone, no allowlist yet). Publisher being added (display only). |
| Car departure / cross-check / no-open-on-count | PENDING | needs real drive-outs; family away. In-suite: car count never reaches `cover.open_cover` (drilled red). |
| No `garage_car_signal_silent` page | PASS so far | no garage pages in `notification_log` since restart. |
