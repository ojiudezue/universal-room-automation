# URA v5.109.7 — Garage: show the derived cameras right after start

Card GARAGE-ARRIVE-DEPART-AUTO-1 (garage controller snapshot warm-up; follow-up to v5.109.6).

## Why
After v5.109.6 the Security armed-state sensor publishes the garage controller snapshot, but at Madrone (doors closed
since restart) `garage_auto_car_sources`, `garage_auto_vehicle_sources`, `arrival_exterior_vehicle_sources` and
`garage_auto_rejected_approach_cameras` were `{}`, and the Garage cameras options page had no "Car cameras in use now"
line. Both read `GarageAutoController._inputs_cache`, which only filled when a door event called `door_inputs`.

## What
- `async_tick` now calls `door_inputs(door)` for each configured door right after the `_sc_live()` check, before the
  observation-mode and auto-close gates. `door_inputs` is cached for `GARAGE_INPUT_RESOLVE_TTL_S` (600 s), so this
  re-resolves at most once per 10 minutes per door. Display/derivation only; no decision logic changed.
- The Garage cameras options page (`coordinator_security_garage`, placeholder `car_derived`) resolves a door through
  `door_inputs` when the cache has no entry yet.
- The "approach camera dropped" warning in `_exterior_vehicle_legs` logs once per (door, camera, reason) instead of on
  every resolve, so the periodic warm-up does not repeat it.

## Review
MED-1 found and fixed. The first tick warm-up could run during boot, before the garage room entries had loaded. That
cached a result with empty `room_coords` for 600 s, and a close in that window would have skipped the fused
room-occupied gate. Fix: the tick warm-up runs only when `hass.is_running`. Also, during boot `door_inputs` no longer
caches a result when a matched garage room has no coordinator yet, so the next call re-resolves. After start, a missing
coordinator (failed or disabled room) is cached as before.

## Tests
`quality/tests/test_garage_inputs_warmup.py`: tick with doors closed fills the cache and the snapshot shows the derived
camera; warm-up runs in observation mode with auto-close off; a warm-up failure does not break the tick; the options
page resolves when the cache is empty. Drills: removing the tick call turns two tests red; removing the options-page
fallback turns one red. Review tests: no warm-up before HA is running; an uncached boot result that caches once the room loads; a missing coordinator after start still caches; the dropped-camera warning logs once per key. Each guard was drilled red. All 30 harness-using test files + `test_setup_calibration*.py`: 1246 passed.

## Live
- Within a minute of restart at Madrone, `sensor.ura_security_coordinator_security_armed_state` attribute
  `garage_auto_car_sources` lists `cover.ratgdo_garage_a` / `garage_b` with their in-garage Frigate cameras and
  `source: derived`.
- CM options -> Security -> Garage cameras shows "Car cameras in use now - ..." for both doors.
