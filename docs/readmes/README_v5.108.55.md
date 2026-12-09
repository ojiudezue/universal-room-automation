# v5.108.55 — Census finds Frigate per-person sensors under full face names

**Card:** FRIGATE-FACE-FULLNAME-LASTCAMERA-1 (Tier 1)

## What

`PersonCensus._build_frigate_person_last_camera_map` (`camera_census.py`) now keys each Frigate per-person
"last camera" sensor (registry unique_id `<id>:sensor_global_face:<Name>`) by the URA person slug from the
existing face-name mapper `_canonical_person_slug`, instead of the raw lowercased face name. The resolver
looks up the slug directly, then falls back to the first token as before.

- Short ("Oji") and full ("Oji Udezue") Frigate names both resolve. Single-token slugs (`ezinne`, `jaya`)
  match "Ezinne Udezue" / "Jaya Udezue" (slug is a token-prefix of the name).
- A different person who shares a first name ("Oji Okafor") keeps its own key and cannot claim or outrank
  the resident's sensor. Trade-off: "Ezinne Smith" would count as `ezinne` (documented in code).
- Ambiguous first names still fail closed.
- Two sensors for one person (the old one orphaned after a rename): live state wins, then the most recent
  `last_updated`, then first seen. The old entity-id `_2` preference is gone (registry-not-names guard).
- If the chosen sensor has no state or is `unavailable`, the map is rebuilt on the next tick, at most once
  per `LAST_CAMERA_STALE_REBUILD_MIN_INTERVAL_S` (60 s, module constant: a protocol window, not an
  operator knob).

## Why

Homelab plans to rename the Frigate face library to full names (operator: Protect is the source of truth
for names). Before this fix every lookup would miss after the rename and the census would silently stop
giving face credit to all three residents (BLE only). Every other face-name path already went through
`_canonical_person_slug`; no HA automation, template or dashboard matches on the short names.

## Tests

`quality/tests/test_census_accuracy_d1_d2.py`: short names, full names (incl. single-token slugs), orphan vs
live in both orders, most recent wins, first seen on a tie, ambiguous fail-closed, a guest sharing a first
name, stale-pin rebuild after the window. Per-site mutation drills: each rank and fix turns a named test red.
Full suite name-diff vs 1c1f5f4e9: 0 new failing names. One Tier-1 review (SHIP; its two MEDIUMs fixed).

## Live validation — Validated 2026-12-09 (restart 12:38 CST)

| Criterion | Result | Evidence |
|---|---|---|
| Installed version | PASS | `update.universal_room_automation_update` installed_version = v5.108.55; `/config/custom_components/.../camera_census.py` carries `LAST_CAMERA_STALE_REBUILD_MIN_INTERVAL_S` |
| Config check + clean boot | PASS | `/api/config/core/check_config` = valid; HA RUNNING 130 s after restart |
| No new URA unavailable entities | as-expected | 3 unavailable, all `sensor.ura_hvac_coordinator_85_ac_reset_last_outcome_*` (pre-existing, no reset has run) |
| Census face path alive | as-expected | `sensor.ura_presence_coordinator_presence_house_state` face_recognized_count = 0; the Frigate per-person sensors `sensor.frigate_{ezinne,jaya,oji}_last_camera_2` read `Unknown` (no resident seen since boot), so 0 is correct |
| Map keys are slugs | in-suite only | The INFO log line is not visible via the REST API (`/api/error_log` 404, MCP down); proven by `test_shortname_faces_resolve_to_slug` against the live registry shape (faces Ezinne, Jaya, Oji, Ziri, Default, Ojini) |
| Full names after the Frigate rename | pending | Closes on the `--revisit` discriminator once Homelab renames |
