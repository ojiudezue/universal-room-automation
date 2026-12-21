# v5.109.5: the garage camera confirms a car came or went

Card GARAGE-ARRIVE-DEPART-AUTO-1 (car-count design). Plan: `docs/planning/PLANNING_garage_car_count.md` rev 2 + §5a
+ Build corrections.

## Why

Operator: "It's a free confirmation sensor that the car did arrive. Or that it left (closes)... we want to be able
to handle 2-3 car garages when one car leaves and the other(s) remains." Frigate already counts cars on the
in-garage camera. A parked car holds the count steady, so the count is useless as presence; a MOVING car (a rise
above the count at door-open, then a drop back) is a clean arrival or departure event.

## What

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

INV-CC: a count change never reaches an open, and never closes while a person or a moving car is present.

## Knobs

| Name | Value | Rung | Why |
|---|---|---|---|
| `garage_car_cameras` (`CONF_GARAGE_CAR_CAMERAS`) | `{}` | 2 (options; no form field yet) | Override when derivation is wrong |
| `GARAGE_CAR_GONE_HOLD_S` | 30 | 1 | Flicker filter; P0 retunes |
| `GARAGE_CAR_ACTIVE_BLOCK_MAX_S` | 120 | 1 | Cap on the moving-car blocker |
| `GARAGE_CAR_ARRIVAL_EDGE_S` | 120 | 1 | Home edge that means "arrived" (separate from the `note_manual_open` literal) |
| `GARAGE_DEPART_RETRY_S` | 300 | 1 | Binding retry span after due |
| `GARAGE_CAR_HOLDOFF_GRACE_S` | 60 | 1 | Waived binding outlives a manual hold-off |
| `GARAGE_CAR_WAIVER_TAIL_S` | 30 | 1 | Person-free tail after gone for the waiver |
| `GARAGE_CAR_DEPART_ENABLED` | True | 1 | Kill switch for the car source of D2 |
| `GARAGE_CAR_SILENT_MIN_OPENS` / `_WINDOW_D` | 5 / 7 | 1 | Zero-fire trip-wire `garage_car_signal_silent` |
| `garage_depart_close_s` (existing) | 60 | 3 | 0 turns D2 off, car source included |

## Tests

`quality/tests/test_garage_moving_car.py` (29). Targeted run of every garage/security/lock file importing the
changed modules: 1217 passed, 0 failed. 23 per-site source-mutation drills, each RED
on a named test (build report).

## Live criteria

- **P0 (first, once cars have moved):** recorder probe over the in-garage car counts (`sensor.*_car_count`,
  `*_car_active_count`) against door open/close: rise above the open-time count within the bind window on each
  drive-out/in, drop back, revert rate within 30 s. Retune `GARAGE_CAR_GONE_HOLD_S` from it.
- `garage_auto_car_sources` on the Security snapshot shows the in-garage camera for each door, `source: derived`,
  empty health; Frigate zone sensors absent.
- A manual open, one car out with the other parked: `garage_auto_departure_sources` shows `["car"]`, door closes
  about 60 s after the count drops, `last_decision.reason = departure`, `sources = ["car"]`.
- No `cover.open_cover` ever attributed to a car count change.
- No `garage_car_signal_silent` page while cars move normally.

## Not done

- Options-form field for `garage_car_cameras` (the one-step setup build is rebuilding that page; runtime reader ships).
- `CameraResolver.car_sensors_for_camera` as named in the plan: the logic lives in `garage_car_cameras.py` instead.
- Sibling matching itself is driven through an injected seam in the tests; the real resolver is covered by its own
  files.
- P0 probe (needs real drives).
