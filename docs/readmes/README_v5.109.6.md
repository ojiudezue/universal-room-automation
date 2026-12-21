# v5.109.6 — Publish the garage controller snapshot

Card GARAGE-ARRIVE-DEPART-AUTO-1 (found during v5.109.5 live validation: the car-count and decision state was computed but no entity showed it).

## Why
`GarageAutoController.snapshot()` and `AutoOpenController.snapshot()` were computed but no entity published them. The only publisher (the Security armed-state sensor) exposed just `garage_auto_open_setup`, so the v5.109.2 and v5.109.5 live criteria that read car sources, car episodes, shut-by state, last decisions and auto-open bindings "from the Security snapshot" could not be checked live.

## What
- `sensor.ura_security_coordinator_security_armed_state` now merges `GarageAutoController.snapshot()` (which already embeds `AutoOpenController.snapshot()`, including the setup rows) into its attributes. If the controller snapshot raises, it falls back to the auto-open snapshot, then to the setup rows alone. Each step is guarded so a failure never drops the other attributes.
- The full key set is declared once in `security_garage_auto.py` (`GARAGE_AUTO_SNAPSHOT_KEYS`, `AUTO_OPEN_SNAPSHOT_KEYS`) and used as the sensor's `_unrecorded_attributes`. The recorder stores none of it.
- The ledger and the auto-open leads were already capped at 10 rows in the snapshot. No controller logic changed.

## Tests
`quality/tests/test_garage_snapshot_publish.py` (5 tests): publishing; snapshot keys equal the declared sets and are all unrecorded; controller-snapshot failure falls back to auto-open; double failure keeps the other attributes and the setup rows; bounded size with the rings overfilled (3.8 KB JSON, 1.6 KB on a plain fixture). Removing either `attrs.update(...)` call turns a named test red.

## Live criteria
- On Madrone, `sensor.ura_security_coordinator_security_armed_state` shows `garage_auto_car_sources` with the in-garage camera per door and its `source` (derived).
- The attributes also include `garage_auto_open_bindings`, `garage_auto_last_decision` and `garage_shut_by_*`.
- No recorder warning about the attribute size of that entity in the log.

## Validated 2026-12-21 (Madrone, restart 15:24 CST)

| Criterion | Result | Evidence |
|---|---|---|
| Controller snapshot published on `sensor.ura_security_coordinator_security_armed_state` | PASS | attrs carry `garage_auto_open_enabled: true`, `garage_auto_open_persons: [person.oji_udezue]`, `garage_auto_open_bindings` (both doors), `garage_auto_open_threshold_source: calibrator:operator_accepted`, `garage_auto_close_enabled: true`, `garage_auto_car_xcheck`, `garage_auto_open_setup`. Whole attribute set 2,785 bytes. |
| No attribute-size warning for this sensor | PASS | `core/logs` after restart: the only size warnings are for `zone.home` (not URA). |
| `garage_auto_car_sources` lists the in-garage camera per door | FAIL → v5.109.7 | `{}`: `door_inputs` is only computed on a door event and both doors stayed shut. Warm-up on the controller tick in v5.109.7. |
