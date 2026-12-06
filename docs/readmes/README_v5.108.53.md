# v5.108.53 — Create room window/temperature/humidity entities only when their input is set (Tier 1)

Card: **URA-UNAVAILABLE-ENTITY-HYGIENE-1** (audit of 166 unavailable URA entities after the HA 2026.12.0
update, 2026-12-06). Tier 1, one review (SHIP, 3 LOWs fixed in cycle):
`docs/reviews/code-review/v5.108.53_unavailable_entity_hygiene.md`.

## What
Three per-room entities used to be created for every room and sat `unavailable` forever when the room
had no input for them. They are now created only when the input is configured (merged data + options,
options win, empty string/list counts as unset):

| Entity | unique_id | Input |
|---|---|---|
| `RoomEgressWindowOpenSensor` (binary_sensor) | `{entry_id}_egress_window_open` | `window_sensor` |
| `TemperatureSensor` (sensor) | `{entry_id}_temperature` | `temperature_sensor` |
| `HumiditySensor` (sensor) | `{entry_id}_humidity` | `humidity_sensor` |

When the input is absent, room setup also removes that room's existing registry row for the entity, looked
up by unique_id (never by entity_id). A failed cleanup logs at ERROR and setup continues. The gate checks
*configured*, never *available*: a room whose sensor is configured but dead keeps its entity, so a dead
device stays visible. Adding the input later through the options flow reloads the room (none of the three
keys is in `_ROOM_SUPPRESS_KEYS`) and the entity is created.

New helpers in `entity.py`: `room_input_configured`, `gate_room_input_entity`.

## Why
Live count on 2026-12-06: 47 rooms; 8 have a window sensor, 39 have temperature, 39 have humidity. That is
55 entities (39 egress, 8 temperature, 8 humidity) that could never have a value. The September v8
dashboard audit (B9) flagged 20 of 26 egress sensors as unavailable on the Security page.

## Consumers checked
No code reads these entities by entity_id or unique_id except `room_entities.resolve_room_entity_id`, which
is reached only for `MEMORY_BASELINE_ALLOWLIST` rooms (all five have both inputs; a comment now says they
must). Zone/house averages, the HVAC egress pause and zone rollup, the security open-entries sensor and
`sensor.<room>_unavailable_entities` read config inputs or coordinator data. A full plan/board/memory sweep
found no contradiction. Side effects: removing a row drops any rename/area customisation on that entity and
orphans its (empty) history. The ura-v9 dashboard already skips missing entities; the live v8 room cards
name 34 of the removed ids and are patched after deploy.

## Acceptance
- Tests: `quality/tests/test_unavailable_entity_hygiene.py` (30) — created when configured (data and
  options), not created when unset, empty value = unset, options-empty overrides data, stale row removed with
  sibling kept, configured row kept, configured-but-dead source still created, other room untouched.
- Mutation: each of the three gates, the removal call, the unique_id prefix, the options merge and a
  "require available" variant each turn named tests red.
- Full suite name-diff vs develop: no new failing names.

## Live
After restart: `binary_sensor.*_egress_window_open` exists for exactly the 8 rooms with a window sensor; room
`_temperature`/`_humidity` exist for the 39 rooms with each input; the URA unavailable count drops by 55; no
URA ERROR lines from the gate.
