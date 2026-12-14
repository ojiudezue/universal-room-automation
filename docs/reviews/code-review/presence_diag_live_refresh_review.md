# Review: PRESENCE-DIAG-SENSOR-FROZEN-1 (presence diagnostics live refresh)

Branch `fix/overnight-1202-presence-diag-live`, commit 2fa792840. Tier 1, one review (framing A local correctness + B lifecycle / runtime cost). Reviewed 2026-12-02. Presence state-of-play doc and SENSOR_FLEET_CLASSES read in full first; this change touches neither's claims.

## Verdict: SHIP (with deploy condition M1)

## Findings

| ID | Sev | Site | Finding | Bug class | Status |
|---|---|---|---|---|---|
| M1 | MEDIUM | `sensor.py:6858-6866` (class has no `_unrecorded_attributes`) | The entity is ENABLED live (`disabled_by` None in `core.entity_registry`) and recorded. Its sibling on the same signal, `sensor.ura_presence_coordinator_presence_anomaly`, wrote 4,657 state rows in the last 24 h (recorder DB). The diagnostics attrs are ~3.0 KB (last recorded row: 3,041 bytes), and `zone_verdicts` weights / path-coverage counters change between ticks, so expect up to a few thousand rows a day and several MB of attributes. No functional risk, but do not deploy without either the planned recorder exclude or, better, `_unrecorded_attributes` on the class (code-level, no operator step, same pattern as `PresenceHouseStateSensor`). | Recorder churn | Open: deploy condition |
| L1 | LOW | `sensor.py:6856` comment | The comment now says "writes on every presence refresh"; true, and HA skips a write whose state and attributes are unchanged (`core.py:2333`), so row count = changes, not signals. Informational. | none | n/a |

## Checks that hold

- **super() ordering:** `await super().async_added_to_hass()` runs first. `AggregationEntity.async_added_to_hass` (`aggregation.py:1185-1219`) either returns early or starts a 5 s retry timer it cleans in `async_will_remove_from_hass`; the new subscription is registered after it either way and is independent of it.
- **Listener cleanup:** `async_on_remove(async_dispatcher_connect(...))` unsubscribes on removal and reload. A disabled entity never runs `async_added_to_hass`, so it never subscribes. Pinned by `test_presence_diag_listener_removed_on_entity_removal`.
- **Thread safety:** the only sender is `presence.py:9275` `async_dispatcher_send`, at the end of `async def _run_inference` (`presence.py:7484`), so it runs on the event loop. No `dispatcher_send` (thread variant) of this signal exists (grep over the package). `@callback` handler calling `async_write_ha_state` is correct.
- **Signal frequency:** `_run_inference` runs on a 60 s interval (`presence.py:3274-3277`) plus every occupancy edge, camera detection, census update, geofence and guest trigger (16 call sites). Measured proxy: 4,657 anomaly-sensor rows per 24 h, about 3 a minute.
- **Per-write cost:** `extra_state_attributes` copies four small dicts and calls `TransitValidator.build_diagnostic_attrs` (`transit_validator.py:362`), which sorts the checkpoint camera map. No I/O and no await. Negligible at about 3 calls a minute.
- **16 KB recorder limit:** live attrs are about 3.0 KB, so the limit is not near. (HA's `db_schema.py:581` warning has no dedup and would fire on every write if the attrs ever passed 16,384 bytes; growth would need roughly five times more zones and checkpoint cameras than this house has.)
- **No-op path:** with the entity disabled, behaviour is unchanged. Enabled, only the write cadence changes; nothing reads this entity.

## Tests

`pytest quality/tests/ -k "presence_diag or presence_anomaly or diagnostics" -n 4`: 123 passed. The new test drives the real `async_added_to_hass` and the removal callback.

## Stats

| Severity | Found | Fixed | Deferred |
|---|---|---|---|
| CRITICAL | 0 | 0 | 0 |
| HIGH | 0 | 0 | 0 |
| MEDIUM | 1 | 0 | 1 (deploy condition) |
| LOW | 1 | 0 | 0 (informational) |

Bug class frequency: recorder churn 1. No new QUALITY_CONTEXT class is needed.
